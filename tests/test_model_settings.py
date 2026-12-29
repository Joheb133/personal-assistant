"""Disposable account picker and private Electron pipe tests."""

import io
import json
import sys
import time
from contextlib import nullcontext
from threading import Event
from unittest.mock import Mock

import pytest

from brain import model_settings as settings
from brain.plan_auth import USAGE, PlanError


@pytest.fixture
def store(monkeypatch):
    for flag in ("AI_TEACHER_LOCAL_ONLY", "AI_TEACHER_PRACTICE"):
        monkeypatch.delenv(flag, raising=False)
    data = {
        "host": "private-host",
        "accounts": {
            "private-client": {
                "email": "Fake A",
                "access_token": "private-token",
                "refresh_token": "private-refresh",
                "id_token": "private-id",
                "subject": "private-subject",
            },
            "private-second": {"email": "Fake B"},
        },
        "active": ["private-client", "tutor"],
        "quick": "fast",
    }
    fake = Mock()
    fake.locked.return_value = nullcontext(data)
    fake.models.return_value = {"fast": "Fast", "tutor": "Tutor"}
    monkeypatch.setattr(settings, "Accounts", lambda: fake)
    return fake


def loaded(picker):
    accounts = picker.handle({"command": "refresh"})
    assert "private" not in json.dumps(accounts)
    assert accounts["accounts"][1]["connected"] is False
    account = accounts["selected"]
    models = picker.handle({"command": "load", "account": account})
    assert "private" not in json.dumps(models)
    assert models["main"] == models["models"][1]["id"]
    assert models["quick"] == models["models"][0]["id"]
    return {
        "command": "enable",
        "account": account,
        "main": models["main"],
        "quick": models["quick"],
    }


@pytest.mark.parametrize("same", [False, True])
def test_verifies_distinct_selections_and_only_welcomes_once(store, monkeypatch, same):
    verify = Mock()
    monkeypatch.setattr(settings, "check_models", verify)
    picker = settings.ModelSettings()
    request = loaded(picker)
    if same:
        request["quick"] = request["main"]
    result = picker.handle(request)
    verify.assert_called_once_with(
        store, "private-client", ["tutor"] if same else ["tutor", "fast"], picker.budget
    )
    store.select.assert_called_once_with(
        "private-client", "tutor", quick=None if same else "fast"
    )
    assert "Manage usage" in result["message"]
    assert "Manage usage" not in picker.handle(loaded(picker))["message"]


def test_rejects_cross_account_unlisted_and_expired_choices(store, monkeypatch):
    verify = Mock()
    monkeypatch.setattr(settings, "check_models", verify)
    picker = settings.ModelSettings()
    pair = loaded(picker)
    other = next(key for key in picker.accounts if key != pair["account"])
    for change in (
        {"account": other},
        {"main": "tutor"},
        {"quick": "fast"},
        {"quick": []},
        {"account": None},
        {"url": "https://invalid.example"},
    ):
        assert "error" in picker.handle({**pair, **change})
    store.models.side_effect = PlanError("Sign in again.")
    assert "error" in picker.handle({"command": "load", "account": pair["account"]})
    assert "error" in picker.handle(pair)
    picker.handle({"command": "refresh"})
    assert "error" in picker.handle({"command": "signout", "account": other})
    store.signout.assert_not_called()
    store.select.assert_not_called()
    verify.assert_not_called()


def test_failed_checks_do_not_save_or_forward_diagnostics(store, monkeypatch):
    picker = settings.ModelSettings()
    request = loaded(picker)
    monkeypatch.setattr(
        settings, "check_models", Mock(side_effect=RuntimeError("private-secret"))
    )
    assert "private" not in picker.handle(request)["error"]
    store.select.assert_not_called()
    store.locked.side_effect = OSError("private-path")
    assert "private" not in picker.handle({"command": "refresh"})["error"]


def test_add_reconnect_signout_and_local(store):
    picker = settings.ModelSettings()
    store.signin.return_value = "private-second"
    view = picker.handle({"command": "signin", "account": ""})
    store.signin.assert_called_once_with(None)
    store.models.assert_not_called()
    view = picker.handle({"command": "signin", "account": view["selected"]})
    store.signin.assert_called_with("private-second")
    store.signout.return_value = False
    result = picker.handle({"command": "signout", "account": view["selected"]})
    store.signout.assert_called_once_with("private-second")
    assert "Remote revocation unconfirmed" in result["message"]
    store.signout.return_value = True
    result = picker.handle({"command": "signout", "account": result["selected"]})
    assert result["message"] == "Signed out."
    assert "Local" in picker.handle({"command": "local"})["message"]
    store.select.assert_called_once_with()


def test_usage_opens_only_official_page(store, monkeypatch):
    browser = Mock(return_value=False)
    monkeypatch.setattr(settings.webbrowser, "open", browser)
    picker = settings.ModelSettings()
    assert "error" in picker.handle({"command": "usage", "url": "invalid"})
    browser.assert_not_called()
    assert "browser" in picker.handle({"command": "usage"})["error"]
    browser.assert_called_once_with(USAGE)


@pytest.mark.parametrize("flag", ["AI_TEACHER_LOCAL_ONLY", "AI_TEACHER_PRACTICE"])
def test_isolated_launch_never_opens_store_or_browser(monkeypatch, flag):
    monkeypatch.setenv(flag, "1")
    accounts = Mock()
    browser = Mock()
    monkeypatch.setattr(settings, "Accounts", accounts)
    monkeypatch.setattr(settings.webbrowser, "open", browser)
    picker = settings.ModelSettings()
    for command in ["refresh", "usage", "local", "signin", "load", "enable", "signout"]:
        assert "error" in picker.handle({"command": command})
    accounts.assert_not_called()
    browser.assert_not_called()


def test_background_signin_does_not_block_or_queue_more_work(store):
    picker = settings.ModelSettings()
    started, release = Event(), Event()

    def wait(client):
        started.set()
        release.wait(3)
        raise PlanError("ChatGPT authorization cancelled.")

    store.signin.side_effect = wait
    picker.start({"command": "signin", "account": ""})
    try:
        assert started.wait(2)
        assert picker.poll() is None
        picker.start({"command": "local"})
    finally:
        release.set()
    deadline = time.monotonic() + 2
    while (result := picker.poll()) is None:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert "cancelled" in result["error"]
    assert not picker.pending
    store.select.assert_not_called()


def test_workspace_only_dispatches_settings_outside_practice():
    from brain.workspace import Workspace

    client = Workspace.__new__(Workspace)
    client.classic = False
    client.practice = True
    client.model_settings = Mock()
    request = {"command": "signin", "account": ""}
    client.dispatch("models", request)
    client.model_settings.start.assert_not_called()
    client.practice = False
    client.dispatch("models", request)
    client.model_settings.start.assert_called_once_with(request)


@pytest.mark.parametrize(
    "bad",
    [
        b"[]\n",
        b"invalid\n",
        b'{"action":"send","data":{}}\n',
        b'{"action":"models","data":{}}' + b" " * 4096 + b"\n",
        b'{"action":"models","data":[]}' + b"\n",
    ],
)
def test_shortcut_pipe_has_only_model_commands_and_no_credentials(store, bad):
    line = b'{"action":"models","data":{"command":"refresh"}}\n'
    output = io.StringIO()
    settings.serve(io.BytesIO(line + bad + line), output)
    assert "private" not in output.getvalue()
    assert json.loads(output.getvalue())["event"] == "models"
    store.locked.assert_called_once_with()


def test_shortcut_bypasses_provider_startup(monkeypatch):
    monkeypatch.setenv("AI_TEACHER_UI_ARGS", "invalid")
    monkeypatch.setenv("ELECTRON_RUN_AS_NODE", "1")
    monkeypatch.setattr(settings.Path, "is_file", lambda _: True)
    spawn = Mock()
    monkeypatch.setattr(settings.subprocess, "Popen", spawn)
    settings.launch()
    args, kwargs = spawn.call_args
    assert args[0][0].endswith("electron.exe")
    assert args[0][-1] == "--assistant-models"
    assert kwargs["env"]["AI_TEACHER_UI_PYTHON"] == sys.executable
    assert not {"AI_TEACHER_UI_ARGS", "ELECTRON_RUN_AS_NODE"} & kwargs["env"].keys()
