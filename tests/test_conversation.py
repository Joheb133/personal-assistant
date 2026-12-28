from threading import Event
from unittest.mock import Mock, patch

from brain.live_session import response_style
from brain.voice import Listener, Speaker, spoken_text


def test_explain_in_layers_only_when_appropriate():
    intro = response_style("What is a KV cache?")
    assert "first layer" in intro
    assert intro == response_style("lecture data\nUser question: Explain attention")
    assert "requested depth" in response_style("Explain attention in detail.")
    for q in [
        "What is Attack on Titan about?",
        "What do you think about freedom?",
        "Explain the ending.",
        "What color is this?",
    ]:
        assert "natural conversation" in response_style(q)


def test_decorations_and_stage_directions_never_reach_synthesis():
    assert spoken_text("🔔 **A cache** 👨‍💻 saves work.") == "A cache saves work."
    assert spoken_text("*bell* [music] 🛎️ :bell:") == ""
    assert (
        spoken_text("A bell rings at -5 °C. 2 + 3 = 5.")
        == "A bell rings at -5 °C. 2 + 3 = 5."
    )


def test_playback_marker_excludes_unplayed_sentences():
    playing = Event()
    done = Event()

    def output(data, rate, stop):
        if data == "Second.":
            playing.set()
            stop.wait(2)
            done.set()

    model = Mock()
    model.create.side_effect = lambda text, *a, **kw: (text, 24000)
    speaker = Speaker(print, output, lambda: model)
    try:
        speaker.topic = "Explain KV cache."
        speaker.feed("First. Second. Third.", True)
        assert playing.wait(2)
        speaker.cancel()
        assert done.wait(2)
        hint = speaker.resume_hint("Pick up where you left off")
        assert "First." in hint and "Second." not in hint and "KV cache" in hint
        assert not speaker.resume_hint("Tell me about a film")
    finally:
        speaker.close()
    assert not speaker.marker


def test_followup_expires_after_output_and_returns_to_wake():
    listener = Listener(None)
    listener.engine.words = Mock(return_value="Yes please")
    detector = Mock()
    detector.predict.side_effect = lambda _: {
        "wake": int(detector.predict.call_count == 1)
    }
    events = []
    voice = [b"A" * 640] * 18 + [bytes(640)] * 55

    def stream():
        yield from [bytes(640)] * 4
        yield from voice
        listener.playing.set()
        yield from [bytes(640)] * 100
        yield from voice
        listener.playing.clear()
        yield from [bytes(640)] * 100
        yield from voice

    with (
        patch("brain.voice.FOLLOW_SECONDS", 1),
        patch("brain.voice.likely_speech", return_value=True),
        patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])),
    ):
        listener.consume(
            "conversation",
            stream(),
            lambda k, v="": events.append((k, v)),
            detector,
            Event(),
        )
    assert listener.engine.words.call_count == 2
    assert [v for k, v in events if k == "onset"] == ["", "follow"]
    assert events[-1] == ("ready", "conversation")


def test_rejected_noise_does_not_interrupt_or_transcribe():
    listener = Listener(None)
    listener.engine.words = Mock()
    events = []
    with (
        patch("brain.voice.likely_speech", return_value=False),
        patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])),
    ):
        listener.consume(
            "chat",
            [b"A" * 640] * 10 + [bytes(640)] * 25,
            lambda *args: events.append(args),
            None,
            Event(),
        )
    assert events == [("ready", "chat")]
    listener.engine.words.assert_not_called()
