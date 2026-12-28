"""On-demand Windows context and media controls. No persistent focus listener."""

import asyncio
import os
import re
from dataclasses import dataclass
from ntpath import basename

from .live_session import Window


def _blocked():
    return os.environ.get("AI_TEACHER_PRACTICE") == "1"


def _executable(pid):
    import ctypes
    from ctypes import wintypes

    import win32api

    # PROCESS_QUERY_LIMITED_INFORMATION. Avoid requesting process memory access.
    process = win32api.OpenProcess(0x1000, False, pid)
    try:
        query = ctypes.windll.kernel32.QueryFullProcessImageNameW
        query.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD),
        ]
        query.restype = wintypes.BOOL
        path = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(path))
        if query(int(process), 0, path, ctypes.byref(size)):
            return basename(path.value)
    finally:
        process.Close()
    return None


def identify(hwnd, excluded=()):
    """Resolve the executable before touching an allowed window's caption."""
    if not hwnd or _blocked():
        return None
    import pywintypes
    import win32gui
    import win32process

    try:
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return None
        owner = win32process.GetWindowThreadProcessId(hwnd)
        pid = owner[1]
        if not pid or pid == os.getpid():
            return None
        app = _executable(pid)
        if not app or app.casefold() in {basename(x).casefold() for x in excluded}:
            return None
        if win32process.GetWindowThreadProcessId(hwnd) != owner:
            return None
        title = win32gui.GetWindowText(hwnd)
        if title and win32process.GetWindowThreadProcessId(hwnd) == owner:
            return Window(hwnd, pid, app, title)
    except (OSError, pywintypes.error):
        pass
    return None


def foreground(excluded=()):
    """Call only for an explicit invitation while the desired app has focus."""
    if _blocked():
        raise ValueError("Desktop access is disabled during practice.")
    import win32gui

    hwnd = win32gui.GetForegroundWindow()
    window = identify(hwnd, excluded)
    if not window or win32gui.GetForegroundWindow() != hwnd:
        raise ValueError(
            "No stable, allowed foreground window. Select a window instead."
        )
    return window


def graphics_grab(hwnd):
    """Opt-in Windows Graphics Capture for exactly the selected client area."""
    if _blocked() or not hwnd:
        raise PermissionError("Window capture is unavailable.")
    import io

    import capturekit
    import win32gui
    from PIL import Image

    _, _, width, height = win32gui.GetClientRect(hwnd)
    if not (0 < width * height <= 40_000_000):
        raise ValueError("Invalid window dimensions")
    # WindowSource is mandatory. The screenshot convenience API treats an
    # integer as a monitor index. Do not retry with another source or backend.
    source = capturekit.WindowSource(hwnd, client_area_only=True)
    with capturekit.ScreenCapture(source) as stream:
        pixels = stream.grab(timeout=1).data
        h, w, _ = pixels.shape
        with Image.frombytes("RGB", (w, h), pixels.tobytes(), "raw", "BGRX") as image:
            image.thumbnail((1440, 900))
            if not any(hi - lo > 8 for lo, hi in image.getextrema()):
                raise ValueError("The selected window returned a blank frame")
            data = io.BytesIO()
            image.save(data, format="JPEG", quality=85)
            return data.getvalue()


@dataclass(frozen=True)
class MediaSession:
    handle: object
    app: str
    title: str = ""
    kind: str = ""
    supported: frozenset[str] = frozenset()
    state: str = ""
    artist: str = ""
    position: int | None = None

    @property
    def track(self):
        return self.title, self.artist

    @property
    def source(self):
        return self.handle, self.app


_METHODS = {
    "skip": "try_skip_next_async",
    "previous": "try_skip_previous_async",
    "pause": "try_pause_async",
    "play": "try_play_async",
}


def _name(app):
    return basename(app).strip().casefold().removesuffix(".exe")


def _excluded(app, excluded):
    # Windows exposes AppUserModelIDs (e.g. packaged Spotify), not just exe names.
    key = _name(app)
    if not key:
        return True
    for entry in excluded:
        name = _name(entry)
        if name and (name in key or name.removeprefix("ms") == key):
            return True
    return False


def _label(app):
    prefix = basename(app).split("!", 1)[0].split("_", 1)[0]
    if prefix.casefold() == "spotifyab.spotifymusic":
        return "Spotify"
    return re.sub(r"(?i)\.exe$", "", prefix).split(".")[-1][:60] or "player"


def _matches(session, target):
    if not target:
        return True
    if target in {"music", "video"}:
        return session.kind == target
    return target in {_name(session.app), _name(_label(session.app))}


def media_available():
    """Report transport availability without enumerating the user's sessions."""
    if _blocked():
        return False
    try:
        import winrt.windows.foundation.collections
        import winrt.windows.media.control

        return bool(
            winrt.windows.media.control.GlobalSystemMediaTransportControlsSessionManager
        )
    except (ImportError, OSError):
        return False


class _WindowsMedia:
    """One manager for one request so COM identities can be checked again."""

    def __init__(self, target=""):
        self.manager = None
        self.target = target

    async def sessions(self, excluded):
        from winrt.windows.media.control import (
            GlobalSystemMediaTransportControlsSessionManager,
        )

        if self.manager is None:
            self.manager = (
                await GlobalSystemMediaTransportControlsSessionManager.request_async()
            )
        result = []
        for handle in self.manager.get_sessions():
            app = handle.source_app_user_model_id
            if _excluded(app, excluded):
                continue
            if self.target not in {"", "music", "video"} and not _matches(
                MediaSession(handle, app), self.target
            ):
                continue
            info = handle.get_playback_info()
            state = info.playback_status.name.lower()
            if state == "closed":
                continue
            if (
                self.target in {"music", "video"}
                and info.playback_type
                and info.playback_type.name.lower() != self.target
            ):
                continue
            props = await handle.try_get_media_properties_async()
            kind = info.playback_type or (props and props.playback_type)
            controls = info.controls
            enabled = frozenset(
                action
                for action in _METHODS
                if getattr(
                    controls, f"is_{'next' if action == 'skip' else action}_enabled"
                )
            )
            timeline = handle.get_timeline_properties()
            result.append(
                MediaSession(
                    handle,
                    app,
                    props.title if props else "",
                    kind.name.lower() if kind else "",
                    enabled,
                    state,
                    props.artist if props else "",
                    int(timeline.position.total_seconds()) if timeline else None,
                )
            )
        return result

    async def submit(self, handle, command):
        return await getattr(handle, _METHODS[command])()


def _describe(session):
    text = _label(session.app)
    if session.title:
        text += " · " + session.title
    if session.artist:
        text += " by " + session.artist
    if session.state:
        text += f" ({session.state})"
    if session.position is not None and session.position > 0:
        text += f" at {session.position // 60}:{session.position % 60:02}"
    return " ".join(text.split())[:300]


def _verified(command, before, after):
    if command in {"skip", "previous"}:
        return bool(before.title and after.title and before.track != after.track)
    return after.state == {"play": "playing", "pause": "paused"}[command]


async def _operate(command, target, excluded, questions, active, backend, choices=None):
    async def candidates():
        return [
            player
            for player in await backend.sessions(excluded)
            if not _excluded(player.app, excluded) and _matches(player, target)
        ]

    sent = False
    cancelled = ("cancelled", "Playback request cancelled.")
    unconfirmed = (
        "submitted",
        "I couldn't verify the player's response. I won't repeat the command.",
    )
    try:
        async with asyncio.timeout(5):
            if not active():
                return cancelled
            players = await candidates()
            if not active():
                return cancelled
            if not players:
                return (
                    "unavailable",
                    "I couldn't find a matching Windows media session.",
                )
            if len(players) > 1:
                names = sorted({_label(player.app) for player in players})
                if not questions:
                    return "failed", "Multiple players match, so I left playback alone."
                if len({name.casefold() for name in names}) != len(players):
                    return (
                        "pending",
                        "Several sessions match the same player. Can you close the others first?",
                    )
                if choices is not None:
                    choices.extend(names)
                return "pending", "Which player did you mean, " + " or ".join(
                    names
                ) + "?"
            player = players[0]
            if command == "status":
                return "done", _describe(player)
            if command not in player.supported:
                return (
                    "unavailable",
                    f"{_label(player.app)} doesn't offer that control.",
                )
            players = await candidates()
            if not active():
                return cancelled
            if len(players) != 1 or (
                players[0].source != player.source
                or players[0].track != player.track
                or players[0].state != player.state
                or command not in players[0].supported
            ):
                return "cancelled", "The playback target changed. No command was sent."
            # Never repeat a transport request, including after a timeout.
            sent = True
            if not await backend.submit(player.handle, command):
                return "failed", "The player declined the command."
            for delay in (0, 0.1, 0.2, 0.4, 0.6):
                await asyncio.sleep(delay)
                if not active():
                    break
                matches = [p for p in await candidates() if p.source == player.source]
                if not active() or len(matches) != 1:
                    break
                if _verified(command, player, matches[0]):
                    return "done", _describe(matches[0])
            return unconfirmed
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, ImportError):
        if sent:
            return unconfirmed
        return "unavailable", "Windows media controls couldn't read the player."


def media_result(
    command,
    *,
    target="",
    excluded=(),
    questions=True,
    active=lambda: True,
    backend=None,
    choices=None,
):
    """Run on a worker for one authorised user request. No global media keys."""
    if command == "resume":
        command = "play"
    if command not in _METHODS and command != "status":
        return "unavailable", "Playing a named recording needs a catalogue integration."
    native = backend is None
    if native:
        if not media_available():
            return (
                "unavailable",
                "Windows media controls are unavailable in this session.",
            )
        from winrt import runtime

        try:
            runtime.init_apartment(runtime.ApartmentType.MULTI_THREADED)
        except OSError:
            return "unavailable", "Windows media controls require a separate worker."
        backend = _WindowsMedia(_name(target))
    try:
        return asyncio.run(
            _operate(
                command,
                _name(target),
                tuple(excluded),
                questions,
                active,
                backend,
                choices,
            )
        )
    finally:
        if native:
            backend.manager = None
            runtime.uninit_apartment()
