"""Optional WASAPI process loopback for an explicitly invited single player."""

import base64
import os
import queue
import threading
import time

from . import windows

_PLAYERS = {
    "mpv.exe",
    "vlc.exe",
    "mpc-hc.exe",
    "mpc-hc64.exe",
    "mpc-be.exe",
    "mpc-be64.exe",
}


def _has_children(pid):
    """Windows process capture includes descendants. Refuse mixed process trees."""
    import ctypes as c
    from ctypes import wintypes as w

    class ProcessEntry(c.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("usage", w.DWORD),
            ("pid", w.DWORD),
            ("heap", c.c_size_t),
            ("module", w.DWORD),
            ("threads", w.DWORD),
            ("parent", w.DWORD),
            ("priority", w.LONG),
            ("flags", w.DWORD),
            ("image", w.WCHAR * w.MAX_PATH),
        ]

    api = c.WinDLL("kernel32", use_last_error=True)
    snapshot = api.CreateToolhelp32Snapshot
    snapshot.argtypes, snapshot.restype = (w.DWORD, w.DWORD), w.HANDLE
    first, following = api.Process32FirstW, api.Process32NextW
    first.argtypes = following.argtypes = (w.HANDLE, c.POINTER(ProcessEntry))
    api.CloseHandle.argtypes = (w.HANDLE,)
    handle = snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if handle == w.HANDLE(-1).value:
        return True
    try:
        row = ProcessEntry()
        row.size = c.sizeof(row)
        if not first(handle, c.byref(row)):
            return True
        while True:
            if row.parent == pid:
                return True
            if not following(handle, c.byref(row)):
                return c.get_last_error() != 18  # ERROR_NO_MORE_FILES
    finally:
        api.CloseHandle(handle)


def _isolated(window):
    if (
        os.environ.get("AI_TEACHER_PRACTICE") == "1"
        or window.executable.casefold() not in _PLAYERS
        or windows.identify(window.handle) != window
        or _has_children(window.pid)
    ):
        return False
    import pywintypes
    import win32gui
    import win32process

    visible = []

    def collect(hwnd, _):
        if (
            win32gui.IsWindowVisible(hwnd)
            and win32process.GetWindowThreadProcessId(hwnd)[1] == window.pid
        ):
            visible.append(hwnd)
        return True

    try:
        win32gui.EnumWindows(collect, None)
    except (OSError, pywintypes.error):
        return False
    return visible == [window.handle]


def _open_process(pid):
    # Pin capturekit. Its public Recorder writes files. This backend supplies only
    # in-memory PCM and is selected by PID, with no system or device fallback.
    from capturekit import ProcessAudioSource
    from capturekit._backends.windows.api import open_audio

    return open_audio(ProcessAudioSource(pid), sample_rate=16000, channels=1)


class ProcessAudio:
    """Keep capture independent of the UI and the slower local decoder."""

    def __init__(self, window, replay, token, *, audio, transcript):
        if not _isolated(window):
            raise PermissionError(
                "I can't isolate this player's audio. Use a single VLC, mpv or MPC window, "
                "or invite Study Along into one tab."
            )
        self.window, self.replay, self.token = window, replay, token
        self.audio, self.transcript = audio, transcript
        self._closed = threading.Event()
        self._pending = queue.Queue(3)
        self._pcm = bytearray()
        self._started = None
        self._gap = threading.Event()
        self._error = threading.Event()

    def start(self):
        self._status("Opening isolated audio")
        threading.Thread(target=self._listen, daemon=True).start()

    def _active(self):
        return not self._closed.is_set() and self.replay.active(self.token, self.window)

    def _status(self, message):
        self.replay.audio_state(self.token, self.window, message)

    def stop(self):
        self._closed.set()
        while not self._pending.empty():
            try:
                self._pending.get_nowait()
            except queue.Empty:
                break

    def _listen(self):
        stream = None
        try:
            if not self._active() or not _isolated(self.window):
                raise PermissionError()
            stream = _open_process(self.window.pid)
            # Loading the optional backend can outlive a short invitation.
            if not self._active() or not _isolated(self.window):
                raise PermissionError()
            # WASAPI packet timestamps are QPC, ask times use time.monotonic().
            self._offset = time.monotonic() - time.perf_counter()
            stream.start(self._packet, lambda exc: self._error.set())
            if not self._active():
                return
            modes = (["audio"] if self.audio else []) + (
                ["transcript"] if self.transcript else []
            )
            self._status("Isolated " + " + ".join(modes))
            threading.Thread(target=self._consume, daemon=True).start()
            while not self._closed.wait(0.2):
                if self._error.is_set() or not _isolated(self.window):
                    raise PermissionError()
                if self._gap.is_set():
                    self._gap.clear()
                    self._mark_gap()
        except Exception:  # noqa: BLE001 - stop and hide OS-specific details on device failure
            if self._active():
                self.replay.revoke_audio(self.token, self.window)
        finally:
            self.stop()
            if stream is not None:
                stream.stop()
            self._pcm.clear()

    def _mark_gap(self):
        for kind in ("pcm", "dialogue"):
            self.replay.gap(self.token, self.window, self.replay.clock(), kind)

    def _packet(self, packet):
        import numpy as np

        if not self._active():
            return
        at = packet.timestamp_ns / 1e9 + self._offset
        if packet.discontinuity or (
            self._started is not None
            and abs(at - self._started - len(self._pcm) / 32000) > 0.1
        ):
            self._pcm.clear()
            self._gap.set()
        if not self._pcm:
            self._started = at
        self._pcm.extend((np.clip(packet.data, -1, 1) * 32767).astype("<i2").tobytes())
        if len(self._pcm) >= 2 * 32000:
            try:
                self._pending.put_nowait((self._started, bytes(self._pcm)))
            except queue.Full:
                self._gap.set()
            self._pcm.clear()
            self._started = None

    def _consume(self):
        from .course_audio import Transcriber

        transcriber = Transcriber() if self.transcript else None
        try:
            while self._active():
                try:
                    start, pcm = self._pending.get(timeout=0.25)
                except queue.Empty:
                    continue
                self._process(start, pcm, transcriber)
                del pcm
        except Exception:  # noqa: BLE001 - signal the owner to shut down the native stream
            self._error.set()

    def _process(self, start, pcm, transcriber):
        end = start + len(pcm) / 32000
        # QPC and monotonic have different resolutions on Python 3.11–3.12.
        delay = end - self.replay.clock()
        if delay > 0.1:
            self._mark_gap()
            return
        if delay > 0 and self._closed.wait(delay + 0.016):
            return
        if not self._active() or not _isolated(self.window):
            raise PermissionError()
        if self.audio:
            self.replay.audio(self.token, self.window, start, end, pcm)
        if transcriber:
            for at, text in transcriber.decode(base64.b64encode(pcm), start, end):
                if not self._active() or not _isolated(self.window):
                    raise PermissionError()
                self.replay.transcript(self.token, self.window, start, at, text)
                start = at
