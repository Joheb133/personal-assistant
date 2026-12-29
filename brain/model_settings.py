"""Athena's account and model picker. Keep OAuth, tokens and provider work in Python."""

import argparse
import json
import os
import subprocess
import sys
import webbrowser
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Thread
from uuid import uuid4

from .plan_auth import USAGE, Accounts, PlanError
from .plan_chat import PlanChat
from .provider_budget import BudgetError, ProviderBudget


def launch():
    """Open just the picker, even if the configured provider won't start."""
    root = Path(__file__).resolve().parents[1]
    desktop = root / "desktop"
    shell = desktop / "node_modules" / "electron" / "dist" / "electron.exe"
    if not shell.is_file():
        raise SystemExit("Install Athena first with npm ci --prefix desktop.")
    env = dict(os.environ, AI_TEACHER_UI_PYTHON=sys.executable)
    env.pop("ELECTRON_RUN_AS_NODE", None)
    env.pop("AI_TEACHER_UI_ARGS", None)
    return subprocess.Popen(
        [str(shell), str(desktop), "--assistant-models"], cwd=root, env=env
    )


def check_models(store, client, names, budget):
    prompt = "Reply with only the word ready."
    chats = [
        PlanChat(store, client, name, testing=True, budget=budget) for name in names
    ]
    slots = budget.reserve_many(len(chats))
    try:
        for chat in chats:
            chat.prepare(prompt, (), None, chat.style(prompt))
        for chat, slot in zip(chats, slots, strict=True):
            result = "".join(chat.stream(prompt, (), None, Event(), reservation=slot))
            if not result.strip():
                raise PlanError("Model check returned no text.")
    finally:
        for slot in slots:
            slot.release()


class ModelSettings:
    """One allowance per window. Only current, account-bound choices can be tested."""

    def __init__(self):
        self.budget = ProviderBudget(plan=True)
        self.store = None
        self.accounts = {}
        self.models = {}
        self.loaded = None
        self.pending = False
        self.results = SimpleQueue()

    def start(self, data):
        # The room's event loop owns pending and publishes completed jobs.
        if self.pending:
            return

        def run():
            self.results.put(self.handle(data))

        self.pending = True
        Thread(target=run, daemon=True).start()

    def poll(self):
        if self.pending:
            try:
                result = self.results.get_nowait()
            except Empty:
                return None
            self.pending = False
            return result
        return None

    def handle(self, data):
        try:
            if any(
                os.getenv(flag) == "1"
                for flag in ("AI_TEACHER_PRACTICE", "AI_TEACHER_LOCAL_ONLY")
            ):
                raise PlanError(
                    "Model settings are unavailable in local-only sessions."
                )
            if self.store is None:
                self.store = Accounts()
            return self._command(data)
        except (PlanError, BudgetError) as exc:
            return {"error": str(exc)}
        except Exception:  # noqa: BLE001 - never forward credentials or diagnostics
            return {
                "error": "Could not access model settings. Check your connection, "
                "refresh accounts or try signing in again."
            }

    def _refresh(self, message="", chosen=None):
        self.accounts.clear()
        self.models.clear()
        self.loaded = None
        with self.store.locked() as data:
            active = data["active"]
            selected = chosen or (active and active[0])
            accounts = []
            current = ""
            for number, (client, profile) in enumerate(data["accounts"].items(), 1):
                key = uuid4().hex
                self.accounts[key] = client
                if client == selected:
                    current = key
                accounts.append(
                    {
                        "id": key,
                        "label": f"{number} · {profile['email']}",
                        "connected": bool(profile.get("refresh_token")),
                    }
                )
            default = "Local · Ollama"
            if active:
                default = "ChatGPT plan · " + active[1]
                if quick := data.get("quick"):
                    default += " · Quick " + quick
            return {
                "accounts": accounts,
                "selected": current,
                "default": default,
                "message": message,
            }

    def _load(self, client):
        self.loaded = None
        self.models.clear()
        choices = self.store.models(client)
        with self.store.locked() as data:
            active = data["active"]
            same = active and active[0] == client
            main = active[1] if same else None
            quick = data.get("quick") if same else None
        if not choices:
            raise PlanError("No models available for this ChatGPT account.")
        self.loaded = client
        self.models = {uuid4().hex: slug for slug in choices}
        return {
            "models": [
                {"id": key, "label": f"{choices[slug]} ({slug})"}
                for key, slug in self.models.items()
            ],
            "main": next((k for k, v in self.models.items() if v == main), ""),
            "quick": next((k for k, v in self.models.items() if v == quick), ""),
        }

    def _command(self, data):
        command = data.get("command")
        if data == {"command": "refresh"}:
            return self._refresh()
        if data == {"command": "usage"}:
            if not webbrowser.open(USAGE):
                raise PlanError("Could not open your default browser.")
            return {"message": "Opened ChatGPT usage in your browser."}
        if data == {"command": "local"}:
            self.store.select()
            return self._refresh(
                "Local Ollama selected. Restart Athena or start a new Study Along session."
            )
        key = data.get("account")
        if not isinstance(key, str) or (key and key not in self.accounts):
            raise PlanError("Refresh accounts and choose one again.")
        client = self.accounts.get(key)
        if set(data) == {"command", "account"}:
            if command == "signin":
                self.models.clear()
                issued = self.store.signin(client)
                return self._refresh("Signed in.", issued)
            if client and command == "load":
                return self._load(client)
            if client and command == "signout":
                revoked = self.store.signout(client)
                return self._refresh(
                    "Signed out."
                    if revoked
                    else "Signed out locally. Remote revocation unconfirmed. "
                    "Disconnect in ChatGPT settings."
                )
        if (
            command != "enable"
            or set(data) != {"command", "account", "main", "quick"}
            or not client
            or self.loaded != client
            or not isinstance(data["main"], str)
            or data["main"] not in self.models
            or not isinstance(data["quick"], str)
            or (data["quick"] and data["quick"] not in self.models)
        ):
            raise PlanError("Load models for this account and select a model first.")
        main = self.models[data["main"]]
        quick = self.models.get(data["quick"])
        if quick == main:
            quick = None
        check_models(
            self.store, client, [main, quick] if quick else [main], self.budget
        )
        self.store.select(client, main, quick=quick)
        with self.store.locked(write=True) as saved:
            welcome = not saved.get("welcomed")
            saved["welcomed"] = True
        message = "Model verified. Restart Athena or start a new Study Along session."
        if welcome:
            message += " Eligible requests use your ChatGPT plan. Manage usage and limits in ChatGPT settings."
        return self._refresh(message)


def serve(stream, output):
    """Dedicated shortcut process. No session, vault, microphone or provider startup."""
    settings = ModelSettings()
    while line := stream.readline(4097):
        if len(line) > 4096 or not line.endswith(b"\n"):
            return
        try:
            packet = json.loads(line)
        except ValueError:
            return
        if (
            not isinstance(packet, dict)
            or packet.get("action") != "models"
            or not isinstance(packet.get("data"), dict)
        ):
            return
        result = settings.handle(packet["data"])
        print(json.dumps({"event": "models", **result}), file=output, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--open", action="store_true", help="Open Assistant Models in Athena"
    )
    if parser.parse_args().host:
        serve(sys.stdin.buffer, sys.stdout)
    else:
        raise SystemExit(launch().wait())


if __name__ == "__main__":
    main()
