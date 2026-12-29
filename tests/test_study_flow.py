"""Cross-feature checks with a real vault, a disposable source and fake inference."""

from threading import Event
from unittest.mock import patch

import pytest

from brain.course_host import Host
from brain.handoff import return_study_answer
from brain.memory import MemoryService
from brain.provider_budget import BudgetError

SOURCE = {
    "kind": "video",
    "title": "Derivatives",
    "url": "https://www.youtube.com/watch?v=Example1234",
    "at": 27,
}


@pytest.fixture
def lesson(tmp_path):
    library = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    sent = []
    host = Host(library, sent.append)
    host.dispatch({"op": "open", "source": SOURCE})
    a = host.activity

    def send(op, **data):
        host.dispatch(dict(data, op=op, session=a.session))

    send(
        "sample", seq=1, epoch=0, at=27, rate=1.5, caption="Multiplying the two rates."
    )
    with patch.object(host, "generate") as generate:
        yield host, send, sent, generate
    a.stop()
    library.close()


@pytest.mark.parametrize(
    "hello", [None, {}, {"reviewAck": False}, {"reviewAck": "yes"}, {"reviewAck": True}]
)
def test_study_native_host_rejects_an_older_panel_before_opening(tmp_path, hello):
    sent = []
    host = Host(
        MemoryService(tmp_path / "vault", tmp_path / "test.db", {}), sent.append
    )
    if hello is not None:
        host.queue.put({"op": "hello", **hello})
    host.queue.put({"op": "open", "source": SOURCE, "planAware": True, "archive": True})
    host.queue.put({"op": "disconnect"})
    with patch("brain.course_host.Activity") as activity:
        host.run()
    activity.assert_not_called()
    assert host.activity is None
    assert len(sent) == 1 and sent[0]["op"] == "ended"
    assert "reload" in sent[0]["text"].lower()


def test_study_native_handshake_precedes_the_invitation(tmp_path):
    sent = []
    host = Host(
        MemoryService(tmp_path / "vault", tmp_path / "test.db", {}), sent.append
    )
    host.queue.put({"op": "hello", "reviewAck": True, "spokenDraft": True})
    host.queue.put({"op": "open", "source": SOURCE, "planAware": True})
    host.queue.put({"op": "disconnect"})
    host.run()
    assert sent[0] == {"op": "hello", "reviewAck": True, "spokenDraft": True}
    assert sent[1]["op"] == "ready" and sent[1]["reviewAck"] is True
    assert sent[1]["coordination"] is True and sent[1]["session"]


def test_study_audio_save_updates_phrase_and_disarms_the_listener(lesson):
    host, send, sent, _ = lesson
    assert sent[0]["wakePhrase"] == host.listener.wake_phrase
    host.mic_mode = "wake"
    tag = host.listener.stop = Event()
    settings = {"input": "USB", "output": "Phones", "channel": "1"}
    with patch("brain.course_host.save_audio", return_value="af_heart") as save:
        send("save_audio", **settings, wake="!")
        assert sent[-1]["op"] == "audio_error" and not tag.is_set()
        save.assert_not_called()
        send("save_audio", **settings, wake=" Luna ")
        assert save.call_args.kwargs["wake"] == "Luna"
    assert tag.is_set() and host.mic_mode == "off"
    assert sent[-1]["op"] == "audio_saved"
    assert sent[-1]["wakePhrase"] == host.listener.wake_phrase == "Luna"


def test_followup_interrupts_without_repeating_cue_and_video_rearms(lesson):
    h, send, _sent, _ = lesson
    tag = h.listener.stop = Event()
    h.mic_mode = "conversation"
    h.preload = False
    with patch.object(h.speaker, "wake_cue") as cue:
        send("_mic", tag=tag, key="onset", text="")
        turn = h.turn
        send("_mic", tag=tag, key="onset", text="follow")
        cue.assert_called_once_with()
        assert h.turn > turn
    send("sample", seq=2, epoch=0, at=28, rate=1.5, playing=True)
    assert h.listener.rearm.is_set()


@pytest.mark.parametrize("replacement", ["restart", "ask", "bookmark", "seek", "once"])
def test_study_microphone_packets_belong_to_one_listen_and_utterance(
    lesson, replacement
):
    host, send, sent, generate = lesson
    listener = host.listener
    host.preload = False

    def start(mode):
        listener.cancel()
        if mode != "off":
            listener.stop = Event()

    def packet(key, text=""):
        listener.emit(listener.stop, key, text)
        return host.queue.get(timeout=1)

    with patch.object(listener, "start", side_effect=start):
        send("mic_mode", mode="chat", commandId=1)
        host.dispatch(packet("onset"))
        first = sent[-1]
        assert first["commandId"] == 1
        delayed = packet("voice", "Save a note: before cancel")
        if replacement == "restart":
            send("cancel", tasks=True, commandId=2)
            send("mic_mode", mode="off", commandId=3)
            send("mic_mode", mode="chat", commandId=4)
        elif replacement == "once":
            send("dictate", commandId=4)
        elif replacement == "ask":
            send(
                "coordinate",
                action="interpret",
                query="List capabilities",
                epoch=0,
                id=1,
                commandId=4,
            )
        elif replacement == "bookmark":
            send("bookmark", label="New choice", commandId=4)
        else:
            send("cancel", tasks=True, commandId=4)
            send("sample", seq=2, epoch=1, at=240, rate=1)
        before = len(sent)
        host.dispatch(delayed)
        assert len(sent) == before
        host.dispatch(packet("onset"))
        current = sent[-1]
        assert current["commandId"] == 4 and current["utterance"] != first["utterance"]
        send("cancel", tasks=True, commandId=2)  # A late control from the old listener.
        host.dispatch({**delayed, "key": "failed"})
        assert not listener.stop.is_set() and sent[-1] == current
        host.dispatch(packet("decoding"))
        assert sent[-1]["utterance"] == current["utterance"]
        answer = packet("voice", "Explain this.")
        host.dispatch(answer)
        assert sent[-1]["text"] == "Explain this."
        assert (
            sent[-1]["commandId"] == 4 and sent[-1]["utterance"] == current["utterance"]
        )
        assert sent[-1]["mode"] == ("off" if replacement == "once" else "chat")
        after = len(sent)
        host.dispatch(answer)
        assert len(sent) == after
    generate.assert_not_called()


def test_study_bookmark_drops_words_but_reports_followups_and_timeout(
    lesson, monkeypatch
):
    from unittest.mock import Mock

    from brain import voice

    host, send, sent, generate = lesson
    listener = host.listener
    tag = listener.stop = Event()
    host.preload = False
    monkeypatch.setattr(voice, "FOLLOW_SECONDS", 1)
    monkeypatch.setattr(voice, "likely_speech", lambda _: True)
    monkeypatch.setattr("webrtcvad.Vad.is_speech", lambda _, b, rate: bool(b[0]))
    monkeypatch.setattr(
        listener.engine, "words", Mock(side_effect=["Expired.", "Fresh."])
    )
    detector = Mock()
    detector.predict.return_value = {"wake": 1.0}
    with (
        patch.object(listener, "start"),
        patch.object(host.speaker, "wake_cue"),
        patch("brain.voice.time") as capture,
    ):
        send("mic_mode", mode="conversation", commandId=1)
        capture.monotonic.return_value = host.command_at + 1

        def drain():
            while not host.queue.empty():
                host.dispatch(host.queue.get_nowait())

        def blocks():
            yield from [b"W" * 640] * 4
            drain()
            onset = sent[-1]
            assert onset["key"] == "onset"
            yield from [b"A" * 640] * 12 + [bytes(640)] * 45
            # Both the obsolete words and the current listener's follow-up
            # status are now queued behind a separate panel command.
            send("bookmark", label="Marked", commandId=2)
            drain()
            follow = sent[-1]
            assert follow["key"] == "ready" and follow["text"] == "follow"
            assert follow["stateOnly"] and follow["listenerId"] == 1
            assert follow["signalId"] > onset["signalId"]
            assert not host.active_utterance and "Expired." not in str(sent)
            capture.monotonic.return_value = host.command_at + 2
            yield from [b"A" * 640] * 12 + [bytes(640)] * 45
            drain()
            assert any(m.get("key") == "voice" and m["text"] == "Fresh." for m in sent)
            yield from [bytes(640)] * 50
            send("bookmark", label="Again", commandId=3)
            drain()
            end = sent[-1]
            assert end["key"] == "ready" and end["text"] == "conversation"
            assert end["stateOnly"] and end["listenerId"] == 1
            assert end["signalId"] > follow["signalId"]

        listener.consume(
            "conversation",
            blocks(),
            lambda k, v="": listener.emit(tag, k, v),
            detector,
            tag,
        )
    generate.assert_not_called()


def test_study_queued_speech_cannot_cross_onsets_in_one_listener(lesson):
    host, send, sent, _ = lesson
    listener = host.listener
    host.preload = False
    listener.stop = Event()
    with patch.object(listener, "start"):
        send("mic_mode", mode="chat", commandId=1)
    for key in ("onset", "voice", "onset", "voice"):
        listener.emit(listener.stop, key, key)
    first, late, next_onset, current = [host.queue.get(timeout=1) for _ in range(4)]
    host.dispatch(first)
    host.dispatch(next_onset)
    second = sent[-1]
    host.dispatch(first)  # Delayed onset as well as a delayed completion.
    host.dispatch(late)
    assert sent[-1] == second
    host.dispatch(current)
    assert sent[-1]["key"] == "voice"
    assert sent[-1]["utterance"] == second["utterance"]
    after = len(sent)
    host.dispatch(next_onset)
    host.dispatch(current)
    assert len(sent) == after


def _deliver_buffered_speech(host, captured_at, text):
    listener = host.listener
    # The detector only exposes the capture timestamp during its onset callback.
    with patch.object(listener, "onset_at", captured_at, create=True):
        listener.emit(listener.stop, "onset", "")
    listener.emit(listener.stop, "decoding", "")
    listener.emit(listener.stop, "voice", text)
    while not host.queue.empty():
        host.dispatch(host.queue.get_nowait())


@pytest.mark.parametrize("replacement", ["cancel", "bookmark", "question", "seek"])
def test_study_buffered_speech_cannot_overtake_a_replacing_command(lesson, replacement):
    host, send, sent, generate = lesson
    host.listener.stop = Event()
    host.mic_mode = "chat"
    host.preload = False
    with patch("brain.course_host.time") as clock:
        clock.monotonic.return_value = 10.0
        if replacement == "bookmark":
            send("bookmark", label="New choice", commandId=3)
        elif replacement == "question":
            send(
                "coordinate",
                action="interpret",
                query="List capabilities",
                epoch=0,
                id=1,
                commandId=3,
            )
        elif replacement == "seek":
            send("sample", seq=2, epoch=1, at=240, rate=1)
        else:
            send("cancel", tasks=True, commandId=3)
        clock.monotonic.return_value = 12.0
        before = len(sent), host.turn, host.submission
        _deliver_buffered_speech(host, 9.5, "Save a note: before cancel")
        assert (len(sent), host.turn, host.submission) == before
        _deliver_buffered_speech(host, 11.5, "Stop listening.")
        assert sent[-1]["key"] == "voice" and sent[-1]["text"] == "Stop listening."
    generate.assert_not_called()


def test_study_capture_gap_ends_single_dictation_without_forwarding(lesson):
    host, send, sent, generate = lesson
    with patch.object(host.listener, "start"):
        send("dictate", commandId=1)
    tag = host.listener.stop = Event()
    before = len(sent)
    _deliver_buffered_speech(host, float("-inf"), "Save a note: stale audio")
    assert tag.is_set() and host.mic_mode == "off"
    assert len(sent) == before + 1 and sent[-1]["key"] == "failed"
    assert sent[-1]["utterance"] == 0 and sent[-1]["mode"] == "off"
    assert "stale audio" not in str(sent)
    generate.assert_not_called()


@pytest.mark.parametrize("after_rearm", [False, True], ids=["capturing", "rearmed"])
def test_study_listener_timeout_after_bookmark_turns_off_mic_and_voice_help(
    lesson, monkeypatch, after_rearm
):
    import sys
    from contextlib import contextmanager
    from types import SimpleNamespace

    import webrtcvad

    from brain import voice

    host, send, sent, generate = lesson
    host.preload = False
    closed = Event()

    def emit(tag, key, text):
        host.queue_mic(tag, key, text)
        if key == "onset":
            # Let the bookmark retire this utterance before the next mic read.
            assert host.listener.rearm.wait(timeout=4)

    @contextmanager
    def stream(callback, **kwargs):
        # Four voiced blocks trigger onset. Only a subsequent block lets the
        # listener process the rearm before the real input timeout.
        for _ in range(4):
            callback(b"A" * 640, 320, None, None)
        if after_rearm:
            callback(bytes(640), 320, None, None)
        try:
            yield SimpleNamespace(active=True)
        except TimeoutError:
            closed.set()
            raise

    monkeypatch.setitem(
        sys.modules, "sounddevice", SimpleNamespace(RawInputStream=stream)
    )
    monkeypatch.setitem(
        sys.modules, "faster_whisper.vad", SimpleNamespace(get_vad_model=lambda: None)
    )
    monkeypatch.setattr(
        voice, "preferences", lambda: {"input": "test", "channel": "Auto"}
    )
    monkeypatch.setattr(voice, "resolve", lambda *args: (1, 1, "Synthetic"))
    monkeypatch.setattr(
        voice, "time", SimpleNamespace(monotonic=lambda: host.command_at + 1)
    )
    monkeypatch.setattr(webrtcvad.Vad, "is_speech", lambda *args: True)
    monkeypatch.setattr(voice, "likely_speech", lambda frames: True)
    monkeypatch.setattr(host.listener, "emit", emit)
    monkeypatch.setattr(host.listener, "engine", SimpleNamespace(prepare=lambda: None))
    send("mic_mode", mode="chat", commandId=1)
    onset = None
    try:
        while True:
            event = host.queue.get(timeout=4)
            host.dispatch(event)
            if event["key"] == "onset":
                assert onset is None and sent[-1]["key"] == "onset"
                onset = event["utterance"]
                send("bookmark", label="Marked", commandId=2)
            if event["key"] == "failed":
                break
        assert closed.is_set() and host.command_id == 2
        assert onset is not None and onset > 0
        # A timeout belongs to the old recording or to the now-idle listener.
        expected = (2, 0) if after_rearm else (1, onset)
        assert (event["commandId"], event["utterance"]) == expected
        assert host.mic_mode == "off" and host.listener.stop.is_set()
        assert sent[-1]["mode"] == "off" and sent[-1]["listenerId"] == 1
        assert (sent[-1]["commandId"], sent[-1]["utterance"]) == expected
        assert sent[-1]["key"] == "failed" and sent[-1]["stateOnly"]
        send("ask", epoch=0, question="What can you do?", commandId=3)
        assert "Bookmark this part" in sent[-1]["text"]
        assert "Type or say" not in sent[-1]["text"]
        generate.assert_not_called()
    finally:
        host.listener.cancel()


@pytest.mark.parametrize("key", ["voice", "failed"])
def test_study_bookmark_ends_single_dictation_and_rejects_late_result(lesson, key):
    host, send, sent, generate = lesson
    host.preload = False
    with patch.object(host.listener, "start"):
        send("dictate", commandId=1)
    tag = host.listener.stop = Event()
    host.listener.emit(tag, "onset", "")
    host.dispatch(host.queue.get_nowait())
    host.listener.emit(tag, key, "Save a note: expired")
    send("bookmark", label="Marked", commandId=2)
    before = len(sent)
    host.dispatch(host.queue.get_nowait())
    assert tag.is_set() and host.mic_mode == "off"
    assert host.command_id == 2 and len(sent) == before
    assert "expired" not in str(sent)
    generate.assert_not_called()


def test_study_interrupted_speech_cannot_cross_a_bookmark_or_new_review(
    lesson, interrupted_confirmation
):
    host, send, sent, generate = lesson
    host.preload = False
    with patch.object(host.listener, "start"):
        send("mic_mode", mode="chat", commandId=1)
    events = interrupted_confirmation(host.listener)
    assert "empty" in events and "voice" not in events
    while not host.queue.empty():
        event = host.queue.get_nowait()
        host.dispatch(event)
        if event["key"] == "onset":
            send("bookmark", label="Marked", commandId=2)
            ref = _delete_prompt(host, send, sent)
    assert host.mic_mode == "chat" and not host.listener.stop.is_set()
    assert host.actions.pending and host.displayed_review
    # Even a later device failure while idle can only turn off this listener.
    host.listener.emit(host.listener.stop, "failed", "Unavailable")
    host.dispatch(host.queue.get_nowait())
    assert host.mic_mode == "off" and sent[-1]["stateOnly"]
    assert host.actions.pending and host.displayed_review
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    generate.assert_not_called()


def test_shared_lesson_conversation_actions_are_local(lesson):
    host, send, sent, generate = lesson
    for words in (
        "Bookmark this part",
        "Save this idea: Model connected gears",
        "Speak slower",
        "Find my notes about gears",
    ):
        send("ask", epoch=0, question=words)
        assert sent[-1]["op"] == "answer"
    assert "gears" in sent[-1]["text"]
    assert host.activity.state["bookmarks"][-1]["at"] == 27
    assert host.speaker.speed == 0.9
    saved = host.lib.read_memory(host.actions.focus["ref"])
    assert saved["kind"] == "idea" and saved["locator"].startswith(host.activity.ref)
    assert not generate.called and not host.activity.state["questions"]


@pytest.mark.parametrize(
    "stop",
    ["Interrupt", "Microphone off", "Stop listening", "Hey Athena, microphone off"],
)
def test_study_stop_abandons_a_pending_deletion(lesson, stop):
    host, send, sent, _ = lesson
    send("ask", epoch=0, question="Save a note: Keep this")
    ref = host.actions.focus["ref"]
    send("ask", epoch=0, question="Forget that note")
    assert host.actions.pending
    # Replay the explicit panel stops tested in voice-panel.test.cjs.
    if stop != "Interrupt":
        host.listener.stop = Event()
        host.mic_mode = "chat"
        host.preload = False
        send("_mic", tag=host.listener.stop, key="onset", text="")
        send("_mic", tag=host.listener.stop, key="voice", text=stop)
        assert sent[-1]["text"] == stop
    send("cancel", replace=False, tasks=stop == "Interrupt")
    with patch.object(host.listener, "start"):
        send("mic_mode", mode="off")
    assert not host.actions.pending
    send("cancel", replace=True)
    send("ask", epoch=0, question="Yes")
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"


@pytest.mark.parametrize("review_speech", [False, True])
@pytest.mark.parametrize(
    "onset", ["before_prepare", "before_send", "before_ack", "shown"]
)
def test_study_speech_needs_a_displayed_review_at_queue_time(
    lesson, onset, review_speech
):
    host, send, sent, generate = lesson
    assert sent[0]["reviewAck"] is True
    send("ask", epoch=0, question="Save a note: Keep this")
    ref = host.actions.focus["ref"]
    host.listener.stop = Event()
    host.mic_mode = "chat"
    host.preload = False

    def speak():
        for key in ("onset", "decoding", "voice"):
            host.listener.emit(host.listener.stop, key, "Yes" if key == "voice" else "")

    prepare = host.local_action

    def prepare_preview(question):
        if onset == "before_prepare":
            speak()
        return prepare(question)

    def deliver(message):
        if onset == "before_send" and message.get("review"):
            speak()
        sent.append(message)

    with (
        patch.object(host, "local_action", prepare_preview),
        patch.object(host, "send", deliver),
    ):
        _panel_ask(send, sent, "Forget that note", display=False)
    review = sent[-1]["review"]
    if onset == "before_ack":
        speak()
    send("review_shown", epoch=0, review=review)
    if onset == "shown":
        speak()
    assert host.actions.pending

    # Delay all listener events until the host has the display acknowledgement.
    for _ in range(3):
        host.dispatch(host.queue.get(timeout=1))
    start, decoding, voice = sent[-3:]
    assert [m["key"] for m in (start, decoding, voice)] == [
        "onset",
        "decoding",
        "voice",
    ]
    assert start.get("review") == (review if onset == "shown" else None)
    if review_speech:
        # Pausing input while editing a draft is not an explicit stop.
        with patch.object(host.listener, "start"):
            send("mic_mode", mode="off")
    decision = "Yes, please!" if review_speech else voice["text"]
    _panel_ask(send, sent, decision, review=start.get("review"), local=True)
    if onset == "shown":
        assert sent[-1]["text"] == "Deleted the note."
        assert host.actions.focus is None
    else:
        assert "No pending action" in sent[-1]["text"]
        assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    assert not host.actions.pending
    generate.assert_not_called()


@pytest.mark.parametrize("review_speech", [False, True])
@pytest.mark.parametrize("captured_at", [19.9, 20.0, 20.1, 21.1])
def test_study_buffered_approval_requires_capture_after_the_first_receipt(
    lesson, captured_at, review_speech
):
    host, send, sent, generate = lesson
    host.listener.stop = Event()
    host.mic_mode = "chat"
    host.preload = False
    with patch("brain.course_host.time") as clock:
        clock.monotonic.return_value = 19.0
        send("ask", epoch=0, question="Save a note: Keep this")
        ref = host.actions.focus["ref"]
        _panel_ask(send, sent, "Forget that note", display=False)
        review = sent[-1]["review"]
        send("review_shown", epoch=0, review="earlier")
        clock.monotonic.return_value = 20.0
        send("review_shown", epoch=0, review=review)
        clock.monotonic.return_value = 21.0
        send("review_shown", epoch=0, review=review)  # Duplicate after fresh speech.
        send("sample", seq=2, epoch=0, at=27, rate=1)
        clock.monotonic.return_value = 22.0
        _deliver_buffered_speech(host, captured_at, "Yes")
    start, _, voice = sent[-3:]
    assert start["key"] == "onset" and voice["text"] == "Yes"
    assert start["review"] == (review if captured_at > 20.0 else None)
    if review_speech:
        with patch.object(host.listener, "start"):
            send("mic_mode", mode="off")
    decision = "Yes, please!" if review_speech else voice["text"]
    _panel_ask(send, sent, decision, review=start["review"], local=True)
    if captured_at > 20.0:
        assert sent[-1]["text"] == "Deleted the note."
    else:
        assert "No pending action" in sent[-1]["text"]
        assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    assert not host.actions.pending
    generate.assert_not_called()


def test_study_buffered_audio_requires_display_before_capture(lesson, captured_yes):
    host, send, sent, generate = lesson
    host.mic_mode = "chat"
    host.preload = False
    send("ask", epoch=0, question="Save a note: Keep this")
    ref = host.actions.focus["ref"]
    _panel_ask(send, sent, "Forget that note", display=False)
    review = sent[-1]["review"]

    def display():
        send("review_shown", epoch=0, review=review)

    fresh = captured_yes(host.listener, display)
    while not host.queue.empty():
        host.dispatch(host.queue.get_nowait())
    events = {m["key"]: m for m in sent if m.get("op") == "mic"}
    assert events["voice"]["text"] == "Yes."
    identity = events["onset"]["review"]
    assert identity == (review if fresh else None)
    _panel_ask(send, sent, events["voice"]["text"], review=identity, local=True)
    if fresh:
        assert sent[-1]["text"] == "Deleted the note."
    else:
        assert "No pending action" in sent[-1]["text"]
        assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    assert not host.actions.pending
    generate.assert_not_called()


def test_study_lost_correction_cannot_authorise_deletion(
    lesson, interrupted_confirmation
):
    host, send, sent, generate = lesson
    host.mic_mode = "chat"
    host.preload = False
    ref = _delete_prompt(host, send, sent)
    events = interrupted_confirmation(host.listener)
    while not host.queue.empty():
        host.dispatch(host.queue.get_nowait())
    assert "voice" not in events and "empty" in events
    mic = [m for m in sent if m.get("op") == "mic" and m["key"] != "level"]
    assert not any(m["key"] == "voice" for m in mic)
    assert mic[-1]["key"] == "ready" and mic[-1]["mode"] == "chat"
    assert not host.actions.pending
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    generate.assert_not_called()


@pytest.mark.parametrize("ack", ["missing", "stale", "wrong_epoch", "wrong_session"])
def test_study_unacknowledged_review_cannot_grant_a_decision(lesson, ack):
    host, send, sent, generate = lesson
    ref = _delete_prompt(host, send, sent)
    previous = sent[-1]["review"]
    _panel_ask(send, sent, "Forget that note", display=False)
    current = sent[-1]["review"]
    if ack == "stale":
        send("review_shown", epoch=0, review=previous)
    elif ack == "wrong_epoch":
        send("review_shown", epoch=1, review=current)
    elif ack == "wrong_session":
        host.dispatch(
            {"op": "review_shown", "session": "other", "epoch": 0, "review": current}
        )
    # An older panel can echo the latest token even for speech that began earlier.
    _panel_ask(send, sent, "Yes", review=current, local=True)
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    assert not host.actions.pending
    generate.assert_not_called()


def _delete_prompt(host, send, sent):
    send("ask", epoch=0, question="Save a note: Keep this")
    ref = host.actions.focus["ref"]
    _panel_ask(send, sent, "Forget that note")
    assert host.actions.pending
    return ref


def _panel_ask(
    send, sent, text, *, review=None, local=False, mode="follow", display=True
):
    serial = max((m["id"] for m in sent if type(m.get("id")) is int), default=0) + 1
    fields = {"id": serial, "epoch": 0, "mode": mode, "review": review}
    send("coordinate", action="interpret", query=text, **fields)
    reply = sent[-1]
    assert reply["op"] == "ordinary" and reply["id"] == serial
    assert reply.get("local", False) is local and "review" not in reply
    send("cancel", replace=True, id=serial)
    send("ask", question=text, **fields)
    assert sent[-1]["id"] == serial
    if display and sent[-1].get("review"):
        send("review_shown", epoch=0, review=sent[-1]["review"])


def _review_reply(send, sent, text):
    preview = sent[-1]
    _panel_ask(send, sent, text, review=preview.get("review"), local=True)


@pytest.mark.parametrize(
    "replacement",
    ["Where were we?", "Another question with a missing frame", "Side question, why?"],
)
def test_study_replacement_before_evidence_retires_deletion(lesson, replacement):
    host, send, sent, generate = lesson
    host.activity.record_question("Why rates?", "A product.")
    ref = _delete_prompt(host, send, sent)
    with patch.object(host, "task"):
        send("coordinate", action="interpret", epoch=0, query=replacement, id=4)
    if sent[-1]["op"] == "ordinary":
        send("cancel", replace=True)  # recap or missing frame, no ask follows
    send("ask", epoch=0, question="Yes")
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    assert not host.actions.pending and "pending" in sent[-1]["text"]
    _panel_ask(send, sent, "Forget that note")
    _review_reply(send, sent, "Yes")
    assert sent[-1]["text"] == "Deleted the note."
    generate.assert_not_called()


@pytest.mark.parametrize(
    "negative", ["Cancel", "No, thanks.", "Never mind", "Skip", "Don’t"]
)
def test_study_decisions_stay_local_across_cancellation(lesson, negative):
    host, send, sent, generate = lesson
    ref = _delete_prompt(host, send, sent)
    _review_reply(send, sent, negative)
    assert not host.actions.pending
    _review_reply(send, sent, "Yes")
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    _panel_ask(send, sent, "Forget that note")
    _review_reply(send, sent, "Yes, please!")
    assert sent[-1]["text"] == "Deleted the note."
    generate.assert_not_called()


@pytest.mark.parametrize(
    "action", ["recap", "playback", "dismiss_review", "ask", "coordinate", "empty"]
)
def test_study_interruption_or_failed_submission_retires_review(lesson, action):
    host, send, sent, generate = lesson
    ref = _delete_prompt(host, send, sent)
    if action == "ask":
        with pytest.raises(ValueError, match="source changed"):
            send("ask", epoch=1, question="Yes")
    elif action == "coordinate":
        send("coordinate", action="interpret", epoch=1, query="Yes", id=3)
    elif action == "empty":
        host.listener.stop = Event()
        send("_mic", tag=host.listener.stop, key="onset", text="")
        send("_mic", tag=host.listener.stop, key="empty", text="")
    else:
        send(action)
    assert not host.actions.pending
    _review_reply(send, sent, "Yes")
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    generate.assert_not_called()


def test_study_late_confirmation_cannot_approve_a_new_review(lesson):
    host, send, sent, generate = lesson
    ref = _delete_prompt(host, send, sent)
    old = sent[-1]["review"]
    _panel_ask(send, sent, "Forget that note")
    assert old != sent[-1]["review"]
    _panel_ask(send, sent, "Yes", review=old, local=True)
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    assert not host.actions.pending
    generate.assert_not_called()


@pytest.mark.parametrize(
    "first, coordinated", [("Cancel", False), ("No", True), ("Yes", True)]
)
def test_study_replaced_decision_cannot_leave_deletion_live(lesson, first, coordinated):
    host, send, sent, generate = lesson
    ref = _delete_prompt(host, send, sent)
    review = sent[-1]["review"]
    send(
        "coordinate",
        action="interpret",
        epoch=0,
        query=first,
        id=2,
        review=review,
    )
    # A duplicate receipt cannot restore a token already claimed by the first reply.
    send("review_shown", epoch=0, review=review)
    # A second submission arrives before the first local reply is handled.
    # The panel drops the first ordinary event because its id is stale.
    if coordinated:
        _panel_ask(send, sent, "Yes", review=review, local=True)
    else:
        send("cancel", replace=True)
        send("ask", epoch=0, question="Yes")
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    assert not host.actions.pending
    _panel_ask(send, sent, "Forget that note")
    _review_reply(send, sent, "Yes")
    assert sent[-1]["text"] == "Deleted the note."
    generate.assert_not_called()


@pytest.mark.parametrize(
    "action, words",
    [
        ("side", "Yes"),
        ("think", "Jarvis, cancel please."),
        ("pair", "No, thank you."),
        ("review", "Please confirm."),
        ("research", "Approve the search, please!"),
        ("interpret", "Side question, cancel please."),
        ("interpret", "Think about yes in the background"),
    ],
)
def test_study_decisions_cannot_start_a_side_task(lesson, action, words):
    host, send, sent, generate = lesson
    ref = _delete_prompt(host, send, sent)
    with patch.object(host, "task") as task:
        for serial in (2, 3):  # Both a pending decision and a standalone one.
            send("coordinate", action=action, epoch=0, query=words, id=serial)
            assert sent[-1]["op"] == "task_error" and not host.actions.pending
        task.assert_not_called()
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    generate.assert_not_called()


@pytest.mark.parametrize(
    "delay", ["evidence", "preview", "missing", "confirmation", "different_text"]
)
def test_study_unseen_or_unmatched_preview_can_never_authorize_deletion(lesson, delay):
    host, send, sent, generate = lesson
    send("ask", epoch=0, question="Save a note: Keep this")
    ref = host.actions.focus["ref"]
    delete = "Forget that note"
    send("coordinate", action="interpret", query=delete, epoch=0, id=1)
    send("cancel", replace=True, id=1)
    if delay == "evidence":
        send("coordinate", action="interpret", query="Pause", epoch=0, id=2)
        send("ask", epoch=0, question=delete, id=1)
        assert not host.actions.pending
    else:
        send("ask", epoch=0, question=delete, id=1)
        review = sent[-1]["review"]
        if delay == "preview":
            # The panel has submitted Pause without ever displaying the prompt.
            send("coordinate", action="interpret", query="Pause", epoch=0, id=2)
            send("cancel", replace=True, id=2)
        elif delay == "missing":
            send("ask", epoch=0, question="Yes")
        else:
            send("review_shown", epoch=0, review=review)
            send(
                "coordinate",
                action="interpret",
                query="Yes",
                epoch=0,
                id=2,
                review=review,
            )
            assert sent[-1]["local"] and "review" not in sent[-1]
            if delay == "confirmation":
                send("ask", epoch=0, question="Yes", id=2)  # missing the proof
            else:
                send("ask", epoch=0, question="Do it", id=2, review=review)
    _panel_ask(send, sent, "Yes", local=True)
    assert not host.actions.pending
    assert host.lib.read_memory(ref)["body"].strip() == "Keep this"
    _panel_ask(send, sent, delete)
    _review_reply(send, sent, "Yes, please.")
    assert sent[-1]["text"] == "Deleted the note."
    generate.assert_not_called()


@pytest.mark.parametrize(
    "words",
    ["What can you do right now?", "Please list capabilities", "Jarvis, help please."],
)
def test_study_help_precedes_evidence_and_needs_no_provider(lesson, words):
    host, send, sent, generate = lesson
    host.models = []
    with (
        patch.object(host.activity, "prompt", side_effect=AssertionError),
        patch.object(host, "ensure_runtime", side_effect=AssertionError),
    ):
        _panel_ask(send, sent, words, local=True)
    assert sent[-1]["op"] == "answer" and "Bookmark" in sent[-1]["text"]
    assert not host.activity.state["questions"]
    generate.assert_not_called()


def test_study_guide_uses_panel_state_without_evidence_or_detour(lesson):
    host, send, sent, generate = lesson
    host.models = []
    with (
        patch.object(host.activity, "prompt", side_effect=AssertionError),
        patch.object(host, "ensure_runtime", side_effect=AssertionError),
    ):
        for question, expected in [
            ("How do I start a lesson?", "Follow along"),
            ("How do you decide what to remember?", "Study Along keeps"),
            ("Which model are you using?", "configured for local text"),
            ("What are your settings?", "Lesson mode is teach"),
            ("Search your docs for time travel", "can't verify"),
        ]:
            _panel_ask(send, sent, question, local=True, mode="teach")
            assert sent[-1]["op"] == "answer" and sent[-1]["instant"]
            assert sent[-1]["preference"] and expected in sent[-1]["text"]
    assert not host.activity.state["questions"]
    assert not host.activity.state.get("detour") and not host.last_user
    generate.assert_not_called()


def test_study_lookup_uses_selected_sections_without_captions_or_review(lesson):
    host, send, sent, generate = lesson
    host.models = ["qwen3:8b"]
    with (
        patch.object(host.activity, "prompt", side_effect=AssertionError),
        patch(
            "brain.course_host.LocalChat._stream",
            side_effect=[
                iter(['["voice","drafts"]']),
                iter(["You can review a draft."]),
            ],
        ) as model,
    ):
        _panel_ask(
            send,
            sent,
            "How does Athena handle a long silence?",
            local=True,
            mode="teach",
        )
        host.inference.join(3)
        while not host.queue.empty():
            host.dispatch(host.queue.get_nowait())
    assert sent[-1]["op"] == "answer" and sent[-1]["preference"]
    assert sent[-1]["text"] == "You can review a draft."
    assert all("Multiplying" not in str(call) for call in model.call_args_list)
    packet = model.call_args_list[1].args[0]
    assert "Lesson mode is teach" in packet and "30 seconds" in packet
    assert "Ctrl+Shift+M" not in packet and "Choose Speak" in packet
    assert not host.activity.state["questions"] and not host.activity.state.get(
        "detour"
    )
    generate.assert_not_called()


def test_study_help_sizes_examples_in_selected_mode_without_starting_a_detour(
    monkeypatch, request
):
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", "2630")
    host, send, sent, generate = request.getfixturevalue("lesson")
    host.models = ["qwen3:8b"]
    for mode in ("follow", "teach", "follow"):
        _panel_ask(send, sent, "List capabilities", mode=mode, local=True)
        assert ("How do tides work?" in sent[-1]["text"]) is (mode == "follow")
        assert host.activity.mode == "follow"
        assert not host.activity.state["questions"] and not host.activity.state.get(
            "detour"
        )
    generate.assert_not_called()
    # Check the corresponding real envelopes without starting a provider.
    for mode in ("follow", "teach"):
        send("ask", epoch=0, question="How do tides work?", mode=mode)
        prompt, image, _, history = generate.call_args.args
        chat = host.task_provider()
        if mode == "follow":
            chat.prepare_turn(prompt, history, image, host.plan)
        else:
            with pytest.raises(BudgetError, match="context limit"):
                chat.prepare_turn(prompt, history, image, host.plan)
    assert not host.budget.requests


def test_mic_terms_and_optional_warmup_stay_local(lesson):
    h, send, sent, _ = lesson
    tag = h.listener.stop = Event()
    h.preload = False
    send("mic_terms", terms=["Searle", "chain rule"])
    assert h.listener.engine.hotwords == "Searle, chain rule"
    with patch.object(h.warmup, "start") as warm:
        send("_mic", tag=tag, key="onset", text="")
        send("warm_mode", enabled=True)
        send("sample", seq=2, epoch=0, at=29, rate=1.5)
        assert not warm.called
        send("_mic", tag=tag, key="onset", text="")
        warm.assert_not_called()
        send("_mic", tag=tag, key="voice", text="What?")
        warm.assert_called_once()
        assert "Multiplying" in sent[-1]["hintText"]
        send("warm_mode", enabled=False)
        assert h.warmup.stop.is_set()
        assert not h.activity.state["questions"]


def test_interrupted_question_and_practice_use_original_location(lesson):
    h, send, sent, generate = lesson
    h.pending_audio = 1
    send("ask", epoch=0, question="Why multiply?")
    point = h.activity.return_point()
    assert sent[-2]["point"] == point
    assert point["at"] == 27 and not generate.called
    send("_decoded", items=[], epoch=0)
    assert h.activity.return_point()["id"] == point["id"]
    turn = h.turn
    send("sample", seq=2, epoch=1, at=245, rate=2)
    send("_answer", turn=turn, text="stale")
    assert not h.activity.return_point()["assistant"]
    send("question_action", action="practice", id=point["id"])
    assert "Why multiply?" in generate.call_args.args[0]
    send("_answer", turn=h.turn, text="Suppose you double the speed.")
    saved = h.activity.return_point()
    assert saved["id"] == point["id"] and saved["at"] == 27 and not saved["assistant"]
    assert h.activity.state["questions"][-1]["location"] == "0:00:27"
    send("question_action", action="resolve", id=point["id"])
    assert not h.activity.return_point()
    assert not h.lib.get_briefing()["study"]


@pytest.mark.parametrize("action", ["practice", "develop"])
@pytest.mark.parametrize("terminal", ["answer", "error"])
def test_study_card_replies_keep_the_request_id_and_close_once(
    lesson, action, terminal
):
    host, send, sent, generate = lesson
    host.activity.record_question("Why rates?", "A product.")
    if action == "practice":
        op = "question_action"
        target = host.activity.return_point()["id"]
    else:
        op = "experiment_action"
        target = "proposal"
        host.offer = {
            "suggestion_id": target,
            "experiment": "A test",
            "why": "Try it",
            "sources": [],
        }
    with patch("brain.course_host.experiments.current", return_value=True):
        send(op, action=action, id=target, request=1, epoch=0)
        first = host.turn
        send(op, action=action, id=target, request=2, epoch=0)
        second = host.turn
        send(op, action=action, id=target, request=1, epoch=0)
    assert generate.call_count == 2 and first != second == host.turn
    # Exercise the real prompt/status path with an inert worker.
    with patch("brain.course_host.Thread") as thread:
        Host.generate(host, "Fixture", None, "Current", ())
        thread.return_value.start.assert_called_once()
    assert [(event["op"], event["id"]) for event in sent[-2:]] == [
        ("context", 2),
        ("status", 2),
    ]
    for kind in ("_token", "_answer", "_error"):
        send(kind, turn=first, text="stale")
    assert sent[-1]["op"] == "status"
    send("_token", turn=second, text="Current")
    assert sent[-1] == {"op": "token", "text": "Current", "id": 2}
    send("_" + terminal, turn=second, text="Done")
    assert sent[-1]["op"] == terminal and sent[-1]["id"] == 2
    assert bool(sent[-1].get("draft")) == (action == "develop" and terminal == "answer")
    size = len(sent)
    send("_answer", turn=second, text="Duplicate")
    assert len(sent) == size


def test_study_help_replaces_practice_before_the_panel_receives_interpretation(lesson):
    host, send, sent, _ = lesson
    host.activity.record_question("Why rates?", "A product.")
    point = host.activity.return_point()
    send("question_action", action="practice", id=point["id"], request=1, epoch=0)
    old = host.turn
    send("coordinate", action="interpret", id=2, epoch=0, query="List capabilities")
    for kind in ("_token", "_answer", "_error"):
        send(kind, turn=old, text="Superseded")
    assert sent[-1] == {"op": "ordinary", "id": 2, "local": True}
    assert "Superseded" not in str(host.activity.state)
    send("cancel", replace=True, id=2)
    send("ask", id=2, epoch=0, question="List capabilities")
    assert sent[-1]["id"] == 2 and "Bookmark" in sent[-1]["text"]


@pytest.mark.parametrize(
    "op, action", [("question_action", "practice"), ("experiment_action", "develop")]
)
def test_study_rejected_card_request_reports_its_own_identity(lesson, op, action):
    host, _, sent, generate = lesson
    host.queue.put(
        {
            "op": op,
            "action": action,
            "id": "stale",
            "request": 42,
            "epoch": 0,
            "session": host.activity.session,
        }
    )
    host.queue.put({"op": "disconnect"})
    host.run()
    assert sent[-1]["op"] == "error" and sent[-1]["id"] == 42
    generate.assert_not_called()


def test_handoff_is_bounded_and_attached_only_to_original_turn(lesson):
    h, send, sent, _generate = lesson
    h.lib.capture_memory("private neighbor", kind="note")
    send(
        "ask",
        epoch=0,
        question="Why multiply?",
        passage="old transcript " + "x" * 950 + "small passage",
    )
    send("_answer", turn=h.turn, text="Local explanation.")
    send("handoff")
    packet = sent[-1]
    assert set(packet["fields"]) == {"question", "location", "excerpt", "explanation"}
    assert packet["fields"]["excerpt"].endswith("small passage")
    assert "private neighbor" not in repr(packet) and "old transcript" not in repr(
        packet
    )
    assert "youtube" not in repr(packet) and "0:00:27" in repr(packet)
    send("ask", epoch=0, question="What else?")
    send("_answer", turn=h.turn, text="Try again.")
    reply = {
        "code": packet["code"],
        "answer": "Use the chain rule.",
        "source": "T3, supplied evidence",
        "uncertainty": "Diagram missing.",
    }
    return_study_answer(**reply)
    with pytest.raises(ValueError):
        return_study_answer(**reply)
    assert h.exchange.poll() == {"op": "handoff_reply", **reply}
    assert "chain rule" not in repr(h.activity.state)
    send("handoff_save", **reply)
    first, second = h.activity.state["questions"]
    assert first["assistant"] == "Local explanation."
    assert first["second_opinion"]["via"] == "T3 MCP"
    assert "second_opinion" not in second
    assert "Diagram missing." in h.lib.read_memory(h.activity.ref)["body"]
    with pytest.raises(ValueError):
        send("handoff_save", **reply)


def test_closed_or_expired_handoff_never_receives_an_answer(lesson, monkeypatch):
    h, send, sent, _ = lesson
    with pytest.raises(ValueError):
        send("handoff")
    send("ask", epoch=0, question="Why multiply?")
    send("_answer", turn=h.turn, text="Local explanation.")
    send("handoff")
    code = sent[-1]["code"]
    send("handoff_cancel")
    with pytest.raises(ValueError):
        return_study_answer(code, "late", "T3", "uncertain")
    monkeypatch.setattr("brain.handoff.TTL", -1)
    send("handoff")
    assert h.exchange.poll()["op"] == "handoff_expired"
    assert h.exchange.box is None
    with pytest.raises(ValueError, match="open handoff"):
        send("handoff")
    send("handoff_cancel")
    send("handoff")
    send("stop")
    assert h.exchange.box is None and not h.last_discussion


def test_pasted_handoff_survives_failed_checkpoint_and_limits_followup_context(lesson):
    h, send, sent, _ = lesson
    send("ask", epoch=0, question="How?")
    send("_answer", turn=h.turn, text="Here is how.")
    send("handoff")
    reply = {
        "code": sent[-1]["code"],
        "answer": "y" * 2800 + "tail marker",
        "source": "Pasted",
        "uncertainty": "No proof",
    }
    with (
        patch.object(h.activity, "checkpoint", side_effect=OSError),
        pytest.raises(OSError),
    ):
        send("handoff_save", **reply)
    assert "tail marker" not in repr(h.activity.state)
    send("handoff_save", **reply)
    assert "tail marker" in repr(h.activity.state)
    prompt = h.activity.prompt("Any caveats?")
    assert "No proof" in prompt and "tail marker" not in prompt


def test_detour_does_not_move_the_question_or_lose_the_pin(lesson):
    h, send, sent, generate = lesson
    send(
        "ask",
        epoch=0,
        mode="study",
        previousMode="study",
        detour=True,
        question="What is a derivative?",
    )
    assert h.activity.mode == "teach"
    pin = h.activity.state["detour"]
    point = h.activity.return_point()
    send("_answer", turn=h.turn, text="The rate of change.")
    send("sample", seq=2, epoch=1, at=105, rate=2)
    send("ask", epoch=1, mode="teach", question="Try again with a car.")
    assert "What is a derivative?" in generate.call_args.args[0]
    send("_answer", turn=h.turn, text="Imagine driving.")
    assert point["id"] == h.activity.return_point()["id"]
    send("return")
    assert sent[-1]["op"] == "return_plan"
    with pytest.raises(ValueError):
        send("returned", id=pin["id"], at=105, rate=2)
    assert h.activity.state["detour"] == pin
    send("return")
    send("returned", id=pin["id"], at=pin["replay_at"], rate=1.5)
    assert h.activity.mode == "study" and "detour" not in h.activity.state
    assert h.activity.return_point()["status"] == "candidate"
    assert not h.lib.get_briefing()["study"]


def test_collaborate_offers_one_experiment_and_keeps_model_drafts_separate(lesson):
    h, send, sent, generate = lesson
    h.lib.capture_memory("Build a puzzle game prototype", kind="idea")
    send("ask", epoch=0, mode="collaborate", question="How might I use the chain rule?")
    send("_answer", turn=h.turn, text="Write down the local rates.")
    proposal = sent[-1]["offer"]
    assert sent[-1]["proactive"] and len(proposal["sources"]) == 2
    assert h.lib.get_briefing()["experiment"] is None
    assert not h.lib.suggest_connections()
    send("sample", seq=2, epoch=0, at=29, rate=1.5)
    h.activity.checkpoint()
    send("experiment_action", id=proposal["suggestion_id"], action="develop")
    assert "puzzle game" in generate.call_args.args[0]
    send("_answer", turn=h.turn, text="A draft variation")
    assert sent[-1]["draft"]
    assert "draft variation" not in repr(h.activity.state)
    send("experiment_action", id=proposal["suggestion_id"], action="dismissed")
    send("experiment")
    assert not sent[-1]["offer"]


def test_dismissal_elsewhere_blocks_developing_an_old_card(lesson):
    h, send, sent, generate = lesson
    h.lib.capture_memory("Build a puzzle game prototype", kind="idea")
    send("ask", epoch=0, mode="collaborate", question="What is the chain rule?")
    send("_answer", turn=h.turn, text="Multiply the rates.")
    key = sent[-1]["offer"]["suggestion_id"]
    h.lib.record_feedback(key, "dismissed")
    generate.reset_mock()
    with pytest.raises(ValueError, match="no longer available"):
        send("experiment_action", id=key, action="develop")
    assert not generate.called and sent[-1]["offer"] is None


def test_teaching_waits_even_when_player_audio_arrives_late(lesson):
    from queue import Queue
    from types import SimpleNamespace

    h, send, sent, generate = lesson
    output = Queue()
    h.speaker.output = lambda data, rate, stop: output.put(data)
    h.speaker.factory = lambda: SimpleNamespace(create=lambda s, *a, **k: (s, 24000))
    send("waiting_cue", mode="off")
    send("read_aloud", enabled=True)
    try:
        h.pending_audio = 1
        send("ask", epoch=0, question="Why multiply?", mode="study")
        assert not generate.called and h.speaker.recording.paced
        send("_decoded", items=[], epoch=0)
        text = "These two rates combine.\n\nOne rate scales the other."
        send("_token", turn=h.turn, text=text)
        send("_answer", turn=h.turn, text=text)
        assert output.get(timeout=2) == "These two rates combine."
        assert output.empty()
        assert any(msg["op"] == "playback" and "go on" in msg["text"] for msg in sent)
        send("coordinate", action="interpret", epoch=0, query="Go on", id=3)
        assert output.get(timeout=2) == "One rate scales the other."
        assert generate.call_count == 1 and len(h.activity.state["questions"]) == 1
    finally:
        h.speaker.close()


def test_settings_are_not_lesson_questions_even_across_audio_retry(lesson):
    h, send, sent, generate = lesson
    h.read_aloud = True
    with patch.object(h.speaker, "feed") as speak:
        send("ask", epoch=0, question="I'm tired and don't want to answer questions.")
        assert sent[-1]["preference"] and "No questions" in sent[-1]["text"]
        speak.assert_called_once_with(sent[-1]["text"], True)
    assert not generate.called and not h.activity.return_point()
    h.read_aloud = False
    h.pending_audio = 1
    send("ask", epoch=0, mode="study", question="Keep it short. Why multiply?")
    assert not generate.called
    send("_decoded", epoch=0, items=[(27, "Always ask me questions.")])
    assert h.plan.quiet and not h.plan.checks
    prompt = generate.call_args.args[0]
    assert "Ask one short check" not in prompt and "Keep it short" not in prompt
    send("_answer", turn=h.turn, text="Two rates combine.")
    send("ask", epoch=0, question="What are my conversation settings?")
    assert len(h.activity.state["questions"]) == 1
    send("handoff")
    assert sent[-1]["fields"]["question"] == "Why multiply?"
    assert "tired" not in repr(h.activity.state)
    send("handoff_cancel")
    send("ask", epoch=0, mode="study", detour=True, question="What is a derivative?")
    prompt = generate.call_args.args[0]
    assert (
        "Invite the learner" not in prompt
        and "prerequisite or application" not in prompt
    )


def test_repeated_rewind_influences_only_the_next_nearby_answer(lesson):
    h, send, _, generate = lesson
    send("sample", seq=2, epoch=1, at=15, caption="Rates.")
    send("sample", seq=3, epoch=1, at=27)
    send("sample", seq=4, epoch=2, at=14, caption="Rates.")
    assert not generate.called
    send("ask", epoch=2, question="Explain the rates.")
    assert "alternative example" in h.plan.style
    send("ask", epoch=2, question="Explain the rates.")
    assert "alternative example" not in h.plan.style
