"""Sign in with ChatGPT for this local app. No T3 credentials or API keys."""

import base64
import hashlib
import json
import os
import secrets
import time
import uuid
import webbrowser
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import jwt
from filelock import FileLock

AUTH = "https://auth.openai.com"
API = "https://api.openai.com/v1"
USAGE = "https://chatgpt.com/settings/usage"
SCOPE = "chatgpt.tokens.use.direct"
DYNAMIC = "dynamic_agent_client"


class PlanError(ValueError):
    """Only these fixed messages should reach the user."""


def checked(response):
    if response.status_code == 200:
        return response
    raise PlanError(
        {
            400: "ChatGPT rejected the request. Check the selected model or sign in again.",
            401: "ChatGPT sign-in expired. Reconnect in Assistant Models.",
            403: "ChatGPT plan access declined. Check your workspace and app permissions.",
            429: "ChatGPT limit reached. Manage usage or switch to local in Assistant Models.",
        }.get(
            response.status_code,
            "ChatGPT unavailable. Check your connection and try again.",
        )
    )


def metadata():
    config = checked(
        httpx.get(AUTH + "/.well-known/openid-configuration", timeout=12)
    ).json()
    if config["issuer"] != AUTH:
        raise PlanError("Unexpected sign-in issuer.")
    return config


def endpoint(name):
    target = metadata()[name]
    if not target.startswith(AUTH + "/"):
        raise PlanError("Unexpected sign-in endpoint.")
    return target


def verify(token, client, nonce):
    keys = checked(httpx.get(endpoint("jwks_uri"), timeout=12)).json()
    kid = jwt.get_unverified_header(token)["kid"]
    key = next((k for k in jwt.PyJWKSet.from_dict(keys).keys if k.key_id == kid), None)
    if not key:
        raise PlanError("Unknown ID token signing key.")
    claims = jwt.decode(
        token,
        key.key,
        algorithms=["RS256"],
        audience=client,
        issuer=AUTH,
        options={"require": ["exp", "sub", "iat", "nonce"]},
    )
    if claims["nonce"] != nonce:
        raise PlanError("Sign-in verification failed.")
    return claims


def exchange(client, **grant):
    response = httpx.post(
        AUTH + "/api/accounts/oauth/token",
        data={"client_id": client, "resource": API, **grant},
        timeout=15,
    )
    return checked(response).json()


def credentials(tokens, previous=None):
    old = previous or {}
    scopes = tokens["scope"].split() if "scope" in tokens else old.get("scopes", [])
    if SCOPE not in scopes:
        raise PlanError("ChatGPT plan usage was not granted. Check app permissions.")
    result = {
        "scopes": scopes,
        "access_token": tokens["access_token"],
        "refresh_token": tokens.get("refresh_token") or old.get("refresh_token"),
        "expires": time.time() + int(tokens["expires_in"]),
    }
    if not result["refresh_token"] or not result["access_token"]:
        raise PlanError("Incomplete ChatGPT sign-in. Please reconnect.")
    return result


def callback(query, state, client):
    params = parse_qs(query)
    if params.get("state") != [state]:
        return None
    if "error" in params or len(params.get("code", [])) != 1:
        raise PlanError("ChatGPT authorization cancelled.")
    issued = params.get("client_id", [client])
    if (
        len(issued) != 1
        or not issued[0]
        or issued[0] == DYNAMIC
        or client
        and issued[0] != client
    ):
        raise PlanError("Missing or mismatched ChatGPT registration.")
    return issued[0], params["code"][0]


def authorize(host, client=None):
    state, nonce, verifier = (secrets.token_urlsafe(48) for _ in range(3))
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    result = None

    class Handler(BaseHTTPRequestHandler):
        timeout = 5

        def log_message(self, *args):
            pass  # The request line contains a single-use authorization code.

        def do_GET(self):
            nonlocal result
            url = urlsplit(self.path)
            if url.path == "/auth/callback" and self.headers.get("Host") == address:
                try:
                    result = callback(url.query, state, client)
                except PlanError as exc:
                    result = exc
            self.send_response(200 if result else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(
                b"Return to Assistant Models to check sign-in. You can close this tab."
                if result
                else b"Invalid callback."
            )

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.timeout = 1
        address = f"127.0.0.1:{server.server_port}"
        redirect = f"http://{address}/auth/callback"
        params = {
            "client_id": client or DYNAMIC,
            "ext_agent_host_id": host,
            "response_type": "code",
            "redirect_uri": redirect,
            "resource": API,
            "scope": "openid profile email offline_access resource.invoke " + SCOPE,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
        }
        if not client:
            params["agent_name_hint"] = "Jarvis Study Along"
        if not webbrowser.open(AUTH + "/api/accounts/authorize?" + urlencode(params)):
            raise PlanError("Could not open your default browser.")
        deadline = time.monotonic() + 300
        while result is None and time.monotonic() < deadline:
            server.handle_request()
    if isinstance(result, PlanError):
        raise result
    if not result:
        raise PlanError("Sign-in timed out. Please try again.")
    issued, code = result
    tokens = exchange(
        issued,
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri=redirect,
    )
    claims = verify(tokens["id_token"], issued, nonce)
    return issued, dict(
        subject=claims["sub"],
        email=claims.get("email", "ChatGPT"),
        id_token=tokens["id_token"],
        **credentials(tokens),
    )


class Accounts:
    """One Windows-user DPAPI store. Serialize token rotation across both clients."""

    def __init__(self, folder=None):
        self.path = (
            folder or Path(os.environ["LOCALAPPDATA"]) / "Jarvis Study Along"
        ) / "accounts.bin"

    @contextmanager
    def locked(self, write=False, *, timeout=35):
        import win32crypt

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with FileLock(str(self.path) + ".lock", timeout=timeout):
            raw = None
            if self.path.exists():
                raw = win32crypt.CryptUnprotectData(
                    self.path.read_bytes(), None, None, None, 1
                )[1]
                data = json.loads(raw)
            else:
                data = {"host": uuid.uuid4().urn, "accounts": {}, "active": None}
            yield data
            if write:
                updated = json.dumps(data).encode()
                if updated == raw:
                    return
                blob = win32crypt.CryptProtectData(updated, None, None, None, None, 1)
                temp = self.path.with_suffix(".tmp")
                temp.write_bytes(blob)
                temp.replace(self.path)

    def selected_models(self, client):
        """Local discovery only. Never refresh a token or wait for a request."""
        if not self.path.is_file():
            return None, None
        with self.locked(timeout=0) as data:
            active = data.get("active")
            if (
                active
                and active[0] == client
                and data["accounts"][client].get("refresh_token")
            ):
                return active[1], data.get("quick")
            return None, None

    def signin(self, client=None):
        with self.locked(write=True) as data:
            host = data["host"]
        issued, profile = authorize(host, client)
        with self.locked(write=True) as data:
            existing = data["accounts"].get(issued)
            if (client and issued != client) or (
                existing and existing["subject"] != profile["subject"]
            ):
                raise PlanError(
                    "Choose the original account or add another registration."
                )
            data["accounts"][issued] = profile
        return issued

    def select(self, client=None, model=None, *, quick=None):
        with self.locked(write=True) as data:
            if client and (
                not model or not data["accounts"][client].get("access_token")
            ):
                raise PlanError("Sign in and select a ChatGPT model first.")
            data["active"] = [client, model] if client else None
            data["quick"] = quick if client and quick != model else None

    def token(self, client, *, active_model=None, quick_model=None):
        with self.locked(write=True) as data:
            if (active_model and data["active"] != [client, active_model]) or (
                quick_model and data.get("quick") != quick_model
            ):
                raise PlanError("Provider changed. Restart this session to continue.")
            profile = data["accounts"][client]
            if not profile.get("refresh_token"):
                raise PlanError("Sign in again in Assistant Models.")
            if time.time() + 90 >= profile["expires"]:
                new = exchange(
                    client,
                    grant_type="refresh_token",
                    refresh_token=profile["refresh_token"],
                )
                profile.update(credentials(new, profile))
            return profile["access_token"]

    def models(self, client):
        token = self.token(client)
        r = httpx.get(
            API + "/models", headers={"Authorization": "Bearer " + token}, timeout=15
        )
        choices = {
            m["slug"]: m["display_name"]
            for m in checked(r).json()["models"]
            if m.get("visibility") == "list"
        }
        if not choices:
            raise PlanError("No models available for this ChatGPT account.")
        return choices

    def signout(self, client):
        with self.locked(write=True) as data:
            profile = data["accounts"][client]
            refresh = profile.get("refresh_token")
            data["accounts"][client] = {k: profile[k] for k in ("subject", "email")}
            if data["active"] and data["active"][0] == client:
                data["active"] = None
                data["quick"] = None
        if not refresh:
            return True
        for delay in (0, 1):
            try:
                time.sleep(delay)
                result = httpx.post(
                    endpoint("revocation_endpoint"),
                    data={
                        "client_id": client,
                        "token": refresh,
                        "token_type_hint": "refresh_token",
                    },
                    timeout=10,
                )
                if result.status_code == 200:
                    return True
                if result.status_code < 500:
                    break
            except (httpx.HTTPError, PlanError, KeyError, ValueError):
                continue
        return False
