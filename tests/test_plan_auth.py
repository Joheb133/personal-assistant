"""Synthetic OAuth, no network beyond the ephemeral loopback listener."""

import base64
import hashlib
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from brain import plan_auth as auth


def tokens():
    return {
        "access_token": "fake-access",
        "refresh_token": "fake-refresh",
        "id_token": "fake-id",
        "expires_in": 3600,
        "scope": "openid " + auth.SCOPE,
    }


def test_sign_in_and_reauth(monkeypatch):
    replies = []
    requests = []

    def open_browser(url):
        assert url.startswith(auth.AUTH + "/api/accounts/authorize?")
        args = parse_qs(urlsplit(url).query)
        requests.append(args)
        new = args["client_id"] == [auth.DYNAMIC]
        redirect = args["redirect_uri"][0]
        assert redirect.startswith("http://127.0.0.1:") and redirect.endswith(
            "/auth/callback"
        )

        def respond():
            params = {"code": "once"}
            if new:
                params["client_id"] = "app"
            with httpx.Client(trust_env=False) as client:
                for state in ("wrong", args["state"][0]):
                    replies.append(
                        client.get(
                            redirect, params=dict(params, state=state)
                        ).status_code
                    )

        t = Thread(target=respond)
        t.start()
        threads.append(t)
        return True

    def post(url, data, **kwargs):
        assert url == auth.AUTH + "/api/accounts/oauth/token"
        assert data["client_id"] == "app" and data["code"] == "once"
        assert (
            data["resource"] == auth.API
            and data["redirect_uri"] == requests[-1]["redirect_uri"][0]
        )
        challenge = (
            base64.urlsafe_b64encode(
                hashlib.sha256(data["code_verifier"].encode()).digest()
            )
            .decode()
            .strip("=")
        )
        assert [challenge] == requests[-1]["code_challenge"]
        return httpx.Response(200, json=tokens())

    def identity(token, client, nonce):
        assert client == "app" and [nonce] == requests[-1]["nonce"]
        return {"sub": "person"}

    threads = []
    monkeypatch.setattr(auth.webbrowser, "open", open_browser)
    monkeypatch.setattr(auth.httpx, "post", post)
    monkeypatch.setattr(auth, "verify", identity)
    assert auth.authorize("host")[0] == "app"
    assert auth.authorize("host", "app")[0] == "app"
    for thread in threads:
        thread.join()
    assert replies == [400, 200, 400, 200]
    assert "agent_name_hint" in requests[0] and "agent_name_hint" not in requests[1]
    assert requests[0]["state"] != requests[1]["state"]
    assert requests[0]["nonce"] != requests[1]["nonce"]


def test_reject_unbound_and_unapproved_grants():
    for params in (
        "error=access_denied",
        "code=x",
        "code=x&client_id=dynamic_agent_client",
        "code=x&client_id=a&client_id=b",
    ):
        with pytest.raises(auth.PlanError):
            auth.callback("state=ok&" + params, "ok", None)
    with pytest.raises(auth.PlanError):
        auth.callback("state=ok&code=x&client_id=wrong", "ok", "saved")
    with pytest.raises(auth.PlanError):
        auth.credentials(dict(tokens(), scope="openid"))


def test_oidc_identity(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    monkeypatch.setattr(
        auth.httpx,
        "get",
        lambda url, **kw: httpx.Response(
            200,
            json={
                "issuer": auth.AUTH,
                "jwks_uri": auth.AUTH + "/keys",
                "keys": [dict(jwk, kid="k")],
            },
        ),
    )
    claims = {
        "iss": auth.AUTH,
        "sub": "learner",
        "aud": "app",
        "exp": int(time.time()) + 600,
        "iat": int(time.time()),
        "nonce": "unique",
    }

    def signed(**extra):
        return jwt.encode(
            dict(claims, **extra), key, algorithm="RS256", headers={"kid": "k"}
        )

    assert auth.verify(signed(), "app", "unique")["sub"] == "learner"
    for changes in ({"iss": "other"}, {"aud": "other"}, {"exp": 0}, {"nonce": "other"}):
        with pytest.raises((jwt.InvalidTokenError, auth.PlanError)):
            auth.verify(signed(**changes), "app", "unique")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_windows_account_isolation_refresh_and_logout(tmp_path, monkeypatch):
    store = auth.Accounts(tmp_path)
    hosts = []

    def login(host, client):
        hosts.append(host)
        return client or "A", dict(
            auth.credentials(tokens()), subject="user", email="example@test", expires=0
        )

    monkeypatch.setattr(auth, "authorize", login)
    store.signin()
    store.signin("A")
    assert hosts[0] == hosts[1] and hosts[0].startswith("urn:uuid:")
    assert b"fake-access" not in store.path.read_bytes()
    store.select("A", "model")
    calls = []

    def rotate(client, **kwargs):
        calls.append(kwargs["refresh_token"])
        return dict(tokens(), access_token="replacement", refresh_token="rotated")

    monkeypatch.setattr(auth, "exchange", rotate)
    with ThreadPoolExecutor(2) as pool:
        assert (
            list(pool.map(lambda _: auth.Accounts(tmp_path).token("A"), range(2)))
            == ["replacement"] * 2
        )
    assert calls == ["fake-refresh"]
    monkeypatch.setattr(auth, "authorize", lambda *_: ("A", {"subject": "wrong"}))
    with pytest.raises(auth.PlanError):
        store.signin("A")
    monkeypatch.setattr(auth, "endpoint", lambda name: auth.AUTH + "/revoke")

    def revoke(url, data, **kw):
        assert data["token"] == "rotated"
        return httpx.Response(200)

    monkeypatch.setattr(auth.httpx, "post", revoke)
    assert store.signout("A")
    with store.locked() as saved:
        assert not saved["active"] and saved["accounts"]["A"] == {
            "subject": "user",
            "email": "example@test",
        }
    with pytest.raises(auth.PlanError):
        store.token("A", active_model="model")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows DPAPI")
def test_shared_provider_selection_and_explicit_local_override(monkeypatch, tmp_path):
    from brain.plan_chat import selected

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.delenv("AI_TEACHER_LOCAL_ONLY", raising=False)
    monkeypatch.delenv("AI_TEACHER_PRACTICE", raising=False)
    assert selected() is None
    store = auth.Accounts()
    assert store.selected_models("A") == (None, None)
    assert not store.path.exists()
    with store.locked(write=True) as data:
        data["accounts"]["A"] = auth.credentials(tokens())
    store.select("A", "first")
    chat = selected()
    assert chat.model == "first"
    saved = store.path.read_bytes()
    assert store.selected_models("A") == ("first", None)
    assert store.selected_models("B") == (None, None)
    assert store.token("A", active_model="first") == "fake-access"
    assert store.path.read_bytes() == saved
    with monkeypatch.context() as m:
        m.setenv("AI_TEACHER_LOCAL_ONLY", "1")
        assert selected() is None
    with monkeypatch.context() as m:
        m.setenv("AI_TEACHER_PRACTICE", "1")
        assert selected() is None
    store.select("A", "first", quick="fast")
    assert store.selected_models("A") == ("first", "fast")
    assert selected().for_turn("Quick answer, please").model == "fast"
    assert store.token("A", active_model="first", quick_model="fast") == "fake-access"
    store.select("A", "first")
    with pytest.raises(auth.PlanError, match="Provider changed"):
        store.token("A", active_model="first", quick_model="fast")
    store.select("A", "second")
    with pytest.raises(auth.PlanError, match="Provider changed"):
        chat.store.token(chat.client, active_model=chat.model)
    store.select()
    assert store.selected_models("A") == (None, None)
    assert selected() is None
