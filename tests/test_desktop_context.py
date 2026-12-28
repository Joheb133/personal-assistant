"""Exercise actual desktop scheduling with only local fixture windows and players."""

import io
import os
import time
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain import live, windows
from brain.live_session import Window
from brain.memory import MemoryService

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows desktop")


def jpeg():
    from PIL import Image, ImageDraw

    f = io.BytesIO()
    with Image.new("RGB", (300, 140), "red") as im:
        ImageDraw.Draw(im).rectangle((10, 20, 110, 80), fill="blue")
        im.save(f, "JPEG")
    return f.getvalue()


@pytest.fixture
def app(monkeypatch, tmp_path, desktop):
    import tkinter as tk

    monkeypatch.delenv("AI_TEACHER_PRACTICE", raising=False)
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    root = tk.Toplevel(desktop)
    root.withdraw()
    service = MemoryService(tmp_path / "vault", tmp_path / "brain.db", {})
    sim = SimpleNamespace(
        window=Window(32, 47, "game.exe", "Private title"),
        calls=[],
        frames=0,
        commands=[],
    )

    def stream(question, history, image, stopped, **kw):
        sim.calls.append((question, history, image))
        yield "A blue rectangle on red."

    chat = SimpleNamespace(cloud=True, quick=None, model="test", stream=stream)

    def grab(handle):
        assert handle == 32
        sim.frames += 1
        return jpeg()

    def media(command, *, choices, target, active, **kw):
        assert active()
        sim.commands.append((command, target))
        if target == "music":
            choices.extend(["First", "Second"])
            return "pending", "Which player?"
        return "done", "Playing another track."

    monkeypatch.setattr(live, "grab", grab)
    monkeypatch.setattr(windows, "foreground", lambda excluded: sim.window)
    monkeypatch.setattr(windows, "identify", lambda handle, excluded=(): sim.window)
    monkeypatch.setattr(windows, "media_available", lambda: True)
    monkeypatch.setattr(windows, "media_result", media)
    ui = sim.ui = live.Client(root, service, chat, ["secret.exe"])

    def wait(condition):
        deadline = time.monotonic() + 4
        while not condition():
            assert time.monotonic() < deadline, (
                ui.status.get(),
                ui.reply,
                ui.screen.get(),
            )
            root.update()
            time.sleep(0.005)

    def ask(text):
        ui.send(spoken=text)
        wait(lambda: ui.status.get() == "Ready")
        return ui.reply

    sim.wait = wait
    sim.ask = ask
    try:
        yield sim
    finally:
        ui.close()
        service.close()


def test_voice_to_verified_player_without_inspecting_game(app, monkeypatch):
    spy = Mock(side_effect=AssertionError)
    monkeypatch.setattr(windows, "foreground", spy)
    assert app.ask("Skip this song") == "Which player?"
    assert "another track" in app.ask("Second")
    assert app.commands == [("skip", "music"), ("skip", "Second")]
    assert not spy.called and not app.frames and not app.calls


def test_speech_toggle_and_only_reviewed_lookup_can_be_approved(app, monkeypatch):
    ui = app.ui
    monkeypatch.setattr(ui.speaker, "feed", Mock())
    app.ask("Read your answers aloud")
    assert ui.speak.get()
    app.ask("Mute yourself")
    assert not ui.speak.get()
    monkeypatch.setattr(live.research, "available", lambda: True)
    ui.review_lookup("synthetic topic")
    capture = Mock()
    monkeypatch.setattr(ui, "task", capture)
    ui.send(spoken="Approve this search")
    capture.assert_called_once_with("research", "synthetic topic")
    ui.review_lookup("second topic")
    ui.send(spoken="Cancel")
    assert capture.call_count == 1 and not ui.lookup_window.winfo_exists()
    ui.send(spoken="Pause all")
    assert not ui.session.turn and not ui.context.pending and not app.calls


def test_replay_review_is_scoped_expires_and_stops(app):
    ui = app.ui
    ui.window_seconds.set(30)
    assert "wasn't following" in app.ask("What just happened?")
    assert "game.exe" in app.ask("Watch this window")
    app.wait(lambda: ui.frame_ids)
    assert ui.session.ttl.total_seconds() == 30
    assert "outside" in app.ask("What happened 10 seconds ago?")
    assert "preview" in app.ask("Which car just went past?")
    assert ui.context.pending and not app.calls
    app.ask("Use this once")
    assert len(app.calls) == 1
    prompt, history, image = app.calls[0]
    assert image == jpeg() and not history and "Private title" not in prompt
    assert "before the question" in prompt
    assert not ui.session.history and not ui.context.pending
    assert "preview" in app.ask("What just happened?")
    app.window = Window(32, 99, "another.exe", "Changed")
    ui.context.approve()
    assert "expired" in ui.status.get() and len(app.calls) == 1
    ui.stop_screen()
    assert ui.context.replay.size == 0 and not ui.frame_ids and not ui.next_sample


def test_snapshot_is_local_until_review_and_no_late_transfers(app):
    ui = app.ui
    ui.send(spoken="What's on my screen?")
    app.wait(lambda: ui.context.pending)
    assert not app.calls
    ui.pause()
    ui.context.approve()
    assert not app.calls and not ui.context.pending and not ui.frame_ids
    app.window = Window(32, 47, "secret.exe", "Excluded")
    assert "excluded" in app.ask("Watch this window").lower()
    assert app.frames == 1


def test_shared_scene_retains_only_an_explicit_attributed_outcome(app):
    ui = app.ui
    app.ask("Watch this game")
    app.wait(lambda: ui.frame_ids)
    app.ask("What just happened?")
    app.ask("Use this once")
    assert not ui.service.recall()["results"]
    assert "Saved" in app.ask("Save this scene as a game idea")
    ref = ui.actions.focus["ref"]
    record = ui.service.read_memory(ref)
    assert record["kind"] == "idea" and record["origin"] == "shared discussion"
    assert (
        "rectangle" in record["body"] and "Assistant interpretation" in record["body"]
    )
    assert "game.exe" in record["locator"]
    assert "Private title" not in str(record) and "chronological" not in record["body"]
    project = ui.service.capture_memory("Tile game", kind="project")
    assert "Tile game" in app.ask("Link that idea to my project Tile game")
    assert "Linked" in app.ask("yes")
    ui.pause()
    assert ui.context.replay.size == 0 and not ui.actions.outcome
    from contextlib import closing

    with closing(MemoryService(ui.service.root, ui.service.db_path, {})) as restarted:
        restarted.reindex_memories()
        assert restarted.read_memory(project["ref"])["links"][0]["ref"] == ref
        assert restarted.recall("rectangle")["results"][0]["ref"] == ref
        restarted.revise_memory(ref, "forget")
        restarted.reindex_memories()
        assert not restarted.read_memory(project["ref"])["links"]
        assert not restarted.recall("rectangle")["results"]
