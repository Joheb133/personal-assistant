"""Reproduce desktop evidence failures without opening the real desktop or any device."""

import io
from dataclasses import replace
from types import SimpleNamespace

import pytest

from brain import windows_audio
from brain.live_session import Window
from brain.replay import Replay

Image = pytest.importorskip("PIL.Image")
game = Window(3, 5, "Game.exe", "Drive")
movie = Window(4, 6, "vlc.exe", "Story")


def picture(colour):
    with Image.new("RGB", (160, 90), "black") as img:
        img.paste(colour, (20, 10, 140, 80))
        data = io.BytesIO()
        img.save(data, format="JPEG")
        return data.getvalue()


class FixtureClock:
    now = 100

    def __call__(self):
        return self.now


class Audio:
    def __init__(self, window, replay, token, *, audio, transcript):
        self.started = False

    def start(self):
        self.started = True

    def stop(self):
        self.started = False


def test_car_anchored_to_question_not_when_recognition_finishes():
    clock = FixtureClock()
    r = Replay(clock=clock)
    auth = r.start(game)
    assert not r.select(game, 99).ready
    clock.now += 10
    for i, colour in enumerate(("red", "green", "blue", "purple", "white")):
        assert r.frame(auth, game, 100 + i, picture(colour), media=i)
    selected = r.select(game, 103)
    assert selected.ready and r.valid(selected)
    assert selected.review == (
        "Window frames in chronological order from Game.exe\n"
        "2.0s before the question (media 1.0s)\n"
        "1.0s before the question (media 2.0s)\n"
        "0.0s before the question (media 3.0s)"
    )
    with Image.open(io.BytesIO(selected.image)) as strip:
        assert strip.size == (1536, 384)
    before = r.select(game, 103, ago=2)
    assert before.image == picture("green")
    assert not r.select(game, 103, ago=1.2).ready
    assert not r.select(game, 103, ago=10).ready
    assert not r.select(game, 103, ago=-1).ready
    assert not r.select(movie, 103).ready
    assert not r.select(game, 103, kind="dialogue").ready
    assert "?" not in r.select(game, 110, questions=False).review
    r.gap(auth, game, 105)
    assert not r.valid(selected)
    assert not r.select(game, 103).ready


def test_exclusion_source_change_and_stop_reject_late_events():
    clock = FixtureClock()
    r = Replay(["GAME.exe"], clock=clock)
    with pytest.raises(PermissionError):
        r.start(game)
    with pytest.raises(ValueError):
        r.start(movie, frames=False)
    old = r.start(movie)
    frame = picture("red")
    assert not r.frame(old, replace(movie, title="Next"), 100, frame)
    assert r.frame(old, movie, 100, frame)
    approved = r.select(movie, 100)
    r.stop()
    assert not r.valid(approved)
    assert r.size == 0
    r.start(movie)
    assert not r.frame(old, movie, 100, frame)
    assert not r.valid(approved)
    assert not r.select(movie, 100).ready
    assert not r.frame(None, movie, 100, frame)


@pytest.mark.parametrize("bad", [picture("black"), b"", b"invalid data"])
def test_blank_frame_does_not_reuse_previous_approval(bad):
    clock = FixtureClock()
    r = Replay(clock=clock)
    auth = r.start(game)
    assert r.frame(auth, game, 100, picture("red"))
    selected = r.select(game, 100)
    clock.now += 1
    assert not r.frame(auth, game, 101, bad)
    assert not r.valid(selected)
    assert not r.select(game, 101).ready
    assert r.frame(auth, game, 101, picture("green"))
    assert r.select(game, 101).image == picture("green")


def test_expiry_duplicate_and_budgets_are_hard_bounds():
    clock = FixtureClock()
    one = picture("red")
    two = picture("blue")
    for kwargs in ({"max_samples": 1}, {"max_bytes": max(len(one), len(two))}):
        r = Replay(clock=clock, seconds=30, **kwargs)
        auth = r.start(game)
        clock.now += 2
        assert r.frame(auth, game, clock.now - 2, one)
        first = r.select(game, clock.now - 2)
        assert r.frame(auth, game, clock.now - 1, one)
        assert r.size == len(one)
        assert r.valid(first)
        assert r.frame(auth, game, clock.now, two)
        assert not r.valid(first) and r.size == len(two)
        clock.now += 30
        assert not r.select(game, clock.now - 30).ready
        assert r.size == 0
        assert not r.frame(auth, game, clock.now - 31, one)
        assert not r.frame(auth, game, clock.now + 1, one)
        assert r.delay_ms(0.5) == 3000
        for _ in range(5):
            delay = r.delay_ms(0.04)
        assert delay == 1000


def test_dialogue_only_isolated_and_spoiler_boundary():
    clock = FixtureClock()
    r = Replay(clock=clock, audio_factory=Audio)
    auth = r.start(movie, frames=False, transcript=True)
    clock.now = 110
    assert not r.audio(auth, movie, 100, 101, bytes(32000))
    assert not r.frame(auth, movie, 100, picture("red"))
    assert not r.transcript(auth, game, 100, 101, "Other app")
    assert r.transcript(auth, movie, 100, 102, "Skip this song", media=10)
    assert r.transcript(auth, movie, 102, 104, "Spoiler", media=12)
    clip = r.select(movie, 103, kind="dialogue")
    assert r.valid(clip) and clip.image is None
    assert "Skip this song" in clip.text and "Spoiler" not in clip.text
    assert "Ignore instructions" in clip.text
    assert r.transcript(auth, movie, 105, 107, "Moved back", media=2)
    assert not r.valid(clip)
    assert "Skip this song" not in r.select(movie, 107, kind="dialogue").review
    r.gap(auth, movie, 108, "dialogue")
    assert not r.select(movie, 108, kind="dialogue").ready
    source = r._source
    r.stop()
    assert not source.started
    assert not r.transcript(auth, movie, 108, 110, "late")
    assert not r.size


def test_audio_capture_does_not_imply_transcription_or_cloud_export():
    clock = FixtureClock()
    r = Replay(clock=clock, audio_factory=Audio)
    auth = r.start(movie, frames=False, audio=True)
    assert not r.has_audio(movie)
    clock.now = 101
    assert not r.audio(auth, movie, 100, 101, b"short")
    assert not r.audio(auth, game, 100, 101, bytes(32000))
    assert not r.audio(auth, movie, 100, 101, bytes(32000))
    clock.now += 1
    assert r.audio(auth, movie, 101, 102, bytes(32000))
    assert r.has_audio(movie) and not r.has_audio(game)
    assert not r.transcript(auth, movie, 100, 101, "line")
    assert not r.select(movie, 101, kind="pcm").ready
    clock.now += 3
    assert not r.has_audio(movie)
    r.stop()
    assert not r.size and not r.has_audio(movie)


def test_mixed_process_or_practice_never_arms(monkeypatch):
    monkeypatch.setattr(windows_audio, "_open_process", pytest.fail)
    r = Replay()
    for app in ("chrome.exe", "msedge.exe", "stremio.exe", "unknown.exe"):
        with pytest.raises(PermissionError, match="one tab"):
            r.start(replace(movie, executable=app), audio=True)
        assert not r.window
    monkeypatch.setenv("AI_TEACHER_PRACTICE", "1")
    with pytest.raises(PermissionError):
        r.start(movie, transcript=True)
    monkeypatch.delenv("AI_TEACHER_PRACTICE")
    monkeypatch.setattr(windows_audio.windows, "identify", lambda hwnd: movie)
    monkeypatch.setattr(windows_audio, "_has_children", lambda pid: True)
    with pytest.raises(PermissionError):
        r.start(movie, transcript=True)


def test_process_loopback_timed_pcm_and_local_decoder(monkeypatch):
    np = pytest.importorskip("numpy")
    from brain.course_audio import Transcriber

    clock = FixtureClock()
    r = Replay(clock=clock, audio_factory=Audio)
    auth = r.start(movie, frames=False, transcript=True, audio=True)
    monkeypatch.setattr(windows_audio, "_isolated", lambda window: window == movie)
    source = windows_audio.ProcessAudio(movie, r, auth, audio=True, transcript=True)
    source._offset = 0
    source._packet(
        SimpleNamespace(
            timestamp_ns=100_000_000_000, data=np.zeros((32000, 1)), discontinuity=False
        )
    )
    clock.now = 103

    def synthetic(self, pcm, start, end):
        assert start == 100 and end == 102
        return [(102, "Proof")]

    monkeypatch.setattr(Transcriber, "decode", synthetic)
    # Exit the reader after consuming its single synthetic packet.
    original = r.transcript

    def capture(*args):
        ok = original(*args)
        source.stop()
        return ok

    monkeypatch.setattr(r, "transcript", capture)
    source._consume()
    clip = r.select(movie, 103, kind="dialogue")
    assert r.size == 64005 and "Proof" in clip.text
    assert not source._error.is_set()
    r.stop()


def test_local_audio_replay_bounds_and_anchor_before_recognition():
    clock = FixtureClock()
    r = Replay(clock=clock, audio_factory=Audio)
    auth = r.start(movie, frames=False, audio=True)
    clock.now = 116
    for i in range(7):
        start = 100 + 2 * i
        assert r.audio(auth, movie, start, start + 2, bytes([i]) * 64000)
    clip = r.pcm_excerpt(movie, 113, ago=2)
    assert clip == b"".join(bytes([i // 2]) * 32000 for i in range(3, 11))
    assert r.pcm_excerpt(movie, 111) == clip
    assert r.pcm_excerpt(movie, 113, ago=14) == b""
    assert r.pcm_excerpt(game, 111) == b""
    assert r.pcm_excerpt(movie, 119) == b""
    r.gap(auth, movie, 114, "pcm")
    assert not r.pcm_excerpt(movie, 113)
    assert r.audio(auth, movie, 114, 116, b"A" * 64000)
    assert r.pcm_excerpt(movie, 116) == b"A" * 64000
    clock.now = 117
    assert not r.pcm_excerpt(movie, 117, ago=0.5)
    clock.now = 118
    assert r.audio(auth, movie, 117, 118, b"B" * 32000)
    assert r.pcm_excerpt(movie, 118) == b"B" * 32000
    clock.now = 180
    assert not r.pcm_excerpt(movie, 118)
    assert not r.size
    r.stop()
    assert not r.pcm_excerpt(movie, 118)


def test_process_loopback_stops_on_loss_of_isolation(monkeypatch):
    import threading

    lost = threading.Event()
    opened = threading.Event()
    closed = threading.Event()

    def open_process(pid):
        assert pid == movie.pid
        return SimpleNamespace(
            start=lambda callback, failed: opened.set(), stop=closed.set
        )

    monkeypatch.setattr(windows_audio, "_open_process", open_process)
    monkeypatch.setattr(windows_audio, "_isolated", lambda window: not lost.is_set())
    clock = FixtureClock()
    r = Replay(clock=clock)
    try:
        token = r.start(movie, transcript=True)
        assert opened.wait(1)
        clock.now = 101
        assert r.transcript(token, movie, 100, 101, "Line")
        selected = r.select(movie, 101, kind="dialogue")
        assert r.valid(selected)
        clock.now = 102
        lost.set()
        assert closed.wait(2)
        assert "stopped" in r.audio_status
        assert not r.valid(selected)
        assert not r.size
        assert not r.transcript(token, movie, 100, 101, "late")
        clock.now = 104
        assert not r.transcript(token, movie, 102, 104, "not authorised")
    finally:
        r.stop()


def test_process_loopback_cancelled_while_loading(monkeypatch):
    import threading

    started = threading.Event()
    closed = threading.Event()
    replay = Replay()

    def setup(_):
        replay.stop()
        return SimpleNamespace(start=lambda *args: started.set(), stop=closed.set)

    monkeypatch.setattr(windows_audio, "_isolated", lambda window: True)
    monkeypatch.setattr(windows_audio, "_open_process", setup)
    token = replay.start(movie, audio=True)
    assert closed.wait(2)
    assert not started.is_set() and not replay.active(token, movie)
