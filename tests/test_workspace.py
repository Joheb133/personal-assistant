"""Study room lifecycle, with a disposable vault and no real devices or provider."""

import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from queue import Queue
from threading import Event, Thread
from unittest.mock import Mock

import pytest

from brain import voice, workspace
from brain.live import _SpeechOrigin
from brain.live_session import LocalChat
from brain.memory import MemoryService
from brain.provider_budget import ProviderBudget
from brain.spoken_draft import QUESTION_CHARS
from brain.usage import Usage


@pytest.fixture
def room(tmp_path, monkeypatch, request):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.setenv("AI_TEACHER_PRACTICE", "1")
    monkeypatch.setattr(voice, "ROOT", tmp_path)
    if phrase := getattr(request, "param", None):
        voice.save_wake(phrase)
        monkeypatch.setenv("AI_TEACHER_PRACTICE", "0")
    monkeypatch.setattr(workspace.Workspace, "connect", lambda _: None)
    events = []
    monkeypatch.setattr(
        workspace, "publish", lambda event, **data: events.append((event, data))
    )
    service = MemoryService(tmp_path / "vault", tmp_path / "index.db", {})
    chat = LocalChat("fake")
    monkeypatch.setattr(chat, "_stream", Mock(return_value=iter(["An eclipse."])))
    client = workspace.Workspace(service, chat, [])
    client.preload.set(False)
    monkeypatch.setattr(client.speaker, "output", Mock())
    monkeypatch.setattr(client.warmup, "start", Mock())
    monkeypatch.setattr(client.listener, "start", Mock())
    try:
        yield client, events
    finally:
        client.close()
        service.close()


@pytest.mark.parametrize(
    "invalid",
    [
        b"not JSON\n",
        b"[]\n",
        b'{"action":"pause"}\n',
        b'{"data":[]}\n',
        b'{"action":[], "data":{}}\n',
        b'{"action":"pause","data":{}}',
        b"x" * 400001 + b"\n",
    ],
)
def test_bad_command_closes_the_channel(invalid):
    inbox = Queue()
    line = b'{"action":"review","data":{"on":true}}\n'
    workspace.read_commands(io.BytesIO(line + invalid + line), inbox)
    assert inbox.get_nowait() == ("review", {"on": True})
    assert inbox.get_nowait() is None
    assert inbox.empty()


@pytest.mark.parametrize("room", ["Blue Moon", "Luna"], indirect=True)
def test_room_opens_with_saved_phrase_and_persists_edits(room):
    client, events = room
    assert client.previous_state["wakePhrase"] == voice.configured_wake()
    assert client.mode.current() == 0
    client.dispatch("wakePhrase", {"phrase": "Athena"})
    client.push_state()
    assert voice.configured_wake() == client.listener.wake_phrase == "Athena"
    assert events[-1][1]["wakePhrase"] == "Athena" and client.mode.current() == 0


def test_room_wake_setting_is_shared_only_outside_practice(room):
    client, events = room
    client.dispatch("wakePhrase", {"phrase": "Athena"})
    assert client.listener.wake_phrase == "Athena"
    assert voice.configured_wake() == "Hey Jarvis"
    client.practice = False
    client.mode.current(3)
    client.mic_mode = "conversation"
    with pytest.raises(ValueError):
        client.dispatch("wakePhrase", {"phrase": "!"})
    assert client.mic_mode == "conversation"
    client.dispatch("wakePhrase", {"phrase": "Blue Moon"})
    client.listener.start.assert_called_once_with("off")
    client.push_state()
    assert events[-1][1]["wakePhrase"] == "Blue Moon"
    assert events[-1][1]["mode"] == "off"
    assert voice.configured_wake() == "Blue Moon"


def test_room_rejects_bad_commands_and_never_opens_the_microphone_on_load(room):
    client, events = room
    assert events[0][1]["practice"] and client.previous_state["mode"] == "off"
    client.listener.start.assert_not_called()
    for action, data in [
        ("microphone", {"mode": "always"}),
        ("review", {"on": "yes"}),
        ("send", {"mode": "Save", "text": "moon", "kind": "other"}),
        ("send", {"mode": "Discuss", "text": "x" * (QUESTION_CHARS + 1)}),
        ("send", {"mode": "Discuss", "text": "hello\0there"}),
    ]:
        with pytest.raises(ValueError):
            client.dispatch(action, data)
    client.dispatch("microphone", {"mode": "chat"})
    client.listener.start.assert_called_once_with("chat")
    client.dispatch("pause", {})
    client.push_state()
    assert events[-1][1]["mode"] == "off"
    assert [event for event, _ in events[-3:]] == ["reset", "tools", "state"]
    client.chat._stream.assert_not_called()


def test_active_device_is_local_to_the_current_listen(room):
    client, events = room

    def restart(mode):
        client.listener.cancel()
        if mode != "off":
            client.listener.stop = Event()

    client.listener.start.side_effect = restart
    assert not client.previous_state["micName"]
    client.dispatch("microphone", {"mode": "chat"})
    first = client.listener.stop
    client.listener.emit(first, "device", "Studio <mock>")
    client.listener.emit(first, "ready", "chat")
    client.tick()
    client.push_state()
    assert client.previous_state["micName"] == "Studio <mock>"
    assert client.previous_state["mic"] == "Mic on"
    client.dispatch("microphone", {"mode": "chat"})
    client.listener.emit(first, "device", "Late device")
    client.tick()
    client.push_state()
    assert not client.previous_state["micName"]
    client.listener.emit(client.listener.stop, "device", "Second input")
    client.tick()
    client.push_state()
    assert client.previous_state["micName"] == "Second input"
    client.dispatch("microphone", {"mode": "off"})
    client.push_state()
    assert not client.previous_state["micName"]
    client.dispatch("dictate", {"text": ""})
    once = client.listener.stop
    client.listener.emit(once, "device", "Dictation input")
    client.listener.emit(once, "onset", "")
    client.tick()
    client.push_state()
    assert client.previous_state["micName"] == "Dictation input"
    client.listener.emit(once, "decoding", "")
    client.tick()
    client.push_state()
    assert not client.previous_state["micName"]
    assert all(kind == "state" for kind, data in events if "Studio" in str(data))
    client.chat._stream.assert_not_called()


def test_lesson_is_local_until_explicit_one_use_choice(room, monkeypatch):
    client, events = room
    client.service.capture_memory("Learn about solar eclipses", kind="task")
    client.library({"query": "solar", "kind": "task", "request": 3})
    item = events[-1][1]["items"][0]
    assert set(item) == {"id", "title", "date"}
    with pytest.raises(ValueError):
        client.select_subject({"id": "personal:guess"})
    client.dispatch("preview", {**item, "request": 4})
    preview = events[-1][1]
    assert preview["view"] == "preview" and preview["request"] == 4
    key = preview["id"]
    assert client.lesson_panel.token == key
    opening = Mock()
    monkeypatch.setattr(client, "start_lesson", opening)
    data = {"id": key, "questions": True, "share": False}
    with pytest.raises(ValueError):
        client.begin({**data, "share": "false"})
    opening.assert_not_called()
    client.begin(data)
    assert opening.call_args.args[1:] == (False, True)
    assert client.lesson_panel is None and not client.subjects
    assert events[-1] == ("lessonClosed", {"request": 4})
    with pytest.raises(ValueError):
        client.begin(data)
    opening.assert_called_once()
    client.chat._stream.assert_not_called()


def test_evidence_errors_and_closed_panels_are_bound_to_the_review(room):
    client, events = room
    client.dispatch("preview", {"options": True, "request": 11})
    options = events[-1][1]
    assert options["view"] == "options" and not options["reminder"]
    client.dispatch(
        "evidence", {"id": options["id"], "action": "mode", "mode": "pilot"}
    )
    changed = events[-1][1]
    assert changed["previous"] == options["id"] and changed["id"] != options["id"]
    client.dispatch("evidence", {"id": options["id"], "action": "close"})
    assert events[-1][0] == "lessonError" and events[-1][1]["id"] == options["id"]
    assert client.lesson_panel.token == changed["id"]
    client.push_state()
    assert (
        events[-1][1]["lessonMode"] == "pilot" and not events[-1][1]["lessonReminder"]
    )
    client.dispatch("forgetPreview", {})
    assert events[-1] == ("lessonClosed", {"request": 11})
    assert client.lesson_panel is None
    client.chat._stream.assert_not_called()


def test_model_results_are_delivered_even_if_room_state_is_unchanged(room):
    client, events = room
    client.practice = False
    client.model_settings = Mock()
    client.model_settings.poll.side_effect = [None, {"message": "Updated"}]
    client.dispatch("models", {"command": "refresh"})
    client.model_settings.start.assert_called_once_with({"command": "refresh"})
    client.push_state()
    client.push_state()
    assert events[-1] == ("models", {"message": "Updated"})


def test_session_spellings_apply_atomically_and_clear_on_pause(room):
    client, events = room
    data = {"request": 1, "terms": " Io , Europa ", "cue": "Tone", "preload": True}
    client.dispatch("voiceSession", data)
    assert events[-1][0] == "audio" and events[-1][1]["request"] == 1
    assert client.terms.get() == client.listener.engine.hotwords == "Io, Europa"
    client.dispatch("voiceSession", {**data, "terms": "Bad\0term", "cue": "Off"})
    assert "error" in events[-1][1] and client.waiting_cue.get() == "Tone"
    assert client.terms.get() == client.listener.engine.hotwords == "Io, Europa"
    client.pause()
    assert not client.terms.get() and client.listener.engine.hotwords is None
    client.listener.start.assert_called_once_with("off")
    client.warmup.start.assert_not_called()


def test_pause_revokes_previews_and_clears_drafts(room):
    client, events = room
    client.service.capture_memory("Why is the sky blue?", kind="interest")
    client.library({"query": "", "kind": "interest"})
    item = events[-1][1]["items"][0]
    client.select_subject(item)
    key = events[-1][1]["id"]
    origin = _SpeechOrigin(time.monotonic(), client.speech_source(), True)
    client.review_voice("How does this work?", origin, None, "Check it")
    client.push_state()
    draft_id = events[-1][1]["draftId"]
    assert events[-1][1]["draft"]
    with pytest.raises(ValueError):
        client.handle_draft({"choice": "send", "id": draft_id + 1, "text": "edited"})
    with pytest.raises(ValueError):
        client.send_text({"mode": "Discuss", "text": "ignore draft"})
    client.pause()
    client.push_state()
    assert not events[-1][1]["draft"]
    with pytest.raises(ValueError):
        client.begin({"id": key, "questions": True, "share": True})
    with pytest.raises(ValueError):
        client.select_subject(item)
    with pytest.raises(ValueError):
        client.handle_draft({"choice": "send", "id": draft_id, "text": "edited"})
    client.chat._stream.assert_not_called()


def test_only_the_current_rendered_prompt_can_enable_a_spoken_answer(room, monkeypatch):
    client, _ = room
    current = Mock(return_value=object())
    monkeypatch.setattr(client, "current_review", current)
    client.display_review()
    first = client.pending_display
    assert first and client.displayed_review[2] is None
    current.return_value = object()
    client.acknowledge(first)
    assert client.displayed_review[2] is None
    client.display_review()
    for stale in (first, True, None, "2"):
        client.acknowledge(stale)
        assert client.displayed_review[2] is None
    client.acknowledge(client.pending_display)
    assert client.displayed_review[2] and not client.pending_display
    current.return_value = None
    client.display_review()
    assert client.displayed_review == (None, None, 0)


@pytest.mark.parametrize("unavailable", [False, True])
def test_audio_options_preserve_a_review_before_worker_delivery(
    room, monkeypatch, unavailable
):
    client, events = room
    devices = Mock()
    devices.query_devices.return_value = []
    if unavailable:
        devices.query_devices.side_effect = OSError
    monkeypatch.setitem(sys.modules, "sounddevice", devices)
    client.send(spoken="Speak slower and speak normally.")
    assert client.running_turn and client.current_review() is None
    client.dispatch("audioOptions", {"request": 1})
    assert ("error" in events[-1][1]) == unavailable
    deadline = time.monotonic() + 3
    while client.running_turn:
        assert time.monotonic() < deadline
        client.tick()
        time.sleep(0.005)
    assert "0.9" in client.reply and client.actions.pending
    assert client.speaker.speed == 1 and not client.acknowledged_version()
    client.dispatch("calibrate", {"op": "start", "request": 2, "wake": None})
    assert "review" in events[-1][1]["error"]
    devices.RawInputStream.assert_not_called()
    assert client.current_review() is client.actions.pending
    client.dispatch(
        "voiceSession", {"request": 3, "cue": "Off", "preload": False, "terms": ""}
    )
    assert not client.current_review() and client.speaker.speed == 1
    client.chat._stream.assert_not_called()


@pytest.fixture
def worker_pipe(room):
    client, _ = room
    reader, writer = os.pipe()
    launcher = os.dup(writer)
    try:
        with os.fdopen(writer, "wb", closefd=False) as output:
            client.output_pipe = output
            yield output
    finally:
        os.close(writer)
        os.close(launcher)
        os.close(reader)


def test_closed_output_refuses_queued_start(room, worker_pipe, monkeypatch):
    client, _ = room
    dispatch = Mock()
    monkeypatch.setattr(client.calibration, "dispatch", dispatch)
    worker_pipe.close()
    client.dispatch("calibrate", {"op": "start", "request": 1, "wake": None})
    dispatch.assert_not_called()
    assert client.closed


@pytest.mark.parametrize("op", ["stop", "cancel", "disconnect", "redirect"])
def test_calibration_reader_ends_capture_while_controller_stalled(
    room, monkeypatch, worker_pipe, op
):
    from brain import room_calibration

    client, events = room
    opened, closed = Event(), Event()
    devices = Mock()
    stream = devices.RawInputStream.return_value
    stream.start.side_effect = opened.set
    stream.close.side_effect = closed.set
    monkeypatch.setitem(sys.modules, "sounddevice", devices)
    monkeypatch.setattr(voice, "preferences", lambda: {"input": {}, "channel": "1"})
    monkeypatch.setattr(voice, "resolve", lambda *_: (0, 1, "Fixture"))
    words = Mock(return_value="local")
    monkeypatch.setattr(room_calibration, "_words", words)
    lines = Queue()
    source = Mock()
    checked = Event()

    def read(_):
        line = lines.get()
        if line is None:
            checked.set()
            return lines.get()
        return line

    source.readline.side_effect = read

    def send(op, request, **fields):
        data = {"op": op, "request": request, **fields}
        lines.put(json.dumps({"action": "calibrate", "data": data}).encode() + b"\n")

    reader = Thread(target=workspace.read_commands, args=(source, client.inbox))
    reader.start()
    try:
        send("start", 1, input="Fixture", channel="1", wake=None)
        client.receive(timeout=1, limit=1)
        assert opened.wait(1)
        trial = client.calibration.current
        for stale in (2, True, 1.0, "1"):
            send("stop" if op == "stop" else "cancel", stale)
        lines.put(None)
        assert checked.wait(1) and not trial.stop.is_set()
        callback = devices.RawInputStream.call_args.kwargs["callback"]
        block = b"\x00\x01" * 320
        for _ in range(15):
            callback(block, 320, None, None)
        lost = op in ("disconnect", "redirect")
        if lost:
            # The launcher still has a writer and the input reader stays live.
            assert not closed.wait(0.25)
            if op == "disconnect":
                worker_pipe.close()
            else:
                with open(os.devnull, "wb") as target:
                    os.dup2(target.fileno(), worker_pipe.fileno())
        else:
            send(op, 1)
        # No controller tick, dispatch or further audio callback is needed.
        assert closed.wait(1)
        callback(block, 320, None, None)
        assert trial.cancelled.is_set() == (op != "stop")
        if lost:
            assert reader.is_alive()
            client.receive(timeout=1)
            assert client.closed
            words.assert_not_called()
            return
        deadline = time.monotonic() + 2
        while client.calibration.current:
            assert time.monotonic() < deadline
            client.calibration.poll(client)
            time.sleep(0.005)
        if op == "stop":
            assert words.call_count == 3
            assert all(call.args[1] == block * 15 for call in words.call_args_list)
            assert events[-1][1]["stage"] == "done"
        else:
            words.assert_not_called()
            assert events[-1][1]["stage"] == "cancelled"
    finally:
        lines.put(b"")
        reader.join(2)
        assert not reader.is_alive()


def _comparison_worker(root, mode):
    """Run inside the installed launcher with real IPC and fake audio only."""
    from brain import room_calibration

    root = Path(root)
    voice.ROOT = root
    voice.preferences = lambda: {"input": {}, "channel": "1"}
    voice.resolve = lambda *_: (0, 1, "Fixture")
    devices = sys.modules["sounddevice"] = Mock()
    opened, entered, release, finished = Event(), Event(), Event(), Event()
    devices.RawInputStream.return_value.start.side_effect = opened.set
    calls = []

    def recognize(name, *_):
        calls.append(name)
        entered.set()
        assert release.wait(4)
        return "synthetic-private-" + name

    room_calibration._words = recognize
    service = MemoryService(root / "vault", root / "index.db", {})
    client = workspace.Workspace(service, None, [])
    trial = workspace.Trial(1)
    run = trial.run

    def compare(*args):
        try:
            run(*args)
        finally:
            finished.set()

    trial.run = compare
    immediate = mode in ("close_fast", "redirect_fast")
    if immediate or mode in ("queued", "race", "other_pipe"):
        # Exercise the worker and delivery checks before the watchdog runs.
        client._watch_output = lambda _: None

    def redirect():
        with (root / "redirect").open("wb") as target:
            os.dup2(target.fileno(), sys.stdout.fileno())

    try:
        client.dispatch(
            "calibrate",
            {
                "op": "start",
                "request": 1,
                "wake": None,
                "_trial": trial,
                "input": "Fixture",
                "channel": "1",
            },
        )
        assert opened.wait(2)
        callback = devices.RawInputStream.call_args.kwargs["callback"]
        for _ in range(15):
            callback(b"\x00\x01" * 320, 320, None, None)
        client.dispatch("calibrate", {"op": "stop", "request": 1})
        assert entered.wait(2)
        client.push_state()
        devices.RawInputStream.return_value.close.assert_called_once()
        if immediate or mode in ("close", "redirect"):
            if mode in ("close", "close_fast"):
                os.close(sys.stdout.fileno())
            else:
                redirect()
            if not immediate:
                # Controller and first recognizer both stalled, stdin still open.
                assert trial.cancelled.wait(1)
        release.set()
        assert finished.wait(2)
        if immediate:
            assert trial.cancelled.is_set() and trial.events.qsize() == 1
        if mode == "backlog":
            redirect()
            assert client.inbox.get(timeout=1) is None
            assert trial.cancelled.is_set()
            # Only the completion signal survives while the controller stalls.
            assert trial.events.qsize() == 1
        elif mode == "queued":
            redirect()
        elif mode == "other_pipe":
            reader, writer = os.pipe()
            try:
                os.dup2(writer, sys.stdout.fileno())
                assert not client._output_available()
            finally:
                os.close(writer)
                os.close(reader)
        elif mode == "race":
            available = client._output_available

            def redirect_after_check():
                ok = available()
                client._output_available = available
                redirect()
                return ok

            client._output_available = redirect_after_check
        client.push_state()
        client.receive()
        if immediate or mode in ("close", "redirect"):
            assert len(calls) == 1
        else:
            assert len(calls) == 3
        if mode == "normal":
            assert not client.closed and client.calibration.current is None
        else:
            assert client.closed and trial.cancelled.is_set()
            assert client._private_output.closed
    finally:
        release.set()
        client.close()
        service.close()


@pytest.mark.parametrize(
    "mode",
    [
        "normal",
        "close",
        "redirect",
        "close_fast",
        "redirect_fast",
        "backlog",
        "queued",
        "other_pipe",
        "race",
    ],
)
def test_comparison_only_reaches_original_pipe(tmp_path, mode):
    code = (
        "import runpy, sys; "
        "runpy.run_path(sys.argv[1])['_comparison_worker'](*sys.argv[2:])"
    )
    # Keep stdin open, as with the Windows launcher, while draining both outputs.
    reader, writer = os.pipe()
    try:
        worker = subprocess.run(
            [sys.executable, "-c", code, __file__, str(tmp_path), mode],
            stdin=reader,
            capture_output=True,
            timeout=12,
            check=False,
            env=dict(os.environ, AI_TEACHER_PRACTICE="1", AI_TEACHER_EMBEDDINGS="off"),
        )
    finally:
        os.close(reader)
        os.close(writer)
    output, errors = worker.stdout, worker.stderr
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert b"synthetic-private-" not in path.read_bytes()
    if mode in ("redirect", "redirect_fast", "backlog", "queued", "race"):
        assert not (tmp_path / "redirect").read_bytes()
    assert worker.returncode == 0 and not errors, errors
    packets = [json.loads(line) for line in output.splitlines()]
    stages = [p["stage"] for p in packets if p["event"] == "calibration"]
    expected = ["recording", "comparing"]
    if mode == "normal":
        expected += ["result"] * 3 + ["done"]
        assert output.count(b"synthetic-private-") == 3
    elif mode == "race":
        # The in-flight write may finish only on the original pipe.
        assert stages in (expected, expected + ["result"])
        return
    assert stages == expected


def test_render_launch_failure_keeps_room_responsive_and_allows_retry(
    room, monkeypatch
):
    client, _ = room
    speaker = client.speaker
    model = Mock()
    model.create.side_effect = lambda text, *a, **kw: (text, 24000)
    speaker.factory = Mock(return_value=model)
    failed = speaker.stop
    with monkeypatch.context() as patch:
        thread = Mock()
        thread.return_value.start.side_effect = RuntimeError("private detail")
        patch.setattr(voice, "Thread", thread)
        client.inbox.put(("speak", {"on": True}))
        client.inbox.put(("review", {"on": True}))
        client.receive()
    assert client.review.get() and client.inbox.empty()
    assert client.voice_events.get_nowait() == (
        failed,
        "sound_error",
        "Kokoro unavailable. Check local voice setup.",
    )
    assert failed.is_set() and not speaker.started and not speaker.playback_pending()
    speaker.factory.assert_not_called()
    client.inbox.put(("speak", {"on": True}))
    client.receive()
    speaker.feed("Fresh reply.", True)
    for stage in (speaker.text, speaker.audio):
        with stage.all_tasks_done:
            assert stage.all_tasks_done.wait_for(
                lambda q=stage: not q.unfinished_tasks, 2
            )
    assert failed.is_set() and not speaker.stop.is_set()
    speaker.output.assert_called_once_with("Fresh reply.", 24000, speaker.stop)


@pytest.mark.parametrize("gap", ["synthesis", "playback"])
def test_calibration_refuses_in_flight_speech_and_leaves_playback_alone(
    room, monkeypatch, gap
):
    from brain.room_calibration import blocked

    client, events = room
    devices = Mock()
    monkeypatch.setitem(sys.modules, "sounddevice", devices)
    speaker = client.speaker
    entered, release = Event(), Event()
    model = Mock()
    speaker.factory = lambda: model

    def stall(value):
        entered.set()
        assert release.wait(3)
        return value

    if gap == "synthesis":
        model.create.side_effect = lambda *a, **kw: stall(("sample", 24000))
    else:
        model.create.return_value = ("sample", 24000)
        get = speaker.audio.get
        monkeypatch.setattr(speaker.audio, "get", lambda **kw: stall(get(**kw)))
    speaker.feed("A short reply.", True)
    try:
        assert entered.wait(1)
        assert speaker.text.empty() and speaker.audio.empty()
        assert not speaker.speaking.is_set()
        client.dispatch("calibrate", {"op": "start", "request": 1, "wake": None})
        assert "playback" in events[-1][1]["error"]
        devices.RawInputStream.assert_not_called()
    finally:
        release.set()
    deadline = time.monotonic() + 2
    while blocked(client):
        assert time.monotonic() < deadline
        time.sleep(0.005)
    speaker.output.assert_called_once_with("sample", 24000, speaker.stop)


@pytest.mark.parametrize("kind", ["answer", "lookup", "context"])
def test_room_acknowledgement_is_bound_to_surface_and_focus(room, monkeypatch, kind):
    from brain import research, windows
    from brain.live_session import Window

    client, events = room
    if kind == "lookup":
        monkeypatch.setattr(research, "available", lambda: True)
        client.review_lookup("Moon")
    elif kind == "context":
        client.context.enabled = True
        window = Window(7, 42, "fixture.exe", "Private title")
        monkeypatch.setattr(windows, "identify", lambda *_: window)
        client.session.select(window)
        client.session.store_frame(
            client.session.window, client.session.clock(), b"fake"
        )
        client.refresh_frames()
        client.context.snapshot_ready(client.frame_ids[-1], "Which moon?")
    else:
        client.actions.pending = object()
        client.display_review()
    client.push_state()
    version = client.pending_display
    assert version and client.previous_state["displayKind"] == kind
    if kind != "answer":
        packet = next(data for event, data in events if event == "toolReview")
        assert packet["kind"] == kind and packet["id"] == version
    for other in {"lookup", "answer", "context", "native", None} - {kind}:
        client.dispatch("shown", {"id": version, "kind": other})
        assert client.pending_display == version
    client.dispatch("shown", {"id": version, "kind": kind})
    assert client.pending_display is None
    client.mode.current(2)
    tag = client.listener.stop = Event()
    client.listener.emit(tag, "onset", "")
    client.tick()
    client.dispatch("toolsBlur", {})
    client.dispatch("shown", {"id": version, "kind": kind})
    assert client.pending_display > version and client.displayed_review[2] is None
    client.dispatch("shown", {"id": client.pending_display, "kind": kind})
    client.task = Mock()
    client.run = Mock()
    words = {
        "answer": "Yes",
        "lookup": "Approve this search",
        "context": "Use this once",
    }
    client.listener.emit(tag, "voice", words[kind])
    client.tick()
    assert "review changed" in client.status.get() and not client.current_review()
    client.task.assert_not_called()
    client.run.assert_not_called()
    client.chat._stream.assert_not_called()


def test_room_stays_attached_during_capture_and_reviews_then_clears_on_eof(room):
    from brain.live_session import Window

    client, events = room
    client.context.enabled = True
    client.session.select(Window(7, 42, "fixture.exe", "Private title"))
    client.session.store_frame(
        client.session.window, client.session.clock(), b"private"
    )
    client.refresh_frames()
    client.actions.pending = object()
    client.display_review()
    client.shortcuts.set(True)
    client.inbox.put(("review", {"on": True}))
    client.receive()
    client.push_state()
    assert events[-1][1]["review"] and events[-1][1]["displayKind"] == "answer"
    assert client.attached and client.session.window and client.frame_ids
    client.inbox.put(None)
    client.serve()
    assert client.closed and not client.attached
    assert not client.shortcuts.get() and not client.session.window
    assert not client.frame_ids and not client.current_review()
    assert client.capture_stopped.is_set() and client.speaker.closed.is_set()
    client.dispatch("microphone", {"mode": "chat"})
    assert all(call.args == ("off",) for call in client.listener.start.call_args_list)


def test_failed_output_pipe_cancels_pending_work_and_closes(room, monkeypatch):
    client, _ = room
    client.dispatch("preview", {"options": True, "request": 1})
    assert client.lesson_panel is not None
    client.running_turn = turn = client.session.begin()
    monkeypatch.setattr(workspace, "publish", Mock(side_effect=BrokenPipeError))
    client.serve()
    assert turn.stopped.is_set() and client.closed and not client.attached
    assert client.lesson_panel is None
    assert client.speaker.closed.is_set() and client.listener.stop.is_set()
    client.close()


def test_room_usage_link_is_fixed_and_requires_a_plan(room, monkeypatch):
    from brain.plan_auth import USAGE

    client, _ = room
    open_url = Mock(return_value=True)
    monkeypatch.setattr("webbrowser.open", open_url)
    client.dispatch("usage", {})
    open_url.assert_not_called()
    client.plan_usage = Usage(20)
    client.dispatch("usage", {"url": "https://unexpected.invalid"})
    open_url.assert_called_once_with(USAGE)
    open_url.return_value = False
    with pytest.raises(ValueError, match="browser"):
        client.dispatch("usage", {})


def test_usage_publishes_changes_and_is_independent_of_pause(room):
    client, events = room
    meter = client.plan_usage = Usage(20)
    call = meter.start("example")
    client.push_state()
    assert events[-1][0] == "usage" and events[-1][1]["calls"][0]["running"]
    meter.update(
        call,
        running=False,
        input_tokens=17,
        cached_tokens=3,
        output_tokens=2,
        elapsed_ms=55,
    )
    client.push_state()
    client.push_state()
    client.pause()
    client.push_state()
    counts = [data for event, data in events if event == "usage"]
    assert len(counts) == 2 and counts[-1] == meter.snapshot()


@pytest.mark.parametrize(
    "installed,cloud", [(True, True), (True, False), (False, True), (False, False)]
)
def test_launcher_requires_electron_even_without_ollama(
    tmp_path, monkeypatch, installed, cloud
):
    from brain import desktop, plan_chat

    monkeypatch.setattr(desktop, "PORTABLE", tmp_path / "empty")
    monkeypatch.setattr(desktop, "WORKSPACE", tmp_path)
    monkeypatch.setattr(plan_chat, "selected", lambda: cloud)
    monkeypatch.setattr(sys, "argv", ["brain.desktop", "--exclude", "demo.exe"])
    monkeypatch.setenv("ELECTRON_RUN_AS_NODE", "1")
    monkeypatch.setenv("AI_TEACHER_LOCAL_MODEL", "unexpected")
    launch = Mock()
    monkeypatch.setattr(desktop.subprocess, "run", launch)
    shell = tmp_path / "node_modules" / "electron" / "dist" / "electron.exe"
    if installed:
        shell.parent.mkdir(parents=True)
        shell.touch()
    else:
        monkeypatch.setattr(plan_chat, "selected", pytest.fail)
        monkeypatch.setattr(desktop.subprocess, "Popen", pytest.fail)
        with pytest.raises(SystemExit, match="npm ci --prefix desktop"):
            desktop.main()
        launch.assert_not_called()
        return
    desktop.main()
    env = launch.call_args.kwargs["env"]
    command = launch.call_args.args[0]
    assert env["AI_TEACHER_OUTLINES_ONLY"] == "1"
    assert "AI_TEACHER_LOCAL_MODEL" not in env
    assert command == [str(shell), str(tmp_path)]
    assert (
        "ELECTRON_RUN_AS_NODE" not in env
        and env["AI_TEACHER_UI_PYTHON"] == sys.executable
    )
    flags = json.loads(env["AI_TEACHER_UI_ARGS"])
    assert "demo.exe" in flags and "KeePass.exe" in flags and "1Password.exe" in flags
    assert ("--plan" in flags) is cloud
    assert "--model" not in flags


def test_room_guide_reads_current_settings_without_starting_discussion(room):
    client, events = room
    # Leave only one call for the subsequent subject question.
    client.chat.budget = ProviderBudget(plan=False, max_requests=1)

    def ask(question):
        events.clear()
        client.dispatch("send", {"id": 42, "text": question, "mode": "Discuss"})
        deadline = time.monotonic() + 4
        while client.running_turn:
            client.tick()
            time.sleep(0.01)
            assert time.monotonic() < deadline, client.status.get()
        return "".join(item["text"] for kind, item in events if kind == "answer")

    assert "local guide" in ask("How do you work?")
    assert "My lessons" in ask("How do I start a lesson?")
    assert "fake" in ask("Which model are you using?")
    assert "don't automatically" in ask("How do you decide what to remember?")
    assert "Review speech is off" in ask("What are your settings?")
    client.dispatch("review", {"on": True})
    client.dispatch("notes", {"on": True})
    text = ask("What are your settings?")
    assert "Review speech is on" in text and "related notes is on" in text
    assert "can't verify" in ask("Search your docs for teleportation")
    assert not client.session.history
    client.chat._stream.assert_not_called()
    assert ask("How does human memory work?") == "An eclipse."
    client.chat._stream.assert_called_once()


def test_spoken_question_uses_model_selected_evidence_and_no_lesson_material(room):
    client, events = room
    client.session.history.append({"role": "user", "content": "private prior turn"})
    client.dispatch("notes", {"on": True})
    client.chat._stream.side_effect = [
        iter(['["stream', 'ing","latency"]']),
        iter(["I queue each sentence ", "while the model is still writing."]),
    ]
    question = (
        "Do you stream um your TTS as soon as I guess the chats, the L L M, Luna's "
        "output comes through or do you wait for the whole output to finish?"
    )
    client.send(spoken=question)
    deadline = time.monotonic() + 4
    while client.running_turn:
        client.tick()
        time.sleep(0.01)
        assert time.monotonic() < deadline
    select, answer = client.chat._stream.call_args_list
    assert select.args[0] == question and "170 characters" not in select.args[4]
    for call in (select, answer):
        assert call.args[1:3] == ((), None)
        assert "private prior turn" not in str(call)
    packet = json.loads(answer.args[0])
    assert packet["question"] == question
    assert set(packet["reference"]) == {"streaming", "latency"}
    assert "170 characters" in packet["reference"]["streaming"]
    assert "related notes" not in answer.args[0]
    assert not packet["session"]
    assert len(client.session.history) == 1
    assert not client.actions.pending and not client.lesson_exchange
    reply = "".join(item["text"] for kind, item in events if kind == "answer")
    assert reply == "I queue each sentence while the model is still writing."


def test_discussion_stream_uses_the_existing_session_and_can_be_cleared(room):
    client, events = room
    client.dispatch(
        "send", {"id": 42, "text": "What causes a lunar eclipse?", "mode": "Discuss"}
    )
    client.push_state()
    assert events[-1][1]["busy"]
    deadline = time.monotonic() + 4
    while client.running_turn:
        client.tick()
        time.sleep(0.01)
        assert time.monotonic() < deadline, client.status.get()
    client.push_state()
    assert not events[-1][1]["busy"]
    assert ("submitted", {"id": 42}) in events
    assert ("question", {"text": "What causes a lunar eclipse?"}) in events
    assert (
        "".join(item["text"] for kind, item in events if kind == "answer")
        == "An eclipse."
    )
    assert len(client.session.history) == 2
    client.pause()
    assert not client.session.history


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop")
def test_host_process_runs_without_gui_and_exits_on_eof(tmp_path):
    env = dict(
        os.environ,
        AI_TEACHER_VAULT_PATH=str(tmp_path / "vault"),
        AI_TEACHER_DB_PATH=str(tmp_path / "test.db"),
        AI_TEACHER_PRACTICE="1",
        AI_TEACHER_LOCAL_ONLY="1",
        AI_TEACHER_EMBEDDINGS="off",
        AI_TEACHER_LEGACY_VAULTS="{}",
    )
    # Block the GUI toolkit even on Python distributions where it is installed.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; sys.modules['tkinter']=None; from brain.live import main; main()",
            "--workspace",
        ],
        input=b'{"action":"pause","data":{}}\n',
        env=env,
        capture_output=True,
        timeout=10,
        check=True,
    )
    packets = [json.loads(line) for line in result.stdout.splitlines()]
    assert packets[0]["event"] == "ready" and packets[0]["practice"]
    assert next(p for p in packets if p["event"] == "state")["mode"] == "off"
    assert any(p["event"] == "reset" for p in packets)
    assert not result.stderr


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop")
def test_startup_error_still_stops_the_worker(tmp_path, monkeypatch):
    from brain import desktop, plan_chat

    monkeypatch.setattr(desktop, "electron_path", lambda: "electron.exe")
    monkeypatch.setattr(desktop, "PORTABLE", tmp_path)
    monkeypatch.setattr(plan_chat, "selected", lambda: None)
    worker = Mock()
    monkeypatch.setattr(desktop.subprocess, "Popen", Mock(return_value=worker))
    monkeypatch.setattr(
        desktop.subprocess, "run", Mock(side_effect=OSError("cannot start"))
    )
    monkeypatch.setattr(sys, "argv", ["brain.desktop", "--worker", "--workspace"])
    with pytest.raises(SystemExit, match="npm ci --prefix desktop"):
        desktop.main()
    worker.stdin.close.assert_called_once()
    worker.wait.assert_called_once_with(timeout=70)


def test_one_shot_dictation_appends_without_submitting_and_pause_cancels(room):
    client, events = room
    client.dispatch("dictate", {"text": "My draft"})
    client.push_state()
    assert events[-1][1]["dictating"]
    client.listener.start.assert_called_with("once")
    with pytest.raises(ValueError):
        client.dispatch("send", {"mode": "Discuss", "text": "Still recording"})
    tag = client.listener.stop = Event()
    client.voice_event(tag, "onset", "")
    client.voice_event(tag, "voice", "with more words.")
    assert events[-1] == ("dictated", {"text": "with more words.", "id": 1})
    assert not client.dictating and client.editor.get() == "My draft with more words."
    assert not client.session.history
    client.dispatch("dictate", {"text": client.editor.get()})
    client.listener.start.side_effect = lambda _: client.listener.cancel()
    client.pause()
    client.voice_event(tag, "voice", "Late transcript")
    assert not client.editor.get() and not client.dictating
    client.chat._stream.assert_not_called()


def test_stream_and_draft_recovery_are_independent_of_other_statuses(room):
    client, events = room
    client.editor.set("A separate draft")
    client.start_message("A question")
    client.write("One ")
    client.write("reply.")
    assert events[-3:] == [
        ("question", {"text": "A question"}),
        ("answer", {"text": "One ", "clear": False}),
        ("answer", {"text": "reply.", "clear": False}),
    ]
    client.start_message("Another question")
    client.write("A long answer. " * 150)
    client.cancel_request()
    assert client.status.get() == "Interrupted"
    origin = _SpeechOrigin(time.monotonic(), client.speech_source(), True)
    client.review_voice("Review me", origin, None, "Check it")
    client.messages.put((client.session.turn, "Discuss", ValueError("Offline")))
    client.tick()
    client.push_state()
    assert (
        events[-1][1]["status"] == "Offline" and events[-1][1]["draft"] == "Review me"
    )
    client.discard_review()
    client.context.pending = object()
    client.send(spoken="cancel")
    assert client.context.pending is None
    assert client.status.get() == "Review cancelled."
    assert client.editor.get() == "A separate draft"
    client.mic_label.set("Mic on · follow-ups (30s)")
    client.playback_status.set("Replay paused · say go on to continue")
    client.work_status.set("Background task in progress")
    client.task("side", "Can you hear me?")
    client.push_state()
    state = events[-1][1]
    assert "Yes, I'm here." in state["side"]
    assert "follow-ups" in state["mic"]
    assert "Replay paused" in state["speech"] and "Background task" in state["work"]
    client.pause()
    assert events[-1][0] == "reset" and not client.editor.get()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop")
def test_live_cli_opens_electron_instead_of_starting_a_hidden_session(monkeypatch):
    from brain import desktop, live

    launch = Mock()
    monkeypatch.setattr(desktop, "launch_room", launch)
    flags = ["--model", "example", "--exclude", "demo.exe"]
    monkeypatch.setattr(sys, "argv", ["brain.live", *flags])
    live.main()
    assert launch.call_args.args[0] == flags


def test_model_check_remains_available_without_electron(tmp_path, monkeypatch, capsys):
    from contextlib import nullcontext

    from brain import desktop

    monkeypatch.setattr(desktop, "WORKSPACE", tmp_path)
    monkeypatch.setattr(
        desktop, "local_runtime", lambda: nullcontext((1234, ["example"]))
    )
    monkeypatch.setattr(sys, "argv", ["brain.desktop", "--check"])
    desktop.main()
    assert json.loads(capsys.readouterr().out) == ["example"]


def test_manual_save_kind_does_not_expand_lesson_subjects(room):
    client, _ = room
    client.dispatch(
        "send", {"mode": "Save", "text": "A small puzzle", "kind": "project"}
    )
    deadline = time.monotonic() + 4
    while client.running_turn:
        client.tick()
        assert time.monotonic() < deadline
        time.sleep(0.005)
    item = client.service.read_memory(client.reply.removeprefix("Saved "))
    assert item["kind"] == "project"
    with pytest.raises(ValueError):
        client.dispatch("library", {"kind": "project", "query": ""})
    client.chat._stream.assert_not_called()
