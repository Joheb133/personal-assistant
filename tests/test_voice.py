"""Exercise voice boundaries without ever selecting a physical audio device."""

from itertools import islice
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from brain import voice
from brain.course_host import Host
from brain.memory import MemoryService
from brain.voice import Listener, Speaker


@pytest.fixture
def clock(monkeypatch):
    now = Mock(return_value=10.0)
    monkeypatch.setattr(voice, "time", SimpleNamespace(monotonic=now))
    return now


@pytest.mark.parametrize("mode", ["once", "chat", "wake", "conversation"])
@pytest.mark.parametrize(
    "timing, expected",
    [
        (None, 9.98),
        (SimpleNamespace(currentTime=45.25, inputBufferAdcTime=45.0), 9.75),
        (SimpleNamespace(currentTime=45.01, inputBufferAdcTime=45.0), 9.98),
        (SimpleNamespace(currentTime=45.0, inputBufferAdcTime=float("nan")), 9.98),
    ],
)
def test_queued_speech_predates_review_even_when_detection_is_late(
    mode, timing, expected, clock
):
    mic = voice.MicBuffer()
    for i in range(12):
        clock.return_value = 10.0 + i * 0.02
        mic.receive(b"\x00\x00AA" * 320, 320, timing if i == 0 else None, None)
    shown = 11.0
    clock.return_value = 12.0
    listener = Listener(None)
    detector = Mock()
    detector.predict.side_effect = [{"wake": 0.0}, {"wake": 0.0}, {"wake": 1.0}]
    onsets = []

    def send(key, text=""):
        if key == "onset":
            onsets.append(listener.onset_at)
        else:
            assert listener.onset_at is None

    stop = Event()
    blocks = voice.input_blocks(mic, 2, stop, send, "2")
    with (
        patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])),
        patch("brain.voice.likely_speech", side_effect=[False, False, True]),
    ):
        listener.consume(mode, islice(blocks, 12), send, detector, stop)
    assert onsets == [pytest.approx(expected)]
    assert onsets[0] < shown
    assert listener.onset_at is None


@pytest.mark.parametrize("loss", ["queue", "device"])
def test_lost_audio_cannot_advance_onset_and_clear_restores_fresh_capture(loss, clock):
    mic = voice.MicBuffer()
    listener = Listener(None)
    onsets = []

    def send(key, text=""):
        if key == "onset":
            onsets.append(listener.onset_at)

    def stream():
        # VAD misses a continuous signal longer than the entire pre-roll.
        for i in range(25):
            overflow = loss == "device" and not onsets and i == 0
            mic.receive(b"B" * 640, 320, None, SimpleNamespace(input_overflow=overflow))
        blocks = voice.input_blocks(mic, 1, Event(), send)
        yield from islice(blocks, 25)
        for _ in range(5):
            mic.receive(b"A" * 640, 320, None, None)
        yield from islice(blocks, 4)

    if loss == "queue":
        mic.receive(b"A" * 640, 320, None, None)
    shown = 11.0
    with patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: b[0] == ord("A")):
        for now in (12.0, 15.0):
            clock.return_value = now
            listener.consume("once", stream(), send, None, Event())
            mic.clear()
    assert onsets[0] < shown < onsets[1]
    assert onsets[1] == pytest.approx(14.98)


@pytest.mark.parametrize("mode", ["once", "chat", "wake", "conversation", "follow"])
@pytest.mark.parametrize("quiet", [0, 10, 20])
def test_capture_gap_discards_the_whole_utterance_and_recovers(
    mode, quiet, monkeypatch
):
    # Quick ends on block 21. Exercise loss during speech, after speculative
    # recognition has started, and on the block which finishes the turn.
    listener = Listener(None)
    listener.pause = "Quick"
    events = []
    started = Event()
    detector = Mock()
    detector.predict.side_effect = lambda samples: {"wake": int(bool(samples[0]))}
    silence = bytes(640)
    wake = [b"W" * 640] * 4 if mode in ("wake", "conversation", "follow") else []
    calls = []

    def words(pcm):
        if b"C" in pcm:
            return "Fresh."
        calls.append("stale")
        started.set()
        return "Yes."

    def blocks():
        yield from wake
        if mode == "follow":
            yield from [b"C" * 640] * 12 + [silence] * 21
        yield from [b"A" * 640] * 12 + [silence] * quiet
        if quiet:
            assert started.wait(2)
        yield voice._CapturedBlock(silence, float("-inf"))
        yield from [silence] * (20 - quiet)
        if mode != "once":
            if mode != "follow":
                yield from wake
            yield from [b"C" * 640] * 12 + [silence] * 21

    monkeypatch.setattr(listener.engine, "words", words)
    monkeypatch.setattr("webrtcvad.Vad.is_speech", lambda _, b, rate: bool(b[0]))
    monkeypatch.setattr(voice, "likely_speech", lambda frames: True)
    listener.consume(
        "conversation" if mode == "follow" else mode,
        blocks(),
        lambda k, v="": events.append((k, v)),
        detector,
        Event(),
    )
    expected = 0 if mode == "once" else 2 if mode == "follow" else 1
    assert [v for k, v in events if k == "voice"] == ["Fresh."] * expected
    assert calls == (["stale"] if quiet else [])
    if mode == "once":
        assert events[-1][0] == "failed"
    else:
        assert ("empty", "") in events and events[-1][0] == "ready"


def test_capture_gap_retires_a_decode_still_running(monkeypatch):
    listener = Listener(None)
    started, release, finished = Event(), Event(), Event()
    events = []
    silence = bytes(640)

    def words(pcm):
        started.set()
        try:
            assert release.wait(3)
            return "Yes."
        finally:
            finished.set()

    def blocks():
        yield from [b"A" * 640] * 12 + [silence] * 10
        assert started.wait(2)
        yield voice._CapturedBlock(silence, float("-inf"))
        yield from [silence] * 44

    monkeypatch.setattr(listener.engine, "words", words)
    monkeypatch.setattr("webrtcvad.Vad.is_speech", lambda _, b, rate: bool(b[0]))
    monkeypatch.setattr(voice, "likely_speech", lambda frames: True)
    try:
        listener.consume(
            "chat", blocks(), lambda k, v="": events.append(k), None, Event()
        )
        assert events[-2:] == ["empty", "ready"] and not finished.is_set()
    finally:
        release.set()
    assert finished.wait(2) and "voice" not in events


@pytest.mark.parametrize("loss", ["input_overflow", "input_underflow", "queue"])
def test_silent_block_marks_the_gap_but_does_not_taint_the_next_turn(loss):
    mic = voice.MicBuffer()
    if loss == "queue":
        mic.receive(b"A" * 640, 320, None, None)
        mic.receive(bytes(640), 320, None, None)
        for _ in range(24):
            mic.receive(b"B" * 640, 320, None, None)
    else:
        mic.receive(bytes(640), 320, None, SimpleNamespace(**{loss: True}))
        mic.receive(b"B" * 640, 320, None, None)
    stream = voice.input_blocks(mic, 1, Event(), Mock())
    assert next(stream).captured_at == float("-inf")
    assert next(stream).captured_at > float("-inf")


def test_read_overflow_before_silence_still_invalidates_the_recording():
    # Some inputs report the overrun on a block they cannot deliver.
    mic = Mock()
    mic.read.side_effect = [(bytes(640), True), (bytes(640), False)]
    stream = voice.input_blocks(mic, 1, Event(), Mock())
    assert next(stream).captured_at == float("-inf")


def test_direct_consumption_keeps_pre_roll_before_vad_and_clears_on_error(clock):
    listener = Listener(None)
    assert listener.onset_at is None
    shown = []

    def vad(block, rate):
        if not shown:
            clock.return_value = 11.0
            shown.append(clock())
        return block[0] == ord("A")

    def send(key, text=""):
        if key == "onset":
            assert listener.onset_at < shown[0]
            raise RuntimeError("interrupted")

    frames = [b"B" * 640] + [b"A" * 640] * 4
    with (
        patch("webrtcvad.Vad.is_speech", side_effect=vad),
        pytest.raises(RuntimeError, match="interrupted"),
    ):
        listener.consume("once", frames, send, None, Event())
    assert listener.onset_at is None


def test_conversation_dates_followup_before_confirmation_and_resets_on_rearm(clock):
    listener = Listener(None)
    listener.engine.words = Mock(return_value="Yes")
    detector = Mock()
    detector.predict.return_value = {"wake": 1.0}
    onsets = []

    def send(key, text=""):
        if key == "onset":
            onsets.append((text, listener.onset_at, clock()))
        else:
            assert listener.onset_at is None

    def stream():
        yield from [b"A" * 640] * 8  # Wake and first turn.
        yield from [bytes(640)] * 50
        clock.return_value = 20.0
        yield from [b"B" * 640] * 8  # Follow-up after silent pre-roll.
        listener.rearm.set()
        yield from [b"C" * 640] * 2  # Incomplete wake detection.
        listener.rearm.set()
        clock.return_value = 30.0
        yield from [b"D" * 640] * 4

    def confirm(frames):
        clock.return_value += 1.0  # Simulate display during confirmation.
        return True

    with (
        patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])),
        patch("brain.voice.likely_speech", side_effect=confirm),
    ):
        listener.consume("conversation", stream(), send, detector, Event())
    assert onsets == [("", 10.0, 10.0), ("follow", 20.0, 21.0), ("", 30.0, 30.0)]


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
    assert voice.audio_options()["wake"] == "Hey Jarvis"
    assert (
        voice.save_audio(
            "USB",
            "Phones",
            "2",
            "Relaxed",
            voice="Emma (UK)",
            recognizer="Whisper",
            wake="Luna",
        )
        == "bf_emma"
    )
    assert voice.audio_options()["pause"] == "Relaxed"
    assert voice.Speaker(pytest.fail).voice == "bf_emma"
    assert voice.audio_options()["recognizer"] == "Whisper"
    assert voice.configured_wake() == "Luna"
    before = voice.preferences()
    assert voice.save_wake(" Blue   Moon ") == "Blue Moon"
    assert voice.preferences() == {**before, "wake": "Blue Moon"}
    assert voice.audio_options()["wake"] == "Blue Moon"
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
    assert voice.configured_wake() == "Blue Moon"
    assert voice.preferences()["pause"] == "Relaxed"
    assert voice.preferences()["voice"] == "Emma (UK)"
    assert voice.microphone(sd)[0] is None


def test_named_stereo_input_and_level(tmp_path, monkeypatch):
    import struct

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
    onsets = []

    def emit(tag, key, text):
        state.append(key)
        if key == "onset":
            onsets.append(listener.onset_at)

    listener = Listener(emit)
    listener.engine.words = lambda pcm: "Hello"
    listener.engine.prepare = Mock()
    with patch("webrtcvad.Vad.is_speech", side_effect=lambda b, rate: bool(b[0])):
        listener._run("once", Event())
    assert len(onsets) == 1 and isinstance(onsets[0], float)
    assert listener.onset_at is None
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
