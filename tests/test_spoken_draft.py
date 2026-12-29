"""Accelerated 20 ms frames, a local decoder double and disposable audio only."""

import sys
import time
from itertools import chain
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain import voice
from brain.spoken_draft import HOLD_SECONDS, QUESTION_CHARS, RECOVERY_CHARS, SpokenDraft

SILENCE = bytes(640)
PRESS = (
    "How does a language model use input text? The hardware is shared. "
    "I used to think the model changed. Imagine ink passing through a press. "
    "For the next print to look different"
)
ENDING = "would the press itself have to change, or could the input explain it?"


def clip(letter, frames=12, quiet=90):
    return [letter.encode() * 640] * frames + [SILENCE] * quiet


@pytest.fixture
def listener(monkeypatch):
    monkeypatch.setattr("webrtcvad.Vad.is_speech", lambda _, b, rate: bool(b[0]))
    monkeypatch.setattr(voice, "likely_speech", lambda frames: b"!" * 640 not in frames)
    return voice.Listener(None)


def capture(listener, stream, transcripts, mode="chat"):
    events = []
    detector = Mock()
    detector.predict.side_effect = lambda _: {"wake": detector.predict.call_count == 1}
    listener.engine.words = Mock(side_effect=transcripts)

    def send(key, value=""):
        events.append((key, listener.onset_at if key == "onset" else value))

    listener.consume(mode, stream, send, detector, Event())
    return events


def submissions(events):
    return [text for key, text in events if key == "voice"]


@pytest.mark.parametrize("opening", ["My answer is.", "My reasoning is that…"])
def test_pause_after_a_spoken_practice_lead_in(listener, opening):
    explanation = "I need the distance covered in one second."
    events = capture(listener, clip("A", quiet=600) + clip("B"), [opening, explanation])
    assert submissions(events) == [opening + " " + explanation]
    assert sum(key == "onset" for key, _ in events) == 1


@pytest.mark.parametrize("seconds", [2, 5, 12])
@pytest.mark.parametrize("punctuation", ["", ".", "?"])
@pytest.mark.parametrize("mode", ["wake", "chat", "conversation"])
def test_thought_keeps_first_onset_past_a_pause(listener, seconds, punctuation, mode):
    frames = ([] if mode == "chat" else clip("W", 4, 0)) + clip("A", quiet=seconds * 50)
    frames[0] = voice._CapturedBlock(frames[0], 10.25)
    opening = PRESS + punctuation
    events = capture(listener, frames + clip("B"), [opening, ENDING], mode)
    assert [v for k, v in events if k == "onset"] == [10.25]
    assert submissions(events) == [opening + " " + ENDING]
    assert ("holding", "") in events and ("resumed", "") in events
    assert "ack" not in dict(events)


@pytest.mark.parametrize("mode", ["once", "chat"])
def test_continuous_speech_carries_words_and_reconciles_only_overlapping_pcm(
    listener, mode
):
    # The first word of the question spans a forced split. The renewed
    # "the the" is deliberate and must survive the join.
    prefix = "A thought about the the shape of the"
    events = capture(
        listener,
        chain(clip("A", 3000, 0), clip("B", 52)),
        [prefix, "of the output. Why does it change?"],
        mode,
    )
    assert submissions(events) == [prefix + " output. Why does it change?"]
    assert sum(k == "onset" for k, _ in events) == 1
    first, second = [c.args[0] for c in listener.engine.words.call_args_list]
    assert first == b"A" * (640 * 3000)
    assert second.startswith(first[-24 * 640 :] + b"B" * (640 * 52))


def test_forced_cut_does_not_invent_a_turn_or_require_another_word(listener):
    events = capture(listener, clip("A", 3000, 0), ["A whole sentence."])
    assert not submissions(events)
    events = capture(listener, clip("A", 3000), ["A whole sentence."])
    assert submissions(events) == ["A whole sentence."]
    assert listener.engine.words.call_count == 1


def test_false_start_after_hard_cut_and_word_search(listener):
    parts = ["I thought that", "that it was the press. No, I mean—", "the ink changes."]
    events = capture(
        listener, clip("A", 3000, 0) + clip("B", quiet=250) + clip("C"), parts
    )
    assert submissions(events) == [
        "I thought that it was the press. No, I mean— the ink changes."
    ]


@pytest.mark.parametrize(
    "question",
    [
        "Why?",
        "Yes.",
        "When did this happen?",
        "What would make the shape of the output change over time",
    ],
)
def test_complete_requests_do_not_pay_for_a_hold(listener, question):
    events = capture(listener, clip("A", quiet=45), [question])
    assert submissions(events) == [question]
    assert "holding" not in dict(events)


def test_uncertainty_expires_but_resuming_cancels_the_tentative_decision(listener):
    opening = "I want to learn how AI reads prompts."
    assert not submissions(capture(listener, clip("A", quiet=55), [opening]))
    assert submissions(capture(listener, clip("A"), [opening])) == [opening]
    events = capture(
        listener, clip("A", quiet=55) + clip("B"), [opening, "I mean tokens."]
    )
    assert submissions(events) == [opening + " I mean tokens."]


def test_explicit_control_quotes_presence_and_acknowledgement_interrupt(listener):
    draft = "Save this as a task."
    quoted = 'They said "send this draft".'
    events = capture(
        listener,
        clip("A", quiet=140)
        + clip("B")
        + clip("!")
        + clip("C")
        + clip("D", quiet=150)
        + clip("E"),
        [
            "Let me think out loud.",
            draft,
            quoted,
            "Are you still there?",
            "I'm done, go ahead.",
        ],
    )
    assert submissions(events) == [draft + " " + quoted]
    assert [v for k, v in events if k == "ack"] == ["Take your time."]
    assert sum(k == "resumed" for k, _ in events) == 4
    assert sum(k == "onset" for k, _ in events) == 1


def test_cue_is_cancelled_before_it_starts_and_an_echo_cannot_release_a_hold(listener):
    def stream():
        yield from clip("A", quiet=50)
        yield from clip("B")
        listener.playing.set()
        yield from clip("C")
        listener.playing.clear()
        yield from clip("D")

    events = capture(
        listener,
        stream(),
        ["Give me a moment.", "Yes.", "Send it.", "Discard that draft."],
    )
    assert not submissions(events)
    assert "ack" not in dict(events)
    assert ("discarded", "") in events


@pytest.mark.parametrize(
    "stop",
    [
        "Stop listening.",
        "Privacy pause.",
        "Microphone off.",
        "Hey Athena, stop listening.",
        "Athena, privacy pause.",
    ],
)
def test_stops_override_a_hold_without_submitting_speech(listener, stop):
    events = capture(listener, clip("A") + clip("B"), ["Save this as a", stop])
    assert submissions(events) == [stop]


def test_timeout_limits_and_deliberate_early_release(listener):
    words = "For the shape of the output to change over time."
    events = capture(
        listener, clip("A", quiet=(HOLD_SECONDS + 2) * 50) + clip("B"), [words]
    )
    assert events[-1] == ("parked", words)
    assert not submissions(events)
    assert submissions(
        capture(listener, clip("A") + clip("B"), [words, "Send the draft."])
    ) == [words]
    full = "x" * QUESTION_CHARS + " trailing request"
    assert capture(listener, clip("A"), [full])[-1] == ("parked", full)
    assert SpokenDraft().accept("x" * (RECOVERY_CHARS + 1))[0] == "failed"


def test_gap_or_unrecognised_correction_cannot_release_a_prefix(listener):
    events = capture(listener, clip("A") + clip("B"), ["Save this as a", ""])
    assert events[-1][0] == "failed" and not submissions(events)
    events = capture(
        listener,
        clip("A") + [voice._CapturedBlock(SILENCE, -float("inf"))] + clip("B"),
        ["Save this as a"],
    )
    assert events[-1][0] == "failed" and not submissions(events)


def test_device_stays_open_while_a_slow_final_decode_overlaps_the_next_segment(
    listener, monkeypatch, tmp_path
):
    import sounddevice as sd

    monkeypatch.setattr(voice, "ROOT", tmp_path)
    monkeypatch.setitem(
        sys.modules, "faster_whisper.vad", SimpleNamespace(get_vad_model=Mock())
    )
    listener.engine.prepare = Mock()
    stop, resumed, decoding = Event(), Event(), Event()
    events, audio = [], []

    def words(pcm):
        audio.append(pcm)
        if b"A" in pcm:
            decoding.set()
            assert resumed.wait(3)
            return "A complete sentence."
        return "Here is the rest."

    def emit(tag, key, text):
        events.append((key, text))
        if key == "resumed":
            resumed.set()
        if key == "voice":
            stop.set()

    class Device:
        def __init__(self, *, callback, **kwargs):
            self.callback = callback

        def __enter__(self):
            self.writer = Thread(target=self.produce, daemon=True)
            self.writer.start()
            return self

        def __exit__(self, *_):
            stop.set()
            self.writer.join(3)

        def produce(self):
            for block in clip("A", quiet=50) + clip("B", frames=60):
                if stop.is_set():
                    break
                self.callback(block, 320, None, None)
                time.sleep(0.002)

    monkeypatch.setattr(sd, "RawInputStream", Device)
    listener.engine.words = words
    listener.emit = emit
    listener._run("chat", stop)
    assert decoding.is_set() and resumed.is_set()
    assert submissions(events) == ["A complete sentence. Here is the rest."]
    assert len(audio) == 2 and audio[0].count(b"A") == 12 * 640
    assert audio[1].count(b"B") == 60 * 640
    assert b"A" not in audio[1]
