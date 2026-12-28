"""Exercise voice boundaries without ever selecting a physical audio device."""

from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from brain.course_host import Host
from brain.memory import MemoryService
from brain.voice import Listener, Speaker


def test_wake_cue_is_prepared_silently_and_reused():
    from queue import Queue

    model = Mock()
    model.create.side_effect = lambda text, *args, **kwargs: (text, 24000)
    played = Queue()
    speaker = Speaker(
        pytest.fail, lambda data, rate, stop: played.put(data), lambda: model
    )
    try:
        speaker.wake_cue(prepare=True)
        speaker.feed("Ready.", True)
        assert played.get(timeout=3) == "Ready."
        assert played.empty()
        for _ in range(2):
            speaker.cancel()
            speaker.wake_cue()
            assert played.get(timeout=3) == "Yes?"
        assert [c.args[0] for c in model.create.call_args_list] == ["Yes?", "Ready."]
    finally:
        speaker.close()


def test_speech_begins_at_sentence_and_cancels_stale_audio():
    spoken = []
    started = Event()
    release = Event()
    done = Event()

    def render(text, *args, **kwargs):
        if text == "First sentence.":
            started.set()
            assert release.wait(3)
        return text, 24000

    def output(data, rate, stop):
        spoken.append(data)
        done.set()

    speaker = Speaker(pytest.fail, output, lambda: SimpleNamespace(create=render))
    try:
        speaker.feed("First")
        assert not speaker.started
        speaker.feed(" sentence. Second one. Unfinished")
        assert started.wait(3)
        speaker.cancel()
        release.set()
        speaker.feed("New turn", True)
        assert done.wait(3)
        assert spoken == ["New turn"]
    finally:
        release.set()
        speaker.close()


def test_pause_mid_question_invalidates_speculation():
    pytest.importorskip("webrtcvad")
    pytest.importorskip("numpy")
    listener = Listener(None)
    started = Event()

    def words(pcm):
        started.set()
        return "complete" if b"B" in pcm else "partial"

    listener.engine.words = words

    def stream():
        yield from [b"A" * 640] * 12
        yield from [bytes(640)] * 12
        assert started.wait(2)
        yield from [b"B" * 640] * 12
        yield from [bytes(640)] * 55

    events = []
    with patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])):
        listener.consume(
            "once", stream(), lambda *args: events.append(args), None, Event()
        )
    assert events == [
        ("ready", "once"),
        ("onset",),
        ("decoding",),
        ("voice", "complete"),
    ]


def test_audio_settings_round_trip_and_routing(tmp_path, monkeypatch):
    import struct

    import sounddevice as sd

    from brain import voice

    monkeypatch.setattr(voice, "ROOT", tmp_path)
    monkeypatch.setattr(sd, "query_hostapis", lambda: [{"name": "Windows DirectSound"}])
    devices = [
        {
            "name": "USB",
            "hostapi": 0,
            "max_input_channels": 2,
            "max_output_channels": 0,
        },
        {
            "name": "Phones",
            "hostapi": 0,
            "max_input_channels": 0,
            "max_output_channels": 2,
        },
    ]
    monkeypatch.setattr(sd, "query_devices", lambda: devices)
    monkeypatch.setattr(sd, "check_input_settings", Mock())
    monkeypatch.setattr(sd, "check_output_settings", Mock())
    assert voice.audio_options()["recognizer"] == "Automatic"
    assert (
        voice.save_audio(
            "USB", "Phones", "2", "Relaxed", voice="Emma (UK)", recognizer="Whisper"
        )
        == "bf_emma"
    )
    assert voice.audio_options()["pause"] == "Relaxed"
    assert voice.Speaker(pytest.fail).voice == "bf_emma"
    assert voice.audio_options()["recognizer"] == "Whisper"
    with pytest.raises(ValueError):
        voice.save_audio("USB", "Phones", "2", voice="unknown")
    assert voice.audio_options()["output"]["selected"] == "Phones"
    assert voice.preferences()["channel"] == "2"
    mic = Mock()
    mic.read.return_value = (struct.pack("<hh", 30000, 25) * 320, False)
    blocks = voice.input_blocks(mic, 2, Event(), Mock(), "2")
    assert next(blocks) == struct.pack("<h", 25) * 320
    devices.reverse()
    assert voice.microphone(sd)[0] == 1
    with patch.object(sd, "OutputStream") as stream:
        voice.play([0.0], 24000, Event())
        assert stream.call_args.kwargs["device"] == 0
    devices.pop(0)
    with pytest.raises(ValueError):
        voice.save_audio("USB", "Phones", "1")
    assert voice.preferences()["channel"] == "2"
    voice.save_audio("System default", "System default", "Auto")
    assert voice.preferences()["pause"] == "Relaxed"
    assert voice.preferences()["voice"] == "Emma (UK)"
    assert voice.microphone(sd)[0] is None


def test_named_stereo_input_and_level(tmp_path, monkeypatch):
    import struct

    from brain import voice

    monkeypatch.setattr(voice, "ROOT", tmp_path)
    sd = Mock()
    assert voice.microphone(sd) == (None, 1, "System default")
    (tmp_path / "microphone.json").write_text('{"api":"test","name":"USB"}')
    sd.query_hostapis.return_value = [{"name": "test"}]
    sd.query_devices.return_value = [
        {"name": "virtual", "max_input_channels": 1, "hostapi": 0},
        {"name": "USB", "max_input_channels": 2, "hostapi": 0},
    ]
    assert voice.microphone(sd) == (1, 2, "USB")
    sd.query_devices.return_value.pop()
    with pytest.raises(ValueError):
        voice.microphone(sd)
    mic, report = Mock(), Mock()
    blocks = voice.input_blocks(mic, 2, Event(), report)
    for pair in [(12000, 0), (0, 12000)]:
        mic.read.return_value = (struct.pack("<hh", *pair) * 320, False)
        for _ in range(10):
            assert next(blocks) == struct.pack("<h", 12000) * 320
    assert report.call_count == 2 and int(report.call_args.args[1]) > 50


def test_mock_device_releases_input_before_recognition(monkeypatch, tmp_path):
    monkeypatch.setattr("brain.voice.ROOT", tmp_path)
    sd = pytest.importorskip("sounddevice")
    pytest.importorskip("webrtcvad")
    pytest.importorskip("numpy")
    state = []

    class Device:
        active = True
        count = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            state.append("closed")

        def read(self, n):
            self.count += 1
            return (b"A" * 640 if self.count < 12 else bytes(640)), False

        def abort(self):
            self.active = False
            state.append("aborted")

    def stream(**kwargs):
        from threading import Thread
        from time import sleep

        device = Device()

        def produce():
            while device.active and device.count < 90:
                block, _ = device.read(320)
                kwargs["callback"](block, 320, None, None)
                sleep(0.005)

        Thread(target=produce, daemon=True).start()
        return device

    monkeypatch.setattr(sd, "RawInputStream", stream)
    listener = Listener(lambda tag, key, text: state.append(key))
    listener.engine.words = lambda pcm: "Hello"
    listener.engine.prepare = Mock()
    with patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])):
        listener._run("once", Event())
    assert [s for s in state if s != "level"] == [
        "device",
        "ready",
        "onset",
        "aborted",
        "decoding",
        "voice",
        "closed",
    ]


def test_host_interrupt_rejects_late_answers_and_microphone_events(tmp_path):
    service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    sent = []
    host = Host(service, sent.append)
    host.speaker = Mock(closed=Event())
    host.listener.start = Mock()
    host.listener.stop = Event()
    host.dispatch(
        {
            "op": "open",
            "source": {
                "kind": "article",
                "url": "https://study.invalid/test",
                "title": "Test",
            },
        }
    )

    def send(op, **kwargs):
        host.dispatch({"op": op, "session": host.activity.session, **kwargs})

    send("read_aloud", enabled=True)
    send("mic_mode", mode="chat")
    old = host.turn
    send("_token", text="Start speaking.", turn=old)
    host.speaker.feed.assert_called_once_with("Start speaking.")
    send("_mic", tag=host.listener.stop, key="onset", text="")
    host.speaker.cancel.assert_called_once()
    host.speaker.wake_cue.assert_not_called()
    send("read_aloud", enabled=False)
    send("mic_mode", mode="wake")
    host.speaker.wake_cue.assert_called_once_with(prepare=True)
    send("_mic", tag=host.listener.stop, key="onset", text="")
    host.speaker.wake_cue.assert_called_with()
    send("_answer", turn=old, text="late")
    assert not host.activity.state["questions"]
    host.listener.cancel()
    send("_mic", tag=host.listener.stop, key="voice", text="late")
    assert sent[-1]["key"] == "onset"
    send("stop")
    service.close()
