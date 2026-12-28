"""Exercise browser registration decisions without changing a real browser or registry."""

import json
import struct
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain import study_bridge as bridge


@pytest.fixture
def browsers(tmp_path, monkeypatch):
    state = dict.fromkeys(bridge.BROWSERS, tmp_path / "old" / "study-host.json")
    monkeypatch.setattr(bridge, "ROOT", tmp_path)
    monkeypatch.setattr(bridge, "registrations", lambda: state.copy())
    monkeypatch.setattr(bridge, "_set", state.__setitem__)
    monkeypatch.setattr(bridge, "check_launch", Mock())
    return state


@pytest.mark.parametrize("remove", [False, True])
def test_preflight_leaves_mixed_installations_alone(browsers, remove):
    browsers[bridge.BROWSERS[0]] = None
    before = browsers.copy()
    with pytest.raises(RuntimeError, match="another checkout"):
        bridge.register(remove)
    assert browsers == before
    assert not (bridge.ROOT / "data").exists()


@pytest.mark.parametrize("answer", ["", "yes", "check"])
def test_check_and_cancel_keep_the_old_checkout(browsers, answer, monkeypatch):
    before = browsers.copy()
    ask = Mock(return_value=answer)
    monkeypatch.setattr("builtins.input", ask)
    bridge.setup(check_only=answer == "check")
    assert ask.call_count == int(answer != "check")
    assert browsers == before
    assert not (bridge.ROOT / "data").exists()


def test_explicit_switch_checks_the_shown_paths_and_restricts_origin(
    browsers, monkeypatch
):
    previous = browsers.copy()
    browsers[bridge.BROWSERS[0]] = None
    with pytest.raises(RuntimeError, match="changed"):
        bridge.register(confirmed=previous)
    assert not (bridge.ROOT / "data").exists()
    monkeypatch.setattr("builtins.input", lambda _: "USE")
    bridge.setup()
    manifest = bridge.ROOT / "data" / "study-host.json"
    assert set(browsers.values()) == {manifest}
    details = json.loads(manifest.read_text())
    assert details["allowed_origins"] == [bridge.ORIGIN]
    assert details["path"] == str(bridge.ROOT / "scripts" / "course-host.cmd")
    bridge.register(remove=True)
    assert not manifest.exists() and not any(browsers.values())


def test_failed_switch_restores_the_original_registrations(browsers, monkeypatch):
    browsers[bridge.BROWSERS[1]] = None
    before = browsers.copy()

    def fail_last(browser, value):
        if browser == bridge.BROWSERS[-1]:
            raise PermissionError()
        browsers[browser] = value

    monkeypatch.setattr(bridge, "_set", fail_last)
    with pytest.raises(PermissionError):
        bridge.register(confirmed=before)
    assert browsers == before


def test_native_probe_is_disposable_and_refuses_old_hosts(monkeypatch, tmp_path):
    def packet(**event):
        data = json.dumps(event).encode()
        return struct.pack("<I", len(data)) + data

    monkeypatch.setattr(bridge, "ROOT", tmp_path)
    hello = packet(op="hello", reviewAck=True, spokenDraft=True)
    result = SimpleNamespace(stdout=hello + packet(op="ready"))
    launch = Mock(return_value=result)
    monkeypatch.setattr(bridge.subprocess, "run", launch)
    with pytest.raises(RuntimeError, match="version"):
        bridge.check_launch()
    result.stdout = hello + packet(op="ready", quickPractice=True)
    bridge.check_launch()
    env = launch.call_args.kwargs["env"]
    assert env["AI_TEACHER_LOCAL_ONLY"] == "1"
    assert env["AI_TEACHER_LEGACY_VAULTS"] == "{}"
    assert env["AI_TEACHER_DB_PATH"] != env["AI_TEACHER_VAULT_PATH"]
    assert b"study.invalid" in launch.call_args.kwargs["input"]
