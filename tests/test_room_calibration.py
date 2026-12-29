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

from brain import athena_wake, course_audio, speech_models, voice, workspace
from brain import room_calibration as calibration
from brain.coordinator import Job
from brain.course_audio import Transcriber
from brain.memory import MemoryService

START = {
    "request": 1,
    "op": "start",
    "input": "Fixture",
    "channel": "2",
    "wake": "Athena",
}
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
    monkeypatch.setattr(course_audio, "Transcriber", Mock(return_value=base))
    turbo = Mock()
    turbo.words.return_value = "Yes, delete the private note."
    monkeypatch.setattr(speech_models, "load_turbo", lambda *, stop: turbo)
    verifier = Mock(return_value=True)
    monkeypatch.setattr(athena_wake, "load", Mock(return_value=verifier))
    service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    chat = SimpleNamespace(model="fixture", cloud=True, stream=Mock())
    room = workspace.Workspace(service, chat, [])
    room.listener.wake_phrase = "Hey Jarvis"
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
            verifier=verifier,
            prefs=prefs,
            events=events,
            start=start,
            results=results,
        )
    finally:
        room.close()
        service.close()


@pytest.fixture
def lesson(trial):
    # Start at a paced break with no queued audio. Drive the idle pass explicitly.
    speaker = trial.room.speaker
    speaker.begin_reply("Recursion", plan=SimpleNamespace(paced=True))
    reply = speaker.reply = speaker.recording
    reply.append("A function calls itself.")
    reply.append("Each call solves a smaller problem.", paragraph=True)
    reply.cursor = 1
    speaker.recording = None
    speaker.output = Mock()
    model = Mock()
    model.create.return_value = ("next clip", 24000)
    speaker.factory = lambda: model
    return speaker, model


def assert_lesson_resumes(speaker):
    reply = speaker.reply
    assert reply.held and reply.cursor == 1
    speaker.output.assert_not_called()
    speaker.replay("resume")
    for stage in (speaker.text, speaker.audio):
        with stage.all_tasks_done:
            assert stage.all_tasks_done.wait_for(
                lambda q=stage: not q.unfinished_tasks, 2
            )
    speaker.output.assert_called_once_with("next clip", 24000, speaker.stop)
    assert not reply.held and reply.cursor == 2


@pytest.mark.parametrize("fail", [False, True])
def test_held_clip_refuses_comparison_until_synthesis_exits(trial, lesson, fail):
    speaker, model = lesson
    entered, finish = Event(), Event()

    def prepare(*args, **kwargs):
        entered.set()
        assert finish.wait(3)
        if fail:
            raise RuntimeError
        return "next clip", 24000

    model.create.side_effect = prepare
    worker = Thread(target=speaker._prepare_next, args=(model,))
    worker.start()
    try:
        assert entered.wait(1)
        trial.room.dispatch("calibrate", START)
        assert trial.room.calibration.current is None
        assert "playback" in trial.events[-1][1]["error"]
        trial.sd.RawInputStream.assert_not_called()
    finally:
        finish.set()
        worker.join(2)
    assert not worker.is_alive()
    trial.start(request=2)
    trial.room.dispatch("calibrate", {"op": "cancel", "request": 2})
    assert trial.results()[-1]["stage"] == "cancelled"
    model.create.side_effect = None
    assert_lesson_resumes(speaker)
    assert model.create.call_count == (2 if fail else 1)


@pytest.mark.parametrize("failure", ["capture", "launch"])
def test_failed_comparison_releases_held_clip(trial, lesson, failure, monkeypatch):
    speaker, model = lesson
    if failure == "launch":
        thread = Mock()
        thread.return_value.start.side_effect = RuntimeError("secret")
        monkeypatch.setattr(calibration, "Thread", thread)
    else:
        trial.stream.start.side_effect = RuntimeError("secret")
    trial.room.dispatch("calibrate", START)
    packets = trial.results()
    assert any(p.get("error") for p in packets) and "secret" not in repr(packets)
    speaker._prepare_next(model)
    model.create.assert_called_once()
    assert_lesson_resumes(speaker)


@pytest.mark.parametrize("end", ["done", "cancelled"])
def test_comparison_defers_held_clip_until_worker_exits(trial, lesson, end):
    speaker, model = lesson
    entered, finish = Event(), Event()

    def recognize(_):
        entered.set()
        assert finish.wait(3)
        return "Athena"

    trial.parakeet.recognize.side_effect = recognize
    callback = trial.start()
    try:
        speaker._prepare_next(model)
        model.create.assert_not_called()
        for _ in range(15):
            callback(BLOCK, 320, None, None)
        trial.room.dispatch("calibrate", {"op": "stop", "request": 1})
        assert entered.wait(1)
        if end == "cancelled":
            trial.room.dispatch("calibrate", {"op": "cancel", "request": 1})
        speaker._prepare_next(model)
        model.create.assert_not_called()
        assert speaker.reply.prepared is None
    finally:
        finish.set()
    assert trial.results()[-1]["stage"] == end
    speaker._prepare_next(model)
    model.create.assert_called_once()
    assert_lesson_resumes(speaker)
    model.create.assert_called_once()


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
    athena_wake.load.assert_not_called()
    assert packets[-2]["wake"] == {"model": "Whisper Base", "exact": True}
    assert t.room.listener.wake_phrase == "Hey Jarvis"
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
    t.prefs["recognizer"] = calibration.TURBO
    callback = t.start(experimental=True)
    for _ in range(160):
        callback(BLOCK, 320, None, None)
    packets = t.results()
    assert packets[1]["seconds"] == 3
    assert packets[2]["row"] == {"name": "Parakeet", "unavailable": True}
    assert packets[3]["row"]["text"] == "Athena!"
    assert packets[4]["row"]["unavailable"]
    assert packets[5]["wake"] is None
    athena_wake.load.assert_not_called()
    assert "private path" not in repr(packets)
    t.base.words.assert_called_once()


def test_missing_wake_runtime_preserves_transcripts(trial, monkeypatch):
    monkeypatch.setattr(voice, "wake_detector", Mock(side_effect=ImportError))
    callback = trial.start(experimental=True)
    for _ in range(150):
        callback(BLOCK, 320, None, None)
    packets = trial.results()
    assert packets[3]["row"]["text"] == "Athena!"
    assert packets[-2]["wake"] is None
    assert packets[-1]["stage"] == "done"


def test_normal_prompt_bound_and_auto_channel(trial):
    t = trial
    t.prefs["channel"] = "Auto"
    callback = t.start(channel="Auto", wake=None)
    for _ in range(405):
        callback(BLOCK, 320, None, None)
    packets = t.results()
    assert packets[1]["seconds"] == 8
    assert t.base.words.call_args.args[0] == b"\xff\x7f" * (8 * 16000)
    assert all("wake" not in p for p in packets)
    athena_wake.load.assert_not_called()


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
    trial.start(wake=None)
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


def test_hidden_model_verification_must_finish_before_recording(trial, monkeypatch):
    room = trial.room
    settings = room.model_settings
    entered, finish = Event(), Event()

    def verify(data):
        entered.set()
        assert finish.wait(3)
        return {"message": "Verified"}

    monkeypatch.setattr(settings, "handle", verify)
    room.practice = False
    room.dispatch(
        "models", {"command": "enable", "account": "fake", "main": "test", "quick": ""}
    )
    try:
        assert entered.wait(1)
        # Closing the settings panel does not cancel its background request.
        room.dispatch("calibrate", START)
        assert settings.pending and room.calibration.current is None
        assert "model settings" in trial.events[-1][1]["error"]
        trial.sd.RawInputStream.assert_not_called()
    finally:
        finish.set()
    deadline = time.monotonic() + 2
    while settings.pending:
        assert time.monotonic() < deadline
        room.push_state()
        time.sleep(0.005)
    assert ("models", {"message": "Verified"}) in trial.events
    trial.start(request=2)
    room.dispatch("calibrate", {"op": "cancel", "request": 1})
    assert not room.calibration.current.cancelled.is_set()
    room.dispatch("calibrate", {"op": "cancel", "request": 2})
    assert trial.results()[-1] == {"request": 2, "stage": "cancelled"}
    trial.sd.RawInputStream.assert_called_once()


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
    rows = dict.fromkeys(("Parakeet", "Whisper Base", calibration.TURBO), "Athena")
    rows[expected] = "Asina!"
    pcm = BLOCK * 10
    assert calibration._wake(rows, pcm, choice, None, "Athena", True, lambda: True) == {
        "model": expected,
        "exact": False,
        "recovery": "recovered",
    }
    trial.verifier.assert_called_once_with(pcm, False)


@pytest.mark.parametrize("phrase", ["Athena", "Hey Athena"])
def test_explicit_trial_compares_same_clip_without_changing_live_wake(trial, phrase):
    trial.room.listener.wake_phrase = "Blue Moon"
    trial.base.words.return_value = phrase.replace("Athena", "Asina")
    callback = trial.start(wake=phrase, experimental=True)
    for _ in range(160):
        callback(BLOCK, 320, None, None)
    packets = trial.results()
    pcm = b"\x00\x02" * (3 * calibration.RATE)
    assert packets[0]["seconds"] == packets[1]["seconds"] == 3
    trial.base.words.assert_called_once_with(pcm)
    trial.verifier.assert_called_once_with(pcm, phrase == "Hey Athena")
    assert packets[-2]["wake"] == {
        "model": "Whisper Base",
        "exact": False,
        "recovery": "recovered",
    }
    assert trial.room.listener.wake_phrase == "Blue Moon"
    assert trial.room.voice_events.empty() and trial.room.messages.empty()
    trial.room.listener.start.assert_not_called()
    trial.chat.stream.assert_not_called()


@pytest.mark.parametrize("enabled", [None, False])
def test_no_experiment_without_explicit_opt_in(trial, enabled):
    trial.base.words.return_value = "Asina"
    callback = trial.start(**({} if enabled is None else {"experimental": enabled}))
    for _ in range(150):
        callback(BLOCK, 320, None, None)
    assert trial.results()[-2]["wake"] == {"model": "Whisper Base", "exact": False}
    athena_wake.load.assert_not_called()


@pytest.mark.parametrize(
    ("phrase", "words", "exact"),
    [
        ("Athena", "HEY, Athena!", True),
        ("Hey Athena", "Hey, Athena.", True),
        ("Hey Athena", "Athena", False),
        ("Hey Athena", "Asina", False),
        ("Athena", "Athena yes", False),
        ("Athena", "", False),
    ],
)
def test_exact_or_veto_never_claims_acoustic_recovery(trial, phrase, words, exact):
    rows = {calibration.BASE: words}
    result = calibration._wake(
        rows, BLOCK * 10, "Automatic", None, phrase, True, lambda: True
    )
    assert result == {
        "model": calibration.BASE,
        "exact": exact,
        **({} if exact else {"recovery": "skipped"}),
    }
    if exact:
        athena_wake.load.assert_not_called()
    trial.verifier.assert_not_called()


@pytest.mark.parametrize("failure", ["missing", "load", "inference", "negative"])
def test_unavailable_experiment_is_distinct_from_a_negative_check(trial, failure):
    if failure == "missing":
        athena_wake.load.return_value = None
    elif failure == "load":
        athena_wake.load.side_effect = RuntimeError("private path")
    elif failure == "inference":
        trial.verifier.side_effect = RuntimeError("private audio")
    else:
        trial.verifier.return_value = False
    rows = {calibration.TURBO: "Hey Asina", calibration.BASE: "Athena"}
    assert calibration._wake(
        rows, BLOCK * 10, calibration.TURBO, "Europa", "Hey Athena", True, lambda: True
    ) == {
        "model": calibration.TURBO,
        "exact": False,
        "recovery": "miss" if failure == "negative" else "unavailable",
    }


@pytest.mark.parametrize("disconnect", [False, True])
@pytest.mark.parametrize("stage", ["parakeet", "base", "turbo", "verifier"])
def test_revocation_during_load_keeps_clip_out_of_model(
    trial, monkeypatch, stage, disconnect
):
    loader, name, model, infer = {
        "parakeet": (
            speech_models,
            "load_parakeet",
            trial.parakeet,
            trial.parakeet.recognize,
        ),
        "base": (course_audio, "Transcriber", trial.base, trial.base.words),
        "turbo": (speech_models, "load_turbo", trial.turbo, trial.turbo.words),
        "verifier": (athena_wake, "load", trial.verifier, trial.verifier),
    }[stage]
    available = Event()
    available.set()

    def load(*args, **kwargs):
        if disconnect:
            available.clear()  # No watchdog tick before the loader returns.
        else:
            trial.room.calibration.current.cancel()
        return model

    monkeypatch.setattr(loader, name, load)
    trial.base.words.return_value = "Asina"
    trial.room.calibration.dispatch(
        trial.room, START | {"experimental": True}, output_available=available.is_set
    )
    assert trial.opened.wait(2)
    callback = trial.sd.RawInputStream.call_args.kwargs["callback"]
    for _ in range(150):
        callback(BLOCK, 320, None, None)
    assert trial.results()[-1]["stage"] == "cancelled"
    infer.assert_not_called()
    if stage == "turbo":
        trial.turbo.close.assert_called_once()


@pytest.mark.parametrize("outcome", ["cancel", "disconnect", "normal"])
def test_base_checks_permission_after_lazy_whisper_load(
    trial, monkeypatch, tmp_path, outcome
):
    # Keep the actual wrapper. It loads Whisper inside words(), after the
    # comparison has handed it the clip and checked the connection.
    monkeypatch.setattr(course_audio, "Transcriber", Transcriber)
    monkeypatch.setattr(course_audio, "WEIGHTS", tmp_path)
    for filename in course_audio.FILES:
        (tmp_path / filename).touch()
    available = Event()
    available.set()
    model = Mock()
    model.transcribe.return_value = (
        [SimpleNamespace(text="hello", no_speech_prob=0)],
        None,
    )

    def load(*args, **kwargs):
        if outcome == "cancel":
            trial.room.calibration.current.cancel()
        elif outcome == "disconnect":
            available.clear()
        return model

    factory = Mock(side_effect=load)
    monkeypatch.setitem(
        sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=factory)
    )
    trial.room.calibration.dispatch(
        trial.room, START | {"wake": None}, output_available=available.is_set
    )
    assert trial.opened.wait(2)
    callback = trial.sd.RawInputStream.call_args.kwargs["callback"]
    for _ in range(15):
        callback(BLOCK, 320, None, None)
    trial.room.dispatch("calibrate", {"op": "stop", "request": 1})
    packets = trial.results()
    factory.assert_called_once()
    if outcome == "normal":
        model.transcribe.assert_called_once()
        assert len(model.transcribe.call_args.args[0]) == 4800
        assert packets[3]["row"]["text"] == "hello"
        assert packets[-1]["stage"] == "done"
    else:
        model.transcribe.assert_not_called()
        trial.turbo.words.assert_not_called()
        assert packets[-1]["stage"] == "cancelled"


def test_blur_during_recovery_suppresses_result(trial):
    entered, finish = Event(), Event()

    def verify(*_):
        entered.set()
        return finish.wait(2)

    trial.verifier.side_effect = verify
    trial.base.words.return_value = "Asina"
    callback = trial.start(experimental=True)
    for _ in range(150):
        callback(BLOCK, 320, None, None)
    assert entered.wait(1)
    assert trial.closed.is_set()
    trial.room.dispatch("toolsBlur", {})
    finish.set()
    packets = trial.results()
    assert packets[-1]["stage"] == "cancelled"
    assert all("wake" not in p for p in packets)


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"wake": "Blue Moon"},
        {"wake": True},
        {"wake": ["Hey Athena"]},
        {"wake": None, "experimental": True},
        {"wake": "Athena", "experimental": 1},
        {"wake": "Athena", "experimental": "true"},
    ],
)
def test_invalid_wake_test_refused_before_capture(trial, fields):
    start = START.copy()
    del start["wake"]
    trial.room.dispatch("calibrate", start | fields)
    assert trial.results()[0]["error"]
    trial.sd.RawInputStream.assert_not_called()


@pytest.mark.parametrize("phrase", ["Athena", "Hey Athena"])
def test_displayed_wake_limits_capture_after_shared_preference_change(trial, phrase):
    assert trial.room.listener.wake_phrase == "Hey Jarvis"
    trial.prefs["wake"] = phrase
    callback = trial.start(wake=phrase)
    for _ in range(401):
        callback(BLOCK, 320, None, None)
    packets = trial.results()
    assert packets[0]["seconds"] == packets[1]["seconds"] == 3
    trial.base.words.assert_called_once_with(b"\x00\x02" * (3 * calibration.RATE))
    assert trial.room.listener.wake_phrase == "Hey Jarvis"
