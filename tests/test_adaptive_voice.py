"""Exercise the local voice boundary with no network or physical devices."""

import json
from queue import Queue
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from brain.voice import Listener, Speaker


@pytest.fixture()
def audio():
    rendered, output, errors = [], Queue(), []

    def create(text, *args, **kwargs):
        rendered.append(text)
        return text, 24000

    def play(text, rate, stop):
        output.put((text, stop))
        if text.startswith("Blocked"):
            stop.wait(3)

    speaker = Speaker(errors.append, play, lambda: SimpleNamespace(create=create))
    try:
        yield speaker, rendered, lambda: output.get(timeout=3)
    finally:
        speaker.close()
        assert not errors


def context(speaker):
    return json.loads(speaker.playback_context().splitlines()[1])


def test_suspension_retains_incoming_phrases_and_keeps_side_answer_separate(audio):
    speaker, _, next_clip = audio
    speaker.begin_reply("How do caches work?")
    speaker.feed("First. Blocked second. Not yet spoken. Fin")
    assert next_clip()[0] == "First."
    text, playing = next_clip()
    assert text == "Blocked second."
    assert speaker.suspend() and playing.is_set()
    speaker.feed("al.", True)
    speaker.aside("Blocked aside. Obsolete.")
    _, aside = next_clip()
    speaker.aside("Short **answer**.")
    assert aside.is_set() and next_clip()[0] == "Short answer."
    assert context(speaker) == {
        "question": "How do caches work?",
        "fully_played_phrases": 1,
        "generated_phrases": 4,
        "last_played": "First.",
        "still_generating": False,
    }
    assert speaker.resume_suspended()
    assert next_clip()[0] == "Blocked second."
    assert speaker.reply.pieces[-1] == "Final."
    assert not speaker.resume_suspended()


def test_suspension_before_first_token_and_empty_transcript(audio):
    speaker, _, next_clip = audio
    speaker.begin_reply("New question")
    assert speaker.suspend()
    assert speaker.suspend()
    speaker.feed("Partial")
    assert context(speaker)["question"] == "New question"
    assert context(speaker)["still_generating"]
    assert "Partial" not in speaker.playback_context()
    assert speaker.resume_suspended()
    speaker.feed(" answer.", True)
    assert next_clip()[0] == "Partial answer."
    speaker.close()
    assert not speaker.playback_context()


def test_manual_pause_muted_and_cancelled_answers_do_not_auto_play(audio):
    speaker, _, next_clip = audio
    speaker.begin_reply("Muted")
    speaker.feed("Unspoken.", True, silent=True)
    assert not speaker.suspend()
    assert not speaker.resume_suspended()
    speaker.replay("pause")
    assert not speaker.suspend()
    speaker.aside("Blocked aside.")
    text, stop = next_clip()
    assert text == "Blocked aside."
    speaker.suspend()
    assert stop.is_set() and not speaker.resume_suspended()
    speaker.cancel()
    speaker.begin_reply("Active")
    assert speaker.suspend()
    speaker.cancel()
    assert not speaker.resume_suspended()


def test_read_aloud_caches_fixed_presence_reply_for_both_speech_paths(audio):
    speaker, rendered, next_clip = audio
    speaker.warm()
    speaker.feed("Ready.", True)
    assert next_clip()[0] == "Ready."
    assert rendered == ["Yes, I'm here.", "Ready."]
    speaker.cancel()
    speaker.feed("Yes, I'm here.", True)
    assert next_clip()[0] == "Yes, I'm here."
    speaker.aside("Yes, I'm here.")
    assert next_clip()[0] == "Yes, I'm here."
    assert rendered.count("Yes, I'm here.") == 1


@pytest.mark.parametrize(
    "setting,text,blocks",
    [
        ("Quick", "Can you hear me?", 21),
        ("Natural", "Can you hear me?", 26),
        ("Natural", "Resume speech.", 26),
        ("Natural", "What does KV stand for?", 35),
        ("Natural", "How does attention work?", 35),
        ("Natural", "Do you think we should?", 45),
        ("Natural", "How does attention work, and...", 80),
        ("Relaxed", "Can you hear me?", 80),
        ("Relaxed", "I was thinking about the", 115),
    ],
)
def test_confirmed_utterance_timing(setting, text, blocks):
    listener = Listener(None)
    listener.pause = setting
    events, decoded = [], Event()
    quiet = 0

    def decode(result, pcm, stop):
        result.set_result(text)
        decoded.set()

    def stream():
        nonlocal quiet
        yield from [b"A" * 640] * 12
        for quiet in range(1, 120):
            yield bytes(640)
            if quiet == 9:
                assert decoded.wait(2)

    listener._decode = decode
    with patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])):
        listener.consume(
            "once", stream(), lambda *args: events.append(args), None, Event()
        )
    assert events[-1] == ("voice", text)
    assert quiet == blocks


def test_resuming_speech_invalidates_early_deadline_and_words():
    listener = Listener(None)
    decoded, events = Event(), []

    def decode(result, pcm, stop):
        result.set_result(
            "Can you hear me?" if b"B" not in pcm else "Can you hear me when..."
        )
        decoded.set()

    def stream():
        yield from [b"A" * 640] * 12
        yield from [bytes(640)] * 25
        assert decoded.wait(2)
        decoded.clear()
        yield from [b"B" * 640] * 12
        yield from [bytes(640)] * 10
        assert decoded.wait(2)
        yield from [bytes(640)] * 60
        assert events[-1] == ("onset",)
        yield from [bytes(640)] * 10

    listener._decode = decode
    with patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])):
        listener.consume(
            "once", stream(), lambda *args: events.append(args), None, Event()
        )
    assert events[-1] == ("voice", "Can you hear me when...")


@pytest.mark.parametrize("mode", ["wake", "chat", "conversation"])
def test_confirmed_but_empty_speech_releases_suspension(mode):
    listener = Listener(None)
    listener.engine.words = Mock(return_value="")
    detector = Mock()
    detector.predict.return_value = {"wake": 1.0}
    events = []
    with (
        patch("brain.voice.likely_speech", return_value=True),
        patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])),
    ):
        listener.consume(
            mode,
            [b"A" * 640] * 24 + [bytes(640)] * 45,
            lambda *args: events.append(args),
            detector,
            Event(),
        )
    assert events == [
        ("ready", mode),
        ("onset",),
        ("decoding",),
        ("empty",),
        ("ready", mode),
    ]


def test_silent_wake_releases_suspension_once():
    listener = Listener(None)
    detector = Mock()
    detector.predict.return_value = {"wake": 1.0}
    events = []
    with patch("webrtcvad.Vad.is_speech", return_value=False):
        listener.consume(
            "wake",
            [bytes(640)] * 504,
            lambda *args: events.append(args),
            detector,
            Event(),
        )
    assert events == [("ready", "wake"), ("onset",), ("empty",), ("ready", "wake")]


def test_false_followup_does_not_close_or_extend_warm_window():
    listener = Listener(None)
    listener.engine.words = Mock(side_effect=["Question", ""])
    detector = Mock()
    detector.predict.side_effect = lambda _: {"wake": detector.predict.call_count == 1}
    events = []
    turn = [b"A" * 640] * 16 + [bytes(640)] * 45
    with (
        patch("brain.voice.FOLLOW_SECONDS", 2),
        patch("brain.voice.likely_speech", return_value=True),
        patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])),
    ):
        listener.consume(
            "conversation",
            [bytes(640)] * 4 + turn * 2 + [bytes(640)] * 39,
            lambda *args: events.append(args),
            detector,
            Event(),
        )
    assert events[-3:] == [("empty",), ("ready", "follow"), ("ready", "conversation")]
