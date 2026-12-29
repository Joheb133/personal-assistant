"""Custom wake recognition with deterministic input and no microphone."""

from concurrent.futures import Future
from threading import Event
from unittest.mock import Mock

import pytest

from brain import athena_wake, voice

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
    future.set_result(True)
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


@pytest.mark.parametrize("mode", ["wake", "conversation"])
@pytest.mark.parametrize("heard", ["Asina", "Hey Asina"])
def test_acoustic_recovery_cues_only_a_new_question(gate, mode, heard):
    gate.verifier = Mock(return_value=True)
    listener = voice.Listener(pytest.fail)
    listener.pause = "Quick"
    listener.engine.words = Mock(side_effect=[heard, "What is gravity?"])
    sent = []

    def blocks():
        yield from [SPEECH] * 16
        yield from [QUIET] * 21
        assert gate.pending.result(timeout=2) is True
        yield QUIET
        assert sent == [("ready", mode), ("onset",)]
        yield from [SPEECH] * 16
        yield from [QUIET] * 30

    listener.consume(mode, blocks(), lambda *args: sent.append(args), gate, Event())
    gate.verifier.assert_called_once_with(
        SPEECH * 16 + QUIET * 21, heard.startswith("Hey")
    )
    assert [args[1] for args in sent if args[0] == "voice"] == ["What is gravity?"]
    assert sent[-1] == ("ready", "follow" if mode == "conversation" else "wake")


def test_no_aliases_or_acoustic_override_for_extra_words(gate):
    pcm = SPEECH * 16
    assert not gate.matches_clip(pcm, "Asina")
    gate.verifier = Mock(return_value=True)
    for words in (
        "",
        "Yes",
        "Confirm",
        "Athena yes",
        "I said Athena",
        "Hey Athena pause",
        "Athena 2",
        "Hey Tina",
        "Atina",
        "Hey Accina",
        "Athens",
    ):
        assert not gate.matches_clip(pcm, words)
    gate.verifier.assert_not_called()


def test_optional_model_failure_keeps_exact_matching(gate):
    gate.verifier = Mock(side_effect=RuntimeError)
    assert not gate.matches_clip(SPEECH * 16, "Asina")
    assert gate.verifier is None
    assert gate.matches_clip(SPEECH * 16, "Hey Athena!")


def test_missing_or_unreadable_graph_does_not_disable_waking(gate, monkeypatch):
    load = Mock(side_effect=RuntimeError)
    monkeypatch.setattr(athena_wake, "Verifier", load)
    assert voice.wake_detector("Athena", experimental=True).verifier is None
    load.assert_not_called()
    for model in ("melspectrogram.onnx", "embedding_model.onnx"):
        (voice.ROOT / model).touch()
    detector = voice.wake_detector("Athena", experimental=True)
    load.assert_called_once_with(voice.ROOT)
    assert detector.matches_clip(SPEECH * 16, "Athena")
    assert not detector.matches_clip(SPEECH * 16, "Asina")


def test_rejected_sound_can_never_be_recovered_by_spelling_alone(gate):
    gate.verifier = Mock(return_value=False)
    assert not gate.matches_clip(SPEECH * 16, "Hey Asina")
    assert gate.matches_clip(SPEECH * 16, "Hey Athena")
    gate.verifier.assert_called_once_with(SPEECH * 16, True)


def test_only_athena_uses_the_extra_check_and_explicit_hey_is_required(
    gate, monkeypatch
):
    load = Mock(return_value=Mock(return_value=True))
    monkeypatch.setattr(athena_wake, "load", load)
    assert voice.wake_detector("Athena").verifier is None
    assert voice.wake_detector("Luna", experimental=True).verifier is None
    assert voice.wake_detector("Blue Moon", experimental=True).verifier is None
    load.assert_not_called()
    explicit = voice.wake_detector("HEY Athena", experimental=True)
    assert not explicit.matches_clip(SPEECH * 16, "Athena")
    assert not explicit.matches_clip(SPEECH * 16, "Asina")
    assert explicit.matches_clip(SPEECH * 16, "Hey Asina")
    load.return_value.assert_called_once_with(SPEECH * 16, True)


def test_classifier_requires_the_correct_form_and_a_strong_score(monkeypatch):
    import numpy as np

    features = Mock()
    monkeypatch.setattr(athena_wake, "Features", lambda root: features)
    verifier = athena_wake.Verifier(None)
    assert verifier.weights.shape == (2, 7 * 96 + 1)
    features.return_value = None
    assert not verifier(QUIET, False)
    features.return_value = np.ones((7, 96))
    verifier.weights.fill(0)
    verifier.weights[0, -1] = 0.89
    verifier.weights[1, 0] = 0.91
    assert not verifier(SPEECH, False)
    assert verifier(SPEECH, True)


@pytest.mark.parametrize(
    "pcm", [QUIET * 25, SPEECH * 180, SPEECH * 80, SPEECH * 20 + b"x"]
)
def test_reject_invalid_or_sustained_audio_before_feature_extraction(pcm):
    features = object.__new__(athena_wake.Features)
    assert features(pcm) is None


@pytest.mark.parametrize("pcm", [b"", SPEECH * 180, SPEECH * 20 + b"x"])
def test_invalid_clip_rejected_even_with_a_matching_transcript(gate, pcm):
    assert not gate.matches_clip(pcm, "Athena")
