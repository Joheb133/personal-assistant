"""Cross the listener, UI and real question paths with invented inputs only."""

import json
import time
from threading import Event
from unittest.mock import Mock, patch

import pytest

from brain import voice
from brain.course_host import Host
from brain.live import Client
from brain.live_session import LocalChat, Window
from brain.memory import MemoryService
from brain.provider_budget import BudgetError
from brain.spoken_draft import HOLD_SECONDS, QUESTION_CHARS

OPENING = "The same press uses different ink for the type. " * 43 + "What if the"
ENDING = "the ink changes? Save a note: Compare the two hand presses."
QUESTION = OPENING + ENDING[3:]


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.setattr(voice, "ROOT", tmp_path)
    monkeypatch.setattr("webrtcvad.Vad.is_speech", lambda _, b, rate: bool(b[0]))
    monkeypatch.setattr(voice, "likely_speech", lambda _: True)
    service = MemoryService(tmp_path / "vault", tmp_path / "index.db", {})
    try:
        yield service
    finally:
        service.close()


@pytest.fixture
def ui(library, desktop, monkeypatch):
    import tkinter as tk

    window = tk.Toplevel(desktop)
    window.withdraw()
    chat = LocalChat("fake")
    monkeypatch.setattr(
        chat, "_stream", Mock(return_value=iter(["The image changes."]))
    )
    client = Client(window, library, chat, [])
    client.preload.set(False)
    monkeypatch.setattr(client.speaker, "output", Mock())
    monkeypatch.setattr(client.speaker, "aside", Mock())
    monkeypatch.setattr(client.warmup, "start", Mock())
    client.mode.current(2)
    try:
        yield client
    finally:
        client.close()


@pytest.fixture
def study(library, monkeypatch):
    sent = []
    host = Host(library, sent.append)
    host.dispatch(
        {
            "op": "open",
            "source": {
                "kind": "video",
                "url": "https://study.invalid/press",
                "title": "Bespoke press",
            },
        }
    )

    def send(op, **kwargs):
        host.dispatch({"op": op, "session": host.activity.session, **kwargs})

    send(
        "sample", epoch=0, seq=1, at=27, rate=1.5, playing=True, caption="Original ink"
    )
    host.preload = False
    host.mic_mode = "chat"
    monkeypatch.setattr(host.speaker, "aside", Mock())
    monkeypatch.setattr(host.speaker, "output", Mock())
    monkeypatch.setattr(host.warmup, "start", Mock())
    monkeypatch.setattr(host, "generate", Mock())
    try:
        yield host, send, sent
    finally:
        host.listener.cancel()
        host.speaker.close()
        host.activity.stop()


def wait(ui, check):
    deadline = time.monotonic() + 4
    while not check():
        assert time.monotonic() < deadline, ui.status.get()
        ui.root.update()
        time.sleep(0.005)


def capture(client, segments, *, once=False, on_event=None):
    listener = client.listener
    tag = listener.stop = Event()
    listener.engine.words = Mock(side_effect=[text for text, _, _ in segments])
    started = time.monotonic()
    keys = []

    def send(key, text=""):
        listener.emit(tag, key, text)
        if isinstance(client, Host):
            while not client.queue.empty():
                client.dispatch(client.queue.get_nowait())
        else:
            client.tick()
        keys.append(key)
        if on_event:
            on_event(key)

    def stream():
        for text, count, quiet in segments:
            yield from [voice._CapturedBlock(b"A" * 640, started)] * count
            yield from [bytes(640)] * quiet

    listener.consume("once" if once else "chat", stream(), send, None, tag)
    return started, keys


@pytest.mark.parametrize("route", ["direct", "review", "dictate"])
def test_desktop_long_speech_reaches_the_provider_and_review_once(ui, route):
    assert len(QUESTION) > 1600
    ui.mode.current(0 if route == "dictate" else 2)
    ui.review.set(route == "review")
    if route != "dictate":
        ui.editor.insert("end", "Separate typed draft")
    started, events = capture(
        ui, [(OPENING, 3000, 0), (ENDING, 66, 100)], once=route == "dictate"
    )
    assert events.count("voice") == events.count("onset") == 1
    if route == "review":
        assert ui.heard.get() == QUESTION
        ui.chat._stream.assert_not_called()
        ui.submit_heard()
    elif route == "dictate":
        assert ui.editor.get("1.0", "end").strip() == QUESTION
        ui.chat._stream.assert_not_called()
        ui.submit_text()
    wait(ui, lambda: ui.status.get() == "Ready")
    assert ui.context.asked_at == started
    assert ui.chat._stream.call_count == 1
    assert ui.chat._stream.call_args.args[0] == QUESTION
    assert ui.actions.pending[2]["body"] == "Compare the two hand presses."
    if route != "dictate":
        assert ui.editor.get("1.0", "end").strip() == "Separate typed draft"


def test_desktop_hold_never_writes_or_spends_and_resuming_stops_the_cue(ui):
    ui.preload.set(True)
    ui.speak.set(True)
    with (
        patch.object(ui.speaker, "suspend", wraps=ui.speaker.suspend) as suspend,
        patch.object(ui.actions, "prepare") as prepare,
        patch.object(ui.service, "capture_memory") as save,
    ):

        def check(key):
            if key == "resumed":
                assert suspend.called
            ui.chat._stream.assert_not_called()
            ui.warmup.start.assert_not_called()
            prepare.assert_not_called()
            save.assert_not_called()

        _, events = capture(
            ui,
            [
                ("Give me a moment.", 16, 110),
                ("Save a note: keep the ink.", 16, 90),
                ("Discard that draft.", 16, 80),
            ],
            on_event=check,
        )
        assert events.count("ack") == 1 and events.count("resumed") == 2
        ui.speaker.aside.assert_called_once_with("Take your time.")
        assert "voice" not in events and not ui.heard.get()


@pytest.mark.parametrize("action", ["append", "pause", "source", "timeout"])
def test_desktop_parked_draft_is_local_and_never_renews_a_grant(ui, action):
    text = "For the next print to look different."
    started, events = capture(ui, [(text, 12, HOLD_SECONDS * 50 + 70)])
    assert events[-1] == "parked" and ui.listener.stop.is_set()
    assert ui.heard.get() == text
    ui.chat._stream.assert_not_called()
    if action == "append":
        with patch.object(ui.listener, "start"):
            ui.append_heard()
        capture(ui, [("Would I need new ink?", 12, 72)], once=True)
        assert ui.heard.get() == text + " Would I need new ink?"
        ui.chat._stream.assert_not_called()
        ui.submit_heard()
        wait(ui, lambda: ui.status.get() == "Ready")
        assert ui.context.asked_at == started
        assert ui.chat._stream.call_args.args[0] == text + " Would I need new ink?"
        return
    if action == "pause":
        ui.pause()
    elif action == "source":
        ui.session.select(Window(7, 4, "fixture.exe", "Changed"))
    else:
        ui.heard.delete(0, "end")
        ui.heard.insert(0, "Yes.")
        ui.actions.pending = (time.monotonic() + 60, "speech_speed", {"speed": 0.9}, ())
    ui.submit_heard()
    assert not ui.heard.get() and ui.speaker.speed == 1
    ui.chat._stream.assert_not_called()


@pytest.mark.parametrize("failure", ["size", "provider", "privacy", "expiry"])
def test_desktop_recovery_or_revocation_while_thinking(ui, failure):
    text = (
        "A thought. " * 1100 + "Save a note: tail"
        if failure == "size"
        else "Explain the ink."
    )
    if failure == "provider":
        ui.chat._stream.side_effect = BudgetError("context_limit")
    if failure in ("size", "provider"):
        capture(ui, [(text, 12, 100)])
        wait(ui, lambda: bool(ui.heard.get()))
        assert ui.listener.stop.is_set() and ui.heard.get() == text
        if failure == "size":
            ui.submit_heard()
            assert ui.heard.get() == text
            ui.chat._stream.assert_not_called()
        ui.discard_review()
        return
    if failure == "expiry":
        ui.session.select(Window(7, 4, "fixture.exe", "Press"))
        ui.session.store_frame(ui.session.window, ui.session.clock(), b"fake")
        ui.refresh_frames()
        ui.frame.current(1)

    def expire(key):
        if key == "holding" and failure == "expiry":
            ui.session.frames.clear()

    words = "Privacy pause." if failure == "privacy" else "Send the draft."
    capture(ui, [("Save this as a", 12, 100), (words, 12, 100)], on_event=expire)
    assert not ui.heard.get() and not ui.actions.pending
    assert (
        ui.listener.stop.is_set()
        if failure == "privacy"
        else "expired" in ui.status.get()
    )
    ui.chat._stream.assert_not_called()


def test_study_submission_pins_original_moment_and_trailing_instruction(study):
    host, send, sent = study

    def pause(key):
        if key == "onset":
            send(
                "sample",
                epoch=0,
                seq=2,
                at=28.5,
                rate=1.5,
                playing=False,
                caption="Later correction",
            )
        if key == "holding":
            host.generate.assert_not_called()
            assert host.activity.return_point() is None

    _, events = capture(host, [(OPENING, 3000, 0), (ENDING, 66, 100)], on_event=pause)
    assert events.count("voice") == events.count("onset") == 1
    mic = {m["key"]: m for m in sent if m["op"] == "mic"}
    assert mic["voice"]["text"] == QUESTION
    assert mic["voice"]["at"] == mic["onset"]["at"] == 27
    assert "Later correction" not in mic["voice"]["hintText"]
    fields = {"id": 1, "epoch": 0, "mode": "follow", "voiceAt": mic["onset"]["at"]}
    send("coordinate", action="interpret", query=QUESTION, **fields)
    assert sent[-1]["op"] == "ordinary"
    send("cancel", replace=True, id=1)
    send("ask", question=QUESTION, **fields)
    send("ask", question=QUESTION, **fields)
    host.generate.assert_called_once()
    prompt = host.generate.call_args.args[0]
    assert prompt.split("\nUser question: ")[-1] == QUESTION
    assert "Original ink" in prompt and "Later correction" not in prompt
    assert host.activity.return_point()["at"] == 27
    assert host.activity.position == 28.5


def test_spoken_quiz_uses_the_moment_before_the_automatic_pause(study):
    host, send, sent = study
    send(
        "sample",
        epoch=0,
        seq=2,
        at=27.2,
        rate=1.5,
        playing=True,
        caption="Original ink",
    )

    def pause(key):
        if key == "onset":
            send(
                "sample",
                epoch=0,
                seq=3,
                at=28.5,
                rate=1.5,
                playing=False,
                caption="Future correction",
            )

    capture(host, [("Quiz me on this part.", 16, 90)], on_event=pause)
    at = next(m["at"] for m in sent if m.get("key") == "voice")
    assert at == 27.2
    with pytest.raises(ValueError, match="original lesson moment"):
        send("guided", action="quick", epoch=0, request=1, voiceAt=28.5)
    host.generate.assert_not_called()
    send("guided", action="quick", epoch=0, request=2, voiceAt=at)
    host.generate.assert_called_once()
    card = json.loads(host.generate.call_args.args[0])["Lesson summary"]
    assert card["through"] <= at
    assert {"Original", "ink"} <= set(card["summary"].split())
    assert "Future" not in card["summary"] and "correction" not in card["summary"]
    assert host.activity.state["detour"]["replay_at"] == at
    assert host.activity.position == 28.5


@pytest.mark.parametrize("target", ["desktop", "study"])
def test_a_displayed_approval_can_expire_during_hold(target, ui, study, monkeypatch):
    host, send, sent = study
    client = ui if target == "desktop" else host
    now = Mock(return_value=100)
    monkeypatch.setattr("brain.capabilities.monotonic", now)
    client.actions._confirm("speech_speed", {"speed": 0.9}, "Change speed?")
    pending = client.actions.pending
    if target == "desktop":
        ui.display_review()
        ui.root.update_idletasks()
    else:
        send("sample", epoch=0, seq=2, at=27, rate=1.5, playing=False)
        host.review_id = "preview"
        send("review_shown", epoch=0, review="preview")
    # Even on a coarse Windows clock, capture must follow the display receipt.
    time.sleep(0.04)

    def expire(key):
        if key == "holding":
            assert client.actions.pending is pending
            now.return_value = 161

    capture(
        client,
        [
            ("Let me think out loud.", 16, 110),
            ("Yes.", 16, 70),
            ("I'm done, go ahead.", 16, 70),
        ],
        on_event=expire,
    )
    if target == "desktop":
        wait(ui, lambda: ui.status.get() == "Ready")
        assert "expired" in ui.reply
        ui.chat._stream.assert_not_called()
    else:
        mic = {m["key"]: m for m in sent if m["op"] == "mic"}
        assert mic["onset"]["review"] == "preview"
        assert mic["voice"]["text"] == "Yes."
        fields = {"id": 1, "epoch": 0, "voiceAt": 27, "review": "preview"}
        send("coordinate", action="interpret", query="Yes.", **fields)
        send("cancel", replace=True, id=1)
        send("ask", question="Yes.", **fields)
        assert "expired" in sent[-1]["text"]
        host.generate.assert_not_called()
    assert client.speaker.speed == 1 and not client.actions.pending


def test_resuming_speech_interrupts_a_playing_local_cue(ui):
    # The sink waits for the real Speaker cancellation signal. No sound device.
    playing, interrupted = Event(), Event()
    rendered = []

    def output(data, rate, stop):
        rendered.append(data)
        playing.set()
        if stop.wait(3):
            interrupted.set()

    model = Mock()
    model.create.side_effect = lambda text, *a, **k: (text, 24000)
    ui.speaker.close()
    ui.speaker = voice.Speaker(pytest.fail, output, lambda: model)
    ui.listener.playing = ui.speaker.speaking
    ui.speak.set(True)

    def verify(key):
        if key == "ack":
            assert playing.wait(2)
        elif key == "resumed":
            assert interrupted.wait(2)

    _, events = capture(
        ui,
        [
            ("Give me a moment.", 16, 120),
            ("I am comparing the papers.", 16, 100),
            ("Discard that draft.", 16, 90),
        ],
        on_event=verify,
    )
    assert "voice" not in events and rendered == ["Take your time."]
    ui.chat._stream.assert_not_called()


def test_study_does_not_substitute_a_new_moment_for_an_expired_onset(study):
    host, send, sent = study
    tag = host.listener.stop = Event()
    before = time.monotonic() - 3
    for seq in range(2, 16):
        send("sample", epoch=0, seq=seq, at=25 + seq, rate=1.5, playing=True)
    send("_mic", tag=tag, key="onset", text="", captured_at=before)
    assert tag.is_set() and "expired" in sent[-1]["text"]
    send("_mic", tag=tag, key="voice", text=QUESTION)
    assert sent[-1]["key"] == "failed"
    assert host.activity.return_point() is None
    host.generate.assert_not_called()


def test_study_timeout_disarms_and_late_words_cannot_restore_the_recording(study):
    host, send, sent = study
    send("sample", seq=2, epoch=0, at=27, playing=False)
    text = "Save a note:"
    _, events = capture(host, [(text, 16, HOLD_SECONDS * 50 + 100)])
    assert events[-1] == "parked"
    assert host.listener.stop.is_set() and host.mic_mode == "off"
    parked = sent[-1]
    assert parked["key"] == "parked" and parked["text"] == text and parked["at"] == 27
    send("_mic", tag=host.listener.stop, key="voice", text="Yes.")
    assert sent[-1] == parked and not host.actions.pending
    assert host.activity.return_point() is None
    host.generate.assert_not_called()


@pytest.mark.parametrize("stop", ["seek", "position", "private", "frame", "size"])
def test_study_retired_drafts_never_reach_actions_or_inference(study, stop):
    host, send, sent = study
    send("sample", epoch=0, seq=2, at=27, rate=1.5, playing=False)
    host.preload = True
    host.read_aloud = True
    before = host.activity.revision

    def change(key):
        if key == "ack":
            if stop in ("seek", "position"):
                send("sample", seq=3, at=42, epoch=int(stop == "seek"), rate=1.5)
            if stop == "private":
                send("stop")

    with patch.object(host.actions, "prepare") as prepare:
        capture(
            host,
            [("Give me a moment", 12, 110), ("Save a note: private.", 16, 90)],
            on_event=change,
        )
        assert not any(m.get("key") == "voice" for m in sent)
        if stop in ("seek", "position", "private"):
            assert host.listener.stop.is_set()
        if stop in ("frame", "size"):
            assert host.activity.revision == before
            with pytest.raises(ValueError):
                if stop == "frame":
                    send(
                        "ask",
                        epoch=0,
                        voiceAt=27,
                        frameAt=28,
                        image="ZmFrZQ==",
                        question="Why?",
                    )
                else:
                    send("ask", epoch=0, question="x" * (QUESTION_CHARS + 1))
            host.speaker.aside.assert_called_once_with("Take your time.")
        host.generate.assert_not_called()
        host.warmup.start.assert_not_called()
        prepare.assert_not_called()
