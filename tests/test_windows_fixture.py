"""Opt-in native adapter trial. Only target this test's silent, offscreen child."""

import io
import os
import subprocess
import sys
import time
from statistics import median

import pytest

from brain.replay import Replay
from brain.windows import graphics_grab, identify
from brain.windows_audio import _has_children, _open_process

pytestmark = pytest.mark.skipif(
    sys.platform != "win32"
    or os.getenv("AI_TEACHER_WINDOWS_FIXTURE") != "1"
    or os.getenv("AI_TEACHER_PRACTICE") == "1",
    reason="Native offscreen trial requires AI_TEACHER_WINDOWS_FIXTURE=1 on Windows",
)


@pytest.fixture
def owned_window():
    import win32gui

    from scripts.desktop_smoke import FIXTURE

    with subprocess.Popen(
        [sys.executable, "-c", FIXTURE], stdout=subprocess.PIPE, text=True
    ) as child:
        hwnd, pid = map(int, child.stdout.readline().split())
        window = identify(hwnd)
        try:
            assert (
                window
                and window.pid == pid
                and window.title == "Synthetic test fixture"
            )
            assert not identify(hwnd, [window.executable])
            yield window
        finally:
            if window and window.pid == pid and identify(hwnd) == window:
                win32gui.PostMessage(hwnd, 0x10, 0, 0)


def test_native_replay(owned_window):
    from PIL import Image

    from brain.live import grab
    from brain.live_session import LiveSession

    for backend in [grab, graphics_grab]:
        r = Replay()
        token = r.start(owned_window)
        samples = []
        for _ in range(5):
            at = time.monotonic()
            started = time.perf_counter()
            frame = LiveSession.capture(owned_window, identify, backend)
            assert r.frame(token, owned_window, at, frame)
            samples.append(time.perf_counter() - started)
        selected = r.select(owned_window, time.monotonic())
        assert r.valid(selected)
        with Image.open(io.BytesIO(selected.image)) as x:
            red, green, blue = x.getpixel((130, 170))
            assert red > 180 and green < 60 and blue < 60
        print(
            backend.__name__,
            "median ms",
            round(1000 * median(samples), 1),
            "buffer bytes",
            r.size,
        )
        r.stop()
        assert not r.valid(selected)


def test_native_silent_fixture_process_stream(owned_window):
    assert identify(owned_window.handle) == owned_window
    assert not _has_children(owned_window.pid)
    backend = _open_process(owned_window.pid)
    assert backend.pid == owned_window.pid and backend.kind == "process"
    errors = []
    try:
        # Ignore all samples. This trial checks native startup and teardown only.
        backend.start(lambda packet: None, errors.append)
        time.sleep(0.25)
        print("Silent fixture packet count", backend.packets)
        assert not errors
    finally:
        backend.stop()
