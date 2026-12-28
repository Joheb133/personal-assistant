"""Voice preloads stay local, optional and bounded even when cancelled."""

import json
from io import BytesIO
from threading import Event
from unittest.mock import Mock

import pytest

from brain import live_session
from brain.live_session import LocalChat, VoiceWarmup


def test_preload_validates_local_model_and_sends_no_context(monkeypatch):
    calls = []
    closed = []
    info = {"details": {"format": "gguf"}}

    class Response(BytesIO):
        status = 200

    class Connection:
        def __init__(self, host, port, **kwargs):
            assert (host, port) == ("127.0.0.1", 44000)

        def request(self, method, path, body):
            calls.append((method, path, json.loads(body)))

        def getresponse(self):
            if calls[-1][1] == "/api/show":
                return Response(json.dumps(info).encode())
            return Response(b'{"done":true,"done_reason":"load"}')

        def close(self):
            closed.append(True)

    monkeypatch.setenv("AI_TEACHER_OLLAMA_PORT", "44000")
    monkeypatch.setattr(live_session, "HTTPConnection", Connection)
    chat = LocalChat("fake")
    chat.preload(Event())
    assert calls == [
        ("POST", "/api/show", {"model": "fake"}),
        (
            "POST",
            "/api/chat",
            {"model": "fake", "messages": [], "stream": False, "keep_alive": "30s"},
        ),
    ]
    info["remote_host"] = "remote"
    with pytest.raises(ValueError, match="Remote"):
        chat.preload(Event())
    stopped = Event()
    stopped.set()
    chat.preload(stopped)
    assert len(calls) == 3 and calls[-1][1] == "/api/show"
    assert len(closed) == 2


def test_preload_requires_opt_in_and_throttles_even_a_failed_load(monkeypatch):
    monkeypatch.delenv("AI_TEACHER_VOICE_WARMUP", raising=False)
    clock = [0]
    monkeypatch.setattr(live_session, "monotonic", lambda: clock[0])
    warm = VoiceWarmup()
    chat = Mock()
    assert not warm.start(chat)
    monkeypatch.setenv("AI_TEACHER_VOICE_WARMUP", "1")
    assert not warm.start(chat, enabled=False)
    assert not warm.start(None)
    assert not warm.worker
    chat.preload.side_effect = OSError("Unreachable")
    assert warm.start(chat)
    warm.worker.join(2)
    assert not warm.start(chat)
    clock[0] += 15
    assert warm.start(chat)
    warm.worker.join(2)
    assert chat.preload.call_count == 2


def test_only_one_prepare_and_cancellation_before_model_request(monkeypatch):
    warm = VoiceWarmup()
    chat = Mock()
    started = Event()
    release = Event()
    clock = [0]
    monkeypatch.setattr(live_session, "monotonic", lambda: clock[0])

    def prepare():
        started.set()
        release.wait(5)

    assert warm.start(chat, prepare=prepare, enabled=True)
    assert started.wait(2)
    clock[0] += 16
    assert not warm.start(chat, enabled=True)
    warm.cancel()
    release.set()
    warm.worker.join(2)
    chat.preload.assert_not_called()
    assert warm.start(chat, enabled=True)
    warm.worker.join(2)
    chat.preload.assert_called_once_with(warm.stop)
    assert not warm.stop.is_set()
