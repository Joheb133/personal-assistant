"""No model downloads, audio devices or real recognition in these tests."""

import hashlib
from io import BytesIO
from unittest.mock import Mock, patch

import pytest

from brain import speech_models
from brain.course_audio import Transcriber
from brain.speech_models import MicrophoneTranscriber

PCM = b"\xff\x07" * 6400


def test_model_install_checks_bytes_before_replacing_existing_weights(tmp_path):
    target = tmp_path / "weights"
    target.write_bytes(b"old")
    expected = hashlib.sha256(b"good").hexdigest()
    for data in (b"bad!", b"too many"):
        with (
            patch.object(speech_models, "urlopen", return_value=BytesIO(data)),
            pytest.raises(ValueError),
        ):
            speech_models._install(target, "example", 4, expected)
        assert target.read_bytes() == b"old"
    with patch.object(
        speech_models, "urlopen", return_value=BytesIO(b"good")
    ) as download:
        speech_models._install(target, "example", 4, expected)
        speech_models._install(target, "example", 4, expected)
        download.assert_called_once()
    assert target.read_bytes() == b"good" and list(tmp_path.iterdir()) == [target]


def test_microphone_uses_parakeet_only_for_unhinted_speech():
    model = Mock()
    model.recognize.return_value = " Did you mean siren? "
    engine = MicrophoneTranscriber()
    with (
        patch.object(speech_models, "load_parakeet", return_value=model) as load,
        patch.object(Transcriber, "words", return_value="hinted") as whisper,
    ):
        assert engine.words(bytes(13000)) == ""
        assert engine.words(PCM[:40]) == ""
        load.assert_not_called()
        assert engine.words(PCM) == "Did you mean siren?"
        samples = model.recognize.call_args.args[0]
        assert len(samples) == 6400 and samples.dtype.name == "float32"
        model.recognize.return_value = ""
        assert engine.words(PCM) == ""
        whisper.assert_not_called()
        engine.hotwords = "John Searle"
        assert engine.words(PCM) == "hinted"
        engine.hotwords = None
        engine.prefer_whisper = True
        assert engine.words(PCM) == "hinted"
        assert whisper.call_count == 2
        load.assert_called_once()


@pytest.mark.parametrize("fails_to_load", [True, False])
def test_local_fallback_retries_same_audio_once_and_stays_local(fails_to_load):
    engine = MicrophoneTranscriber()
    with (
        patch.object(speech_models, "load_parakeet") as load,
        patch.object(Transcriber, "words", return_value="Whisper") as whisper,
    ):
        if fails_to_load:
            load.side_effect = FileNotFoundError
        else:
            load.return_value.recognize.side_effect = RuntimeError
        for _ in range(2):
            assert engine.words(PCM) == "Whisper"
            whisper.assert_called_with(PCM)
        assert engine.failed and whisper.call_count == 2
        load.assert_called_once()


def test_extra_lead_in_keeps_quiet_initial_consonants():
    from brain.voice import Endpoint

    gate = Endpoint()
    gate.vad = Mock()
    gate.vad.is_speech.side_effect = [False] * 30 + [True] * 4
    for i in range(34):
        gate.push(bytes([i]) * 640)
    assert len(gate.frames) == 24
    assert gate.frames[0] == bytes([10]) * 640
