"""Fixture windows and transport sessions only. Never read or operate real players."""

import os
from dataclasses import replace
from types import SimpleNamespace

import pytest

from brain import windows
from brain.windows import MediaSession, media_result


def test_foreground_identity_exclusions_and_focus_races(monkeypatch):
    gui = pytest.importorskip("win32gui")
    process = pytest.importorskip("win32process")
    monkeypatch.delenv("AI_TEACHER_PRACTICE", raising=False)
    captions = []
    monkeypatch.setattr(gui, "GetForegroundWindow", lambda: 3)
    monkeypatch.setattr(gui, "IsWindowVisible", lambda handle: True)
    monkeypatch.setattr(gui, "IsIconic", lambda handle: False)
    monkeypatch.setattr(gui, "GetWindowText", lambda h: captions.append(h) or "Course")
    monkeypatch.setattr(
        process, "GetWindowThreadProcessId", lambda h: (1, os.getpid() + 10)
    )
    monkeypatch.setattr(windows, "_executable", lambda pid: "Sample.EXE")
    with pytest.raises(ValueError):
        windows.foreground(["sample.exe"])
    assert not captions
    win = windows.foreground()
    assert win.handle == 3 and win.title == "Course"
    focus = iter([3, 5])
    monkeypatch.setattr(gui, "GetForegroundWindow", lambda: next(focus))
    with pytest.raises(ValueError):
        windows.foreground()
    owners = iter([(1, os.getpid() + 10), (2, os.getpid() + 10)])
    monkeypatch.setattr(process, "GetWindowThreadProcessId", lambda h: next(owners))
    assert windows.identify(3) is None
    assert captions == [3, 3]


def test_practice_never_uses_desktop_or_native_playback(monkeypatch):
    monkeypatch.setenv("AI_TEACHER_PRACTICE", "1")
    assert windows.identify(10) is None
    with pytest.raises(ValueError, match="practice"):
        windows.foreground()
    assert not windows.media_available()
    assert media_result("pause")[0] == "unavailable"


class Fixture:
    def __init__(self, *players, second=None, effect=None):
        self.players = players
        self.second = second
        self.effect = effect
        self.requests = []
        self.scans = 0

    async def sessions(self, excluded):
        self.scans += 1
        if self.scans == 2 and self.second is not None:
            return self.second
        return self.players

    async def submit(self, handle, command):
        self.requests.append((handle, command))
        if isinstance(self.effect, Exception):
            raise self.effect
        if self.effect:
            self.players = [self.effect]
        else:
            self.players = []
        return self.effect is not False


song = MediaSession(
    object(),
    "Sound.SoundPlayer_test!App",
    "Track A",
    "music",
    frozenset({"play", "pause", "previous", "skip"}),
    "playing",
    "Band",
    92,
)
video = replace(song, handle=object(), app="Streaming.exe", kind="video")
other = replace(song, handle=object(), app="Player.exe")


@pytest.mark.parametrize(
    "command, before, after",
    [
        ("skip", song, replace(song, title="Track B")),
        ("previous", song, replace(song, title="Track C")),
        ("pause", song, replace(song, state="paused")),
        ("resume", replace(song, state="paused"), song),
    ],
)
def test_select_music_independent_of_foreground(command, before, after):
    backend = Fixture(video, before, effect=after)
    status, summary = media_result(command, target="music", backend=backend)
    assert status == "done" and after.title in summary
    assert backend.requests == [
        (song.handle, "play" if command == "resume" else command)
    ]


def test_ambiguous_needs_explicit_resolution_and_status_never_operates():
    backend = Fixture(song, other, effect=replace(other, title="Track B"))
    assert media_result("skip", backend=backend)[0] == "pending"
    status, text = media_result("skip", questions=False, backend=backend)
    assert status == "failed" and "?" not in text
    assert (
        media_result("skip", target="Player", excluded=["player.exe"], backend=backend)[
            0
        ]
        == "unavailable"
    )
    assert (
        media_result(
            "status",
            target="SoundPlayer",
            excluded=["soundplayer.exe"],
            backend=backend,
        )[0]
        == "unavailable"
    )
    status, text = media_result("status", target="SoundPlayer", backend=backend)
    assert status == "done" and "1:32" in text
    assert not backend.requests
    assert media_result("skip", target="Player", backend=backend)[0] == "done"
    assert backend.requests == [(other.handle, "skip")]


def test_packaged_player_supplies_current_choices_for_one_followup():
    spotify = replace(song, app="SpotifyAB.SpotifyMusic_test!Spotify")
    backend = Fixture(spotify, other, effect=replace(spotify, title="Song B"))
    choices = []
    assert (
        media_result("skip", backend=backend, choices=choices, questions=False)[0]
        == "failed"
    )
    assert not choices
    assert media_result("skip", backend=backend, choices=choices)[0] == "pending"
    assert choices == ["Player", "Spotify"]
    assert not backend.requests
    assert media_result("skip", backend=backend, target="spotify")[0] == "done"
    assert backend.requests == [(spotify.handle, "skip")]


@pytest.mark.parametrize(
    "second",
    [
        (),
        (song, other),
        (replace(song, title="Track B"),),
        (replace(song, handle=object()),),
        (replace(song, supported=frozenset()),),
    ],
)
def test_identity_and_capabilities_checked_before_execution(second):
    backend = Fixture(song, second=second)
    assert media_result("skip", backend=backend)[0] == "cancelled"
    assert not backend.requests


def test_revoke_permission_between_reads():
    backend = Fixture(song)
    assert (
        media_result("skip", backend=backend, active=lambda: backend.scans < 2)[0]
        == "cancelled"
    )
    assert not backend.requests


@pytest.mark.parametrize(
    "effect, outcome",
    [
        (TimeoutError(), "submitted"),
        (None, "submitted"),
        (False, "failed"),
        (other, "submitted"),
        (song, "submitted"),
    ],
)
def test_never_retry_or_claim_an_unverified_skip(effect, outcome, monkeypatch):
    async def instant(_):
        return

    monkeypatch.setattr(windows.asyncio, "sleep", instant)
    backend = Fixture(song, effect=effect)
    assert media_result("skip", backend=backend)[0] == outcome
    assert backend.requests == [(song.handle, "skip")]


def test_no_catalogue_or_unsupported_action():
    backend = Fixture(replace(song, supported=frozenset()))
    assert media_result("catalogue", backend=backend)[0] == "unavailable"
    assert media_result("skip", backend=backend)[0] == "unavailable"
    assert not backend.requests


def test_projected_windows_api_shape_with_fake_manager():
    pytest.importorskip("winrt.windows.media.control")
    calls = []

    class Player:
        source_app_user_model_id = "Player.exe"

        def get_playback_info(self):
            return SimpleNamespace(
                playback_status=SimpleNamespace(name="PLAYING"),
                playback_type=SimpleNamespace(name="MUSIC"),
                controls=SimpleNamespace(
                    is_play_enabled=False,
                    is_pause_enabled=True,
                    is_next_enabled=True,
                    is_previous_enabled=True,
                ),
            )

        def get_timeline_properties(self):
            return None

        async def try_get_media_properties_async(self):
            return SimpleNamespace(title="B" if calls else "A", artist="Band")

        async def try_skip_next_async(self):
            calls.append(1)
            return True

    player = Player()
    blocked = SimpleNamespace(source_app_user_model_id="Excluded.exe")
    backend = windows._WindowsMedia()
    backend.manager = SimpleNamespace(get_sessions=lambda: [blocked, player])
    status, text = media_result(
        "skip", backend=backend, target="music", excluded=["excluded.exe"]
    )
    assert calls == [1] and status == "done" and "B by Band" in text
