"""Exercise actual desktop scheduling with only local fixture windows and players."""

import io
import os
import time
from threading import Event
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
    chat.for_turn = lambda *_args, **_kwargs: chat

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

    def wait(condition, *, timeout=4):
        deadline = time.monotonic() + timeout
        while not condition():
            assert time.monotonic() < deadline, (
                ui.status.get(),
                ui.reply,
                ui.screen.get(),
            )
            root.update()
            time.sleep(0.005)

    def ask(text, *, timeout=4):
        ui.send(spoken=text)
        wait(lambda: ui.status.get() == "Ready", timeout=timeout)
        return ui.reply

    sim.wait = wait
    sim.ask = ask
    try:
        yield sim
    finally:
        ui.close()
        service.close()


def _edit(ui, text):
    ui.editor.delete("1.0", "end")
    ui.editor.insert("end", text)


def _save_note(app):
    # The first vault write includes database setup on the Windows runner.
    # Allow for slow storage only before the timed approval interactions.
    app.ask("Save a note: Keep this", timeout=15)


def _deletion(app):
    _save_note(app)
    ref = app.ui.actions.focus["ref"]
    assert "Delete" in app.ask("Forget that note")
    assert app.ui.actions.pending
    return ref


@pytest.mark.parametrize("route", ["side", "think", "pair", "review", "research"])
def test_desktop_task_buttons_never_forward_or_apply_decisions(app, monkeypatch, route):
    ui = app.ui
    ref = _deletion(app)
    begin = Mock(side_effect=AssertionError)
    monkeypatch.setattr(ui.coordinator, "begin", begin)
    for words in (
        "Cancel",
        "No, thank you.",
        "Yes",
        "Jarvis, please confirm.",
        "Cancel, please!",
        "Use this once",
    ):
        _edit(ui, words)
        ui.task(route)
        assert not ui.actions.pending
        assert not ui.lookup_window or not ui.lookup_window.winfo_exists()
        assert "Deleted" not in app.ask("Yes")
        assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
        assert not app.calls and not begin.called
    assert "Delete" in app.ask("Forget that note")
    _edit(ui, "Yes, please")
    ui.submit_text()
    app.wait(lambda: ui.status.get() == "Ready")
    assert "Deleted" in ui.reply and not app.calls


def test_desktop_replaced_preview_cannot_return_from_worker(app):
    ui = app.ui
    _save_note(app)
    ref = ui.actions.focus["ref"]
    ui.send(spoken="Forget that note")
    completed = ui.messages.get(timeout=3)
    ui.task("think", "")  # An invalid replacement also retires a delayed preview.
    ui.messages.put(completed)
    ui.tick()
    assert not ui.actions.pending
    assert "Deleted" not in app.ask("Yes")
    assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
    assert not app.calls


def test_desktop_draft_and_controls_retire_reviews_but_voice_can_approve(
    app, monkeypatch
):
    ui = app.ui
    ref = _deletion(app)
    monkeypatch.setattr(ui.speaker, "replay", Mock(return_value="Paused"))
    for action in (
        ui.discard_review,
        lambda: ui.playback("pause"),
        ui.stop_screen,
        ui.dismiss_side,
    ):
        action()
        assert not ui.actions.pending
        assert "Deleted" not in app.ask("Yes")
        assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
        assert "Delete" in app.ask("Forget that note")
    tag = ui.listener.stop = Event()
    ui.mode.current(2)
    ui.voice_event(tag, "onset", "")
    ui.voice_event(tag, "voice", "Yes, please.")
    app.wait(lambda: ui.status.get() == "Ready")
    assert "Deleted" in ui.reply and not app.calls


def test_desktop_reviewed_voice_reply_belongs_to_the_displayed_prompt(app):
    ui = app.ui
    ref = _deletion(app)
    ui.review.set(True)

    def dictate_yes():
        ui.mode.current(2)
        tag = ui.listener.stop = Event()
        ui.voice_event(tag, "onset", "")
        ui.voice_event(tag, "voice", "Yes, please.")

    dictate_yes()
    assert "Delete" in app.ask("Forget that note")
    ui.submit_heard()
    assert not ui.actions.pending
    assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
    assert "Delete" in app.ask("Forget that note")
    dictate_yes()
    ui.submit_heard()
    app.wait(lambda: ui.status.get() == "Ready")
    assert "Deleted" in ui.reply and not app.calls


@pytest.mark.parametrize("onset", [False, True])
def test_desktop_unmatched_speech_cannot_confirm_a_later_preview(app, onset):
    ui = app.ui
    ref = _deletion(app)
    tag = ui.listener.stop = Event()
    ui.mode.current(2)
    if onset:
        ui.voice_event(tag, "onset", "")
        assert "Delete" in app.ask("Forget that note")
    ui.voice_event(tag, "voice", "Yes.")
    assert "review changed" in ui.status.get() and not ui.actions.pending
    assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
    assert not app.calls


def _queue_speech(ui, route, words):
    ui.mode.current(0 if route == "dictated" else 2)
    ui.review.set(route == "reviewed")
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "decoding", "")
    ui.listener.emit(tag, "voice", words)


def _deliver_speech(ui, route):
    ui.tick()
    if route == "dictated":
        ui.submit_text()
    elif route == "reviewed":
        ui.submit_heard()


@pytest.mark.parametrize("route", ["direct", "reviewed", "dictated"])
@pytest.mark.parametrize("action", ["delete", "player", "lookup"])
def test_speech_captured_before_the_preview_cannot_gain_approval_during_detection(
    app, monkeypatch, route, action
):
    ui = app.ui
    task = Mock()
    monkeypatch.setattr(ui, "task", task)
    if action == "lookup":
        monkeypatch.setattr(live.research, "available", lambda: True)
        ui.review_lookup("First topic")
        ui.root.update_idletasks()
    elif action == "player":
        assert app.ask("Pause the music") == "Which player?"
    started = time.monotonic()
    if action == "lookup":
        _lookup_entry(ui).insert("end", " with an edit")
        ui.root.update_idletasks()
        words = "Approve this search"
    elif action == "player":
        assert app.ask("Skip this song") == "Which player?"
        words = "Second."
    else:
        ref = _deletion(app)
        words = "Yes."
    monkeypatch.setattr(ui.listener, "onset_at", started, raising=False)
    _queue_speech(ui, route, words)
    _deliver_speech(ui, route)
    assert "review changed" in ui.status.get() and not ui.current_review()
    if action == "delete":
        assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
    assert not app.calls and not task.called
    assert all(target == "music" for _, target in app.commands)


def test_desktop_buffered_audio_requires_display_before_capture(app, captured_yes):
    ui = app.ui
    _save_note(app)
    ref = ui.actions.focus["ref"]
    ui.mode.current(2)

    def display():
        assert "Delete" in app.ask("Forget that note")
        ui.root.update_idletasks()
        assert ui.actions.pending

    fresh = captured_yes(ui.listener, display)
    ui.tick()
    if fresh:
        app.wait(lambda: ui.status.get() == "Ready")
        assert "Deleted" in ui.reply
    else:
        assert "review changed" in ui.status.get()
        assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
    assert not ui.current_review() and not app.calls


def test_desktop_lost_correction_cannot_authorise_deletion(
    app, interrupted_confirmation
):
    ui = app.ui
    ref = _deletion(app)
    ui.root.update_idletasks()
    ui.mode.current(2)
    events = interrupted_confirmation(ui.listener)
    ui.tick()
    assert "voice" not in events and "empty" in events
    assert not app.calls and not ui.current_review()
    assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
    assert ui.mode.current() == 2 and not ui.listener.stop.is_set()


@pytest.mark.parametrize("second", ["please", "unrelated", "new draft"])
def test_appending_fresh_dictation_cannot_authorise_an_earlier_yes(app, second):
    ui = app.ui
    _queue_speech(ui, "dictated", "Yes")
    ui.tick()
    assert ui.dictated == "Yes"
    ref = _deletion(app)
    if second == "new draft":
        _edit(ui, "")
    _queue_speech(ui, "dictated", "Yes" if second == "new draft" else second)
    ui.tick()
    if second == "unrelated":
        _edit(ui, "Yes")
    ui.submit_text()
    if second == "new draft":
        app.wait(lambda: ui.status.get() == "Ready")
        assert "Deleted" in ui.reply
    else:
        assert "review changed" in ui.status.get()
        assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
    assert not app.calls and not ui.current_review()


@pytest.mark.parametrize("route", ["side", "think", "send", "reviewed"])
@pytest.mark.parametrize("edited", [False, True])
def test_speech_before_player_display_cannot_be_forwarded_after_replacement(
    app, monkeypatch, route, edited
):
    ui = app.ui
    original = ui.display_review

    def before_display():
        original()
        if ui.actions.players:
            mode = "reviewed" if route == "reviewed" else "dictated"
            _queue_speech(ui, mode, "Secant" if edited else "Second.")

    with monkeypatch.context() as patch:
        patch.setattr(ui, "display_review", before_display)
        assert app.ask("Pause the music") == "Which player?"
    ui.tick()
    assert (ui.heard.get() if route == "reviewed" else ui.dictated) == (
        "Secant" if edited else "Second."
    )
    ui.discard_proposals()
    if edited:
        if route == "reviewed":
            ui.heard.delete(0, "end")
            ui.heard.insert(0, "Second.")
        else:
            _edit(ui, "Second.")
    monkeypatch.setattr(ui.coordinator, "begin", Mock(side_effect=AssertionError))
    if route in ("side", "think"):
        ui.task(route)
        assert "Cancelled" in ui.status.get()
    else:
        if route == "reviewed":
            ui.submit_heard()
        else:
            ui.submit_text()
        assert "review changed" in ui.status.get()
    assert not app.calls and app.commands == [("pause", "music")]


@pytest.mark.parametrize("route", ["direct", "reviewed", "dictated"])
@pytest.mark.parametrize("action", ["delete", "player"])
@pytest.mark.parametrize("when", ["before adoption", "before display", "after display"])
def test_queued_desktop_speech_requires_an_already_displayed_prompt(
    app, monkeypatch, route, action, when
):
    ui = app.ui
    if action == "delete":
        _save_note(app)
        ref = ui.actions.focus["ref"]
        request, words = "Forget that note", "Yes."
    else:
        assert app.ask("Pause the music") == "Which player?"
        request, words = "Skip this song", "Second."
    original_show = live.client_actions.show_result
    seen = []

    def show(client, result):
        seen.append(result)
        if when == "before adoption":
            _queue_speech(ui, route, words)
        answer = original_show(client, result)
        if when == "before display":
            _queue_speech(ui, route, words)
        return answer

    with monkeypatch.context() as patch:
        patch.setattr(live.client_actions, "show_result", show)
        ui.send(spoken=request)
        app.wait(lambda: bool(seen))
    assert ui.current_review()
    if when == "after display":
        _queue_speech(ui, route, words)
    _deliver_speech(ui, route)
    if when == "after display":
        app.wait(lambda: ui.status.get() == "Ready")
        if action == "delete":
            assert "Deleted" in ui.reply
        else:
            assert app.commands[-1] == ("skip", "Second")
    else:
        assert "review changed" in ui.status.get()
        if action == "delete":
            assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
        else:
            assert app.commands == [("pause", "music"), ("skip", "music")]
    assert not app.calls and not ui.current_review()


@pytest.mark.parametrize("route", ["direct", "reviewed", "dictated"])
@pytest.mark.parametrize("edit", [False, True])
def test_queued_desktop_lookup_approval_is_bound_before_tk_delivery(
    app, monkeypatch, route, edit
):
    ui = app.ui
    monkeypatch.setattr(live.research, "available", lambda: True)
    task = Mock()
    monkeypatch.setattr(ui, "task", task)
    ui.review_lookup("First topic")
    ui.root.update_idletasks()
    _queue_speech(ui, route, "Approve this search")
    if edit:
        _lookup_entry(ui).insert("end", " with an edit")
        ui.root.update_idletasks()
    _deliver_speech(ui, route)
    if edit:
        task.assert_not_called()
        assert "review changed" in ui.status.get()
    else:
        task.assert_called_once_with("research", "First topic")
    assert not app.calls and not ui.current_review()


def test_interrupt_ends_one_shot_dictation_during_decoding(app):
    ui = app.ui
    ui.mode.current(0)
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "decoding", "")
    ui.tick()
    assert ui.mic_label.get() == "Transcribing..."
    ui.cancel_request()
    ui.listener.emit(tag, "voice", "Discard this.")
    ui.tick()
    assert ui.mic_label.get() == "Microphone off"
    assert tag.is_set() and not ui.dictated and not app.calls


@pytest.mark.parametrize("route", ["direct", "reviewed", "dictated"])
@pytest.mark.parametrize("early", [True, False])
def test_queued_desktop_screen_approval_requires_displayed_evidence(
    app, monkeypatch, route, early
):
    ui = app.ui
    preview = ui.context.preview

    def show(review):
        if early:
            _queue_speech(ui, route, "Use this once")
        preview(review)

    monkeypatch.setattr(ui.context, "preview", show)
    ui.session.select(app.window)
    ui.session.store_frame(app.window, ui.session.clock(), jpeg())
    ui.refresh_frames()
    ui.context.snapshot_ready(ui.frame_ids[-1], "What's on my screen?")
    ui.root.update_idletasks()
    assert ui.context.pending and not app.calls
    if not early:
        _queue_speech(ui, route, "Use this once")
    _deliver_speech(ui, route)
    if early:
        assert not app.calls and "review changed" in ui.status.get()
    else:
        app.wait(lambda: ui.status.get() == "Ready")
        assert len(app.calls) == 1 and app.calls[0][2] == jpeg()
    assert not ui.current_review() and not ui.context.pending


@pytest.mark.parametrize("change", ["replace", "edit", "same"])
def test_desktop_search_draft_only_approves_the_reviewed_topic(
    app, monkeypatch, change
):
    ui = app.ui
    monkeypatch.setattr(live.research, "available", lambda: True)
    task = Mock()
    monkeypatch.setattr(ui, "task", task)
    ui.review_lookup("First topic")
    submit_first = ui.submit_lookup
    ui.mode.current(2)
    ui.review.set(True)
    tag = ui.listener.stop = Event()
    ui.voice_event(tag, "onset", "")
    ui.voice_event(tag, "voice", "Approve this search")
    if change == "replace":
        ui.review_lookup("Different topic")
    elif change == "edit":
        _lookup_entry(ui).insert("end", " with an edit")
    ui.submit_heard()
    submit_first()  # A delayed button event cannot reuse the closed preview.
    assert not ui.lookup_window.winfo_exists()
    if change == "same":
        task.assert_called_once_with("research", "First topic")
    else:
        assert "review changed" in ui.status.get()
        task.assert_not_called()


def _lookup_entry(ui):
    return next(
        child
        for child in ui.lookup_window.winfo_children()[0].winfo_children()
        if child.winfo_class() == "TEntry"
    )


def test_desktop_menu_search_and_unavailable_tasks_do_not_reuse_approval(
    app, monkeypatch
):
    ui = app.ui
    ref = _deletion(app)
    forbidden = Mock(side_effect=AssertionError)
    monkeypatch.setattr(ui.coordinator, "begin", forbidden)
    monkeypatch.setattr(live.research, "available", lambda: True)
    ui.review_lookup("synthetic topic")
    assert not ui.actions.pending
    # A decision entered in the reviewed search box must stay local too.
    entry = _lookup_entry(ui)
    entry.delete(0, "end")
    entry.insert(0, "Please, cancel.")
    ui.submit_lookup()
    assert "Delete" in app.ask("Forget that note")
    ui.chat = None
    ui.task("research", "Tidal forces")
    assert not ui.actions.pending
    _edit(ui, "Yes")
    ui.submit_text()
    app.wait(lambda: ui.status.get() == "Ready")
    assert ui.service.read_memory(ref)["body"].strip() == "Keep this"
    assert not app.calls and not forbidden.called


def test_voice_to_verified_player_without_inspecting_game(app, monkeypatch):
    spy = Mock(side_effect=AssertionError)
    monkeypatch.setattr(windows, "foreground", spy)
    assert app.ask("Skip this song") == "Which player?"
    assert "another track" in app.ask("Second")
    assert app.commands == [("skip", "music"), ("skip", "Second")]
    assert not spy.called and not app.frames and not app.calls


@pytest.mark.parametrize("route", ["direct", "review", "draft"])
@pytest.mark.parametrize("replacement", ["none", "skip", "discard"])
def test_spoken_player_choice_belongs_to_original_command(app, route, replacement):
    ui = app.ui
    assert app.ask("Pause the music") == "Which player?"
    tag = ui.listener.stop = Event()
    ui.review.set(route == "review")
    ui.mode.current(0 if route == "draft" else 2)
    ui.voice_event(tag, "onset", "")
    if route != "direct":
        ui.voice_event(tag, "voice", "Second.")
    if replacement == "skip":
        assert app.ask("Skip this song") == "Which player?"
    elif replacement == "discard":
        ui.discard_proposals()
    if route == "direct":
        ui.voice_event(tag, "voice", "Second.")
    elif route == "review":
        ui.submit_heard()
    else:
        ui.submit_text()
    if replacement == "none":
        app.wait(lambda: ui.status.get() == "Ready")
        assert app.commands == [("pause", "music"), ("pause", "Second")]
    else:
        assert "review changed" in ui.status.get()
        assert all(target == "music" for _, target in app.commands)
    assert not app.calls and not ui.actions.players


@pytest.mark.parametrize("route", ["direct", "reviewed", "dictated"])
def test_buffered_player_choice_stays_local_if_the_prompt_closed_before_detection(
    app, monkeypatch, route
):
    ui = app.ui
    assert app.ask("Pause the music") == "Which player?"
    tag = ui.listener.stop = Event()
    ui.review.set(route == "reviewed")
    ui.mode.current(0 if route == "dictated" else 2)
    captured = time.monotonic()
    ui.discard_proposals()
    monkeypatch.setattr(ui.listener, "onset_at", captured, raising=False)
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", "Second.")
    _deliver_speech(ui, route)
    assert "review changed" in ui.status.get()
    assert app.commands == [("pause", "music")] and not app.calls
    if route == "direct":
        ui.listener.onset_at = captured + 1
        ui.listener.emit(tag, "onset", "")
        ui.listener.emit(tag, "voice", "Describe the word second.")
        app.wait(lambda: ui.status.get() == "Ready")
        assert not ui.retired_players and len(app.calls) == 1


@pytest.mark.parametrize("once", [False, True])
def test_missing_capture_time_cannot_reuse_an_old_recording(app, monkeypatch, once):
    ui = app.ui
    ui.mode.current(0 if once else 2)
    tag = ui.listener.stop = Event()
    monkeypatch.setattr(ui.listener, "onset_at", float("-inf"), raising=False)
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "decoding", "")
    ui.listener.emit(tag, "voice", "Save a note: stale audio")
    ui.tick()
    assert not ui.dictated and not ui.service.recall()["results"]
    assert not app.calls
    if once:
        assert tag.is_set() and ui.mic_label.get() == "Microphone off"
    else:
        ui.listener.onset_at = time.monotonic()
        ui.listener.emit(tag, "onset", "")
        ui.listener.emit(tag, "voice", "Save a note: fresh audio")
        app.wait(lambda: ui.actions.focus and ui.status.get() == "Ready")
        assert len(ui.service.recall()["results"]) == 1
        ref = ui.actions.focus["ref"]
        assert ui.service.read_memory(ref)["body"].strip() == "fresh audio"


def test_expired_player_choice_is_not_a_new_model_question(app, monkeypatch):
    assert app.ask("Skip this song") == "Which player?"
    monkeypatch.setattr("brain.capabilities.monotonic", lambda: float("inf"))
    assert "expired" in app.ask("Second")
    assert app.commands == [("skip", "music")] and not app.calls


@pytest.mark.parametrize(
    "when", ["before onset delivery", "during recognition", "queued result"]
)
def test_desktop_interrupt_retires_recognition_but_keeps_listening(app, when):
    ui = app.ui
    tag = ui.listener.stop = Event()
    ui.mode.current(2)
    ui.listener.emit(tag, "onset", "")
    if when != "before onset delivery":
        ui.tick()
    if when == "queued result":
        ui.listener.emit(tag, "voice", "Save a note: before cancel")
    ui.cancel_request()
    if when != "queued result":
        ui.listener.emit(tag, "voice", "Save a note: before cancel")
    ui.tick()
    assert ui.status.get() == "Interrupted"
    assert ui.mode.current() == 2 and not tag.is_set()
    assert not app.calls and not ui.service.recall()["results"]
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", "Save a note: after cancel")
    app.wait(lambda: ui.status.get() == "Ready")
    assert (
        ui.service.read_memory(ui.actions.focus["ref"])["body"].strip()
        == "after cancel"
    )
    assert len(ui.service.recall()["results"]) == 1 and not app.calls


@pytest.mark.parametrize("action", ["Save", "Find", "side", "review"])
def test_player_answers_cannot_be_submitted_as_independent_tasks(
    app, monkeypatch, action
):
    ui = app.ui
    assert app.ask("Pause the music") == "Which player?"
    begin = Mock(side_effect=AssertionError)
    monkeypatch.setattr(ui.coordinator, "begin", begin)
    _edit(ui, "Second")
    if action in ("Save", "Find"):
        ui.send(action)
    else:
        ui.task(action)
    assert not ui.actions.players and not begin.called and not app.calls
    assert not ui.service.recall()["results"] and not ui.lookup_window
    assert app.commands == [("pause", "music")]


@pytest.mark.parametrize("route", ["side", "think", "pair", "review", "research"])
@pytest.mark.parametrize("replace", [False, True])
def test_task_buttons_reject_dictated_choices_after_the_prompt_is_gone(
    app, monkeypatch, route, replace
):
    ui = app.ui
    assert app.ask("Pause the music") == "Which player?"
    tag = ui.listener.stop = Event()
    ui.mode.current(0)
    ui.voice_event(tag, "onset", "")
    ui.voice_event(tag, "voice", "Second.")
    assert ui.dictated == "Second." and ui.dictated_review is ui.actions.players
    if replace:
        ref = _deletion(app)
    else:
        ui.discard_proposals()
    begin = Mock(side_effect=AssertionError)
    monkeypatch.setattr(ui.coordinator, "begin", begin)
    monkeypatch.setattr(live.research, "available", lambda: True)
    ui.task(route)
    assert "Cancelled" in ui.status.get() and not ui.current_review()
    assert not begin.called and not app.calls and not ui.lookup_window
    assert app.commands == [("pause", "music")]
    if replace:
        assert ui.service.read_memory(ref)["body"].strip() == "Keep this"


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
