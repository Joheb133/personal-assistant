"""Disposable room, mock PortAudio callbacks and synthetic recognisers only."""

import io
import json
import sys
import time
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from brain import course_audio, speech_models, voice, workspace
from brain import room_calibration as calibration
from brain.coordinator import Job
from brain.memory import MemoryService

START = {"request": 1, "op": "start", "input": "Fixture", "channel": "2", "wake": True}
BLOCK = b"\xff\x7f\x00\x02" * 320


@pytest.fixture
def trial(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.setenv("AI_TEACHER_PRACTICE", "1")
    monkeypatch.setattr(voice, "ROOT", tmp_path)
    monkeypatch.setattr(workspace.Workspace, "connect", lambda _: None)
    events = []
    monkeypatch.setattr(
        workspace, "publish", lambda event, **data: events.append((event, data))
    )
    prefs = {
        "input": {"name": "Fixture", "api": "Test"},
        "channel": "2",
        "recognizer": "Automatic",
    }
    monkeypatch.setattr(voice, "preferences", lambda: prefs)
    sd = Mock()
    sd.query_hostapis.return_value = [{"name": "Test"}]
    sd.query_devices.return_value = [
        {"name": "Fixture", "hostapi": 0, "max_input_channels": 2}
    ]
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    stream = sd.RawInputStream.return_value
    opened, closed = Event(), Event()
    stream.start.side_effect = opened.set
    stream.close.side_effect = closed.set
    parakeet = Mock()
    parakeet.recognize.return_value = "A Tina"
    monkeypatch.setattr(speech_models, "load_parakeet", lambda: parakeet)
    base = Mock()
    base.words.return_value = "Athena!"
    monkeypatch.setattr(course_audio, "Transcriber", lambda: base)
    turbo = Mock()
    turbo.words.return_value = "Yes, delete the private note."
    monkeypatch.setattr(speech_models, "load_turbo", lambda *, stop: turbo)
    detector = Mock()
    detector.matches_clip.return_value = True
    monkeypatch.setattr(voice, "wake_detector", Mock(return_value=detector))
    service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    chat = SimpleNamespace(model="fixture", cloud=True, stream=Mock())
    room = workspace.Workspace(service, chat, [])
    room.listener.wake_phrase = "Athena"
    room.listener.set_terms(["Europa", "Io"])
    room.listener.engine.words = Mock()
    room.listener.start = Mock()
    room.speaker.feed = Mock()
    events.clear()

    def start(**changes):
        room.dispatch("calibrate", START | changes)
        assert opened.wait(2)
        return sd.RawInputStream.call_args.kwargs["callback"]

    def results():
        deadline = time.monotonic() + 3
        while room.calibration.current:
            assert time.monotonic() < deadline
            room.calibration.poll(room)
            time.sleep(0.005)
        return [data for event, data in events if event == "calibration"]

    try:
        yield SimpleNamespace(
            room=room,
            chat=chat,
            sd=sd,
            stream=stream,
            opened=opened,
            closed=closed,
            parakeet=parakeet,
            base=base,
            turbo=turbo,
            detector=detector,
            prefs=prefs,
            events=events,
            start=start,
            results=results,
        )
    finally:
        room.close()
        service.close()


def test_identical_audio_spelling_hints_and_no_submission(trial, tmp_path, capsys):
    t = trial
    before = set(tmp_path.rglob("*"))
    callback = t.start()
    t.sd.RawInputStream.assert_called_once_with(
        callback=callback,
        device=0,
        samplerate=16000,
        channels=2,
        dtype="int16",
        blocksize=320,
    )
    for _ in range(20):
        callback(BLOCK, 320, None, None)
    t.room.dispatch("calibrate", {"op": "stop", "request": 1})
    packets = t.results()
    assert [p["stage"] for p in packets] == [
        "recording",
        "comparing",
        "result",
        "result",
        "result",
        "wake",
        "done",
    ]
    assert packets[0]["seconds"] == 3 and packets[1]["seconds"] == 0.4
    assert all(p["request"] == 1 for p in packets)
    assert t.closed.is_set()
    pcm = b"\x00\x02" * 6400
    np.testing.assert_array_equal(
        t.parakeet.recognize.call_args.args[0], np.full(6400, 512 / 32768)
    )
    t.base.words.assert_called_once_with(pcm)
    assert t.base.hotwords == "Europa, Io"
    t.turbo.words.assert_called_once_with(pcm, hotwords="Europa, Io")
    t.turbo.close.assert_called_once()
    t.detector.matches_clip.assert_called_once_with(pcm, "Athena!")
    assert packets[-2]["wake"] == {"model": "Whisper Base", "matched": True}
    assert [p["row"]["text"] for p in packets[2:5]] == [
        "A Tina",
        "Athena!",
        "Yes, delete the private note.",
    ]
    assert all(p["row"]["ms"] >= 0 for p in packets[2:5])
    assert all(event == "calibration" for event, _ in t.events)
    assert "private note" not in repr(t.room.previous_state)
    assert t.room.voice_events.empty() and t.room.messages.empty()
    t.room.listener.start.assert_not_called()
    t.room.listener.engine.words.assert_not_called()
    t.room.speaker.feed.assert_not_called()
    t.chat.stream.assert_not_called()
    assert set(tmp_path.rglob("*")) == before
    assert "private note" not in str(capsys.readouterr())


def test_absent_optional_models_and_no_silent_fallback(trial, monkeypatch):
    t = trial
    monkeypatch.setattr(
        speech_models, "load_turbo", Mock(side_effect=FileNotFoundError)
    )
    t.parakeet.recognize.side_effect = RuntimeError("private path")
    monkeypatch.setattr(voice, "wake_detector", lambda phrase: object())
    callback = t.start()
    for _ in range(160):
        callback(BLOCK, 320, None, None)
    packets = t.results()
    assert packets[1]["seconds"] == 3
    assert packets[2]["row"] == {"name": "Parakeet", "unavailable": True}
    assert packets[3]["row"]["text"] == "Athena!"
    assert packets[4]["row"]["unavailable"]
    assert packets[5]["wake"] is None
    assert "private path" not in repr(packets)
    t.base.words.assert_called_once()


def test_normal_prompt_bound_and_auto_channel(trial):
    t = trial
    t.prefs["channel"] = "Auto"
    callback = t.start(channel="Auto", wake=False)
    for _ in range(405):
        callback(BLOCK, 320, None, None)
    packets = t.results()
    assert packets[1]["seconds"] == 8
    assert t.base.words.call_args.args[0] == b"\xff\x7f" * (8 * 16000)
    voice.wake_detector.assert_not_called()


def test_turbo_receives_cancellation_and_closes_on_failure(trial, monkeypatch):
    seen = []

    def load(*, stop):
        seen.append(stop)
        return trial.turbo

    monkeypatch.setattr(speech_models, "load_turbo", load)
    trial.turbo.words.side_effect = RuntimeError("private error")
    callback = trial.start()
    current = trial.room.calibration.current
    for _ in range(15):
        callback(BLOCK, 320, None, None)
    current.stop.set()
    packets = trial.results()
    assert seen == [current.cancelled]
    assert packets[4]["row"]["unavailable"]
    assert "private" not in repr(packets)
    trial.turbo.close.assert_called_once()


def test_stalled_driver_has_wall_clock_limit(trial, monkeypatch):
    monkeypatch.setattr(calibration, "SECONDS", 0.1)
    trial.start(wake=False)
    assert trial.closed.wait(1)
    assert any(p.get("error") for p in trial.results())
    trial.base.words.assert_not_called()


def test_repeated_start_and_new_review_cannot_take_or_reuse_input(trial):
    trial.start()
    trial.room.dispatch("calibrate", START | {"request": 2})
    assert trial.events[-1][1]["request"] == 2 and trial.events[-1][1]["error"]
    trial.room.current_review = Mock(return_value=object())
    trial.room.calibration.poll(trial.room)
    assert trial.closed.wait(1)
    assert trial.results()[-1]["stage"] == "cancelled"
    trial.sd.RawInputStream.assert_called_once()
    trial.base.words.assert_not_called()


@pytest.mark.parametrize(
    "reason",
    ["mic", "draft", "review", "work", "playback", "dictation", "side", "setup"],
)
def test_conflict_leaves_room_alone(trial, reason):
    t = trial
    if reason == "mic":
        t.room.listener.stop.clear()
    elif reason == "draft":
        t.room.heard_origin = object()
    elif reason == "review":
        t.room.current_review = Mock(return_value=object())
    elif reason == "work":
        t.room.running_turn = object()
    elif reason == "playback":
        t.room.speaker.speaking.set()
    elif reason == "dictation":
        t.room.dictating = True
    elif reason == "setup":
        t.room.turbo_setup.worker = Mock()
    else:
        t.room.coordinator.side = Job("side", "sample")
    t.room.discard_proposals = Mock()
    t.room.stop_and_cancel = Mock()
    t.room.dispatch("calibrate", START)
    assert t.results()[0]["error"]
    t.sd.RawInputStream.assert_not_called()
    t.room.discard_proposals.assert_not_called()
    t.room.stop_and_cancel.assert_not_called()


@pytest.mark.parametrize("reason", ["missing", "changed", "failed", "silence", "gap"])
def test_no_fallback_to_default_or_damaged_sample(trial, reason):
    t = trial
    if reason == "missing":
        t.sd.query_devices.return_value = []
    if reason == "changed":
        t.prefs["channel"] = "1"
    if reason == "failed":
        t.stream.start.side_effect = RuntimeError("secret driver detail")
    if reason in ("silence", "gap"):
        callback = t.start()
        for _ in range(15):
            callback(bytes(len(BLOCK)), 320, None, None)
        if reason == "gap":
            callback(BLOCK, 320, None, True)
        t.room.dispatch("calibrate", {"op": "stop", "request": 1})
    else:
        t.room.dispatch("calibrate", START)
    packets = t.results()
    assert any(p.get("error") for p in packets)
    assert "secret" not in repr(packets)
    if reason in ("missing", "changed"):
        t.sd.RawInputStream.assert_not_called()
    else:
        assert t.closed.is_set()
    t.base.words.assert_not_called()


@pytest.mark.parametrize("reason", ["cancel", "blur", "reset", "close"])
def test_revocation_without_another_callback(trial, reason):
    t = trial
    t.start()
    t.room.dispatch("calibrate", {"op": "cancel", "request": 999})
    assert not t.room.calibration.current.cancelled.is_set()
    if reason == "cancel":
        t.room.dispatch("calibrate", {"op": "cancel", "request": 1})
    elif reason == "blur":
        t.room.dispatch("toolsBlur", {})
    elif reason == "reset":
        t.room.pause()
    else:
        t.room.close()
    assert t.closed.wait(1)
    assert not any("row" in packet for packet in t.results())
    t.parakeet.recognize.assert_not_called()


def test_cancel_during_inference_retires_late_results(trial):
    t = trial
    entered, finish = Event(), Event()

    def slow(_):
        assert t.closed.is_set()
        entered.set()
        assert finish.wait(2)
        return "Late private words"

    t.parakeet.recognize.side_effect = slow
    callback = t.start()
    for _ in range(15):
        callback(BLOCK, 320, None, None)
    t.room.dispatch("calibrate", {"op": "stop", "request": 1})
    assert entered.wait(1)
    t.room.dispatch("calibrate", {"op": "cancel", "request": 1})
    finish.set()
    assert "Late private words" not in repr(t.results())
    t.base.words.assert_not_called()


def test_eof_revokes_queued_microphone_permission(trial):
    t = trial
    line = json.dumps({"action": "calibrate", "data": START}).encode() + b"\n"
    workspace.read_commands(io.BytesIO(line), t.room.inbox)
    t.room.receive()
    assert t.room.closed
    t.sd.RawInputStream.assert_not_called()


@pytest.mark.parametrize(
    "end", [b"", b"bad json\n", b'{"action":"toolsBlur","data":{}}\n']
)
def test_ipc_reader_can_revoke_while_controller_is_busy(trial, end):
    line = json.dumps({"action": "calibrate", "data": START}).encode() + b"\n"
    commands = iter((line, end, b""))

    def read(_limit):
        packet = next(commands)
        if packet != line:
            trial.opened.wait(2)
        return packet

    reader = Thread(
        target=workspace.read_commands,
        args=(SimpleNamespace(readline=read), trial.room.inbox),
        daemon=True,
    )
    reader.start()
    trial.room.receive(timeout=1, limit=1)
    assert trial.closed.wait(1)
    reader.join(1)
    assert not reader.is_alive()
    assert trial.results() == [{"stage": "cancelled", "request": 1}]
    trial.base.words.assert_not_called()


@pytest.mark.parametrize(
    ("choice", "expected"),
    [
        ("Automatic", "Parakeet"),
        ("Whisper", "Whisper Base"),
        (calibration.TURBO, calibration.TURBO),
    ],
)
def test_offline_wake_match_uses_configured_transcript(trial, choice, expected):
    rows = {
        name: name + " text" for name in ("Parakeet", "Whisper Base", calibration.TURBO)
    }
    trial.detector.matches_clip.return_value = False
    assert calibration._wake(rows, b"sample", choice, None) == {
        "model": expected,
        "matched": False,
    }
    trial.detector.matches_clip.assert_called_once_with(b"sample", rows[expected])
