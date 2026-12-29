"""Custom wake recognition with deterministic input and no microphone."""

from concurrent.futures import Future
from threading import Event
from unittest.mock import Mock

import pytest

from brain import voice

SPEECH = b"A" * 640
QUIET = bytes(640)


@pytest.fixture
def gate(tmp_path, monkeypatch):
    import webrtcvad

    monkeypatch.setattr(voice, "ROOT", tmp_path)
    monkeypatch.setattr(webrtcvad.Vad, "is_speech", lambda self, b, rate: bool(b[0]))
    monkeypatch.setattr(voice, "likely_speech", lambda frames: True)
    return voice.wake_detector("Athena")


def test_validated_phrase_only_and_safe_default(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "ROOT", tmp_path)
    assert voice.configured_wake() == "Hey Jarvis"
    voice.save_wake("Luna")
    for bad in (None, {}, "", "  ", "ab", "a b c d e", "x" * 33, "Yes!", "Luna\n"):
        with pytest.raises(ValueError):
            voice.save_wake(bad)
        assert voice.configured_wake() == "Luna"
    assert voice.save_wake("hey   JARVIS") == "Hey Jarvis"
    (tmp_path / "audio.json").write_text('{"wake": "!"}')
    assert voice.configured_wake() == "Hey Jarvis"


@pytest.mark.parametrize("mode", ["wake", "conversation"])
def test_only_the_question_is_published_after_the_address(gate, mode):
    listener = voice.Listener(pytest.fail)
    listener.pause = "Quick"
    listener.engine.words = Mock(
        side_effect=[
            "I know Athena.",
            "Athena, yes!",
            "Hey ATHENA.",
            "What is gravity?",
        ]
    )
    sent = []

    def blocks():
        for at in (1, 2, 3):
            yield from [voice._CapturedBlock(SPEECH, at)] * 12
            yield from [voice._CapturedBlock(QUIET, at + 0.6)] * 21
            gate.pending.result(timeout=2)
            yield voice._CapturedBlock(QUIET, at + 0.8)
        yield from [SPEECH] * 16
        yield from [QUIET] * 30

    listener.consume(
        mode,
        blocks(),
        lambda *args: sent.append((args, listener.onset_at)),
        gate,
        Event(),
    )
    assert [at for (key, *_), at in sent if key == "onset"] == [3]
    assert [args[1] for args, _ in sent if args[0] == "voice"] == ["What is gravity?"]
    assert sent[-1][0] == ("ready", "follow" if mode == "conversation" else "wake")


def test_long_or_damaged_input_never_reaches_recognition(gate):
    decode = Mock()
    lost = voice._CapturedBlock(SPEECH, voice._UNKNOWN_START)
    for block in [SPEECH] * 350 + [QUIET] * 40 + [SPEECH] * 8 + [lost] + [QUIET] * 30:
        assert gate.push(voice._CapturedBlock(block), decode) is None
        assert len(gate.endpoint.frames) < 180
    decode.assert_not_called()


@pytest.mark.parametrize("interruption", ["reset", "lost", "stale", "started talking"])
def test_late_address_cannot_arm_a_new_recording(gate, interruption):
    future = Future()
    decode = Mock(return_value=future)
    for block in [SPEECH] * 10 + [QUIET] * 21:
        gate.push(voice._CapturedBlock(block, 1), decode)
    decode.assert_called_once()
    if interruption == "reset":
        gate.reset()
    elif interruption == "lost":
        gate.push(voice._CapturedBlock(QUIET, voice._UNKNOWN_START), decode)
    elif interruption == "started talking":
        gate.push(voice._CapturedBlock(SPEECH, 1.5), decode)
    future.set_result("Athena!")
    assert (
        gate.push(
            voice._CapturedBlock(QUIET, 6 if interruption == "stale" else 2), decode
        )
        is None
    )


def test_custom_phrase_is_an_entire_utterance(gate):
    assert gate.matches("Athena!")
    assert gate.matches("Hey, Athena.")
    assert not gate.matches("Athena 2")
    phrase = voice.PhraseGate("Blue Moon")
    assert phrase.matches("blue moon.")
    assert not phrase.matches("Moon")
    assert not phrase.matches("Hey blue moon")
