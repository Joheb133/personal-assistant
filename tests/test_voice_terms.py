"""Synthetic, in-memory checks for session-scoped Whisper vocabulary."""

from unittest.mock import Mock

import pytest

from brain.voice import Listener


def test_microphone_vocabulary_excludes_player_and_next_session():
    listener = Listener(None)
    model = Mock()
    model.transcribe.return_value = ([], {})
    listener.engine.model = model
    listener.set_terms(["John Searle", "backpropagation", "John Searle"])
    listener.engine._segments([], vad=False)
    assert model.transcribe.call_args.kwargs["beam_size"] == 3
    assert (
        model.transcribe.call_args.kwargs["hotwords"] == "John Searle, backpropagation"
    )
    listener.engine._segments([], vad=True)
    assert model.transcribe.call_args.kwargs["hotwords"] is None
    assert model.transcribe.call_args.kwargs["beam_size"] == 1
    listener.engine._segments(range(160001), vad=False)
    assert model.transcribe.call_args.kwargs["beam_size"] == 1
    assert Listener(None).engine.hotwords is None
    listener.set_terms([])
    assert listener.engine.hotwords is None


@pytest.mark.parametrize(
    "terms",
    [None, "ABC", ["Name"] * 9, ["x" * 33], ["a\nb"], ["123"], [3], ["<|special|>"]],
)
def test_bad_hint_never_replaces_existing_vocabulary(terms):
    listener = Listener(None)
    listener.set_terms(["Searle"])
    with pytest.raises(ValueError):
        listener.set_terms(terms)
    assert listener.engine.hotwords == "Searle"
