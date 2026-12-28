"""A reviewed reminder can keep a submitted thought without a finished answer."""

import os
import time
from dataclasses import replace
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest

from brain import lesson, worker
from brain.client_actions import contextual_turn
from brain.library import digest
from brain.live_session import LiveSession, LocalChat, Observation
from brain.memory import MemoryService
from brain.task_evidence import POLICY, Exchange, fingerprint
from scripts.lesson_replay import CASES, EVENING, TASK

REASON, QUESTION, FEEDBACK = CASES["press"]
REQUEST = f"I want to {TASK} tomorrow, can you add that to my vault as a task?"
WORDS = f"Unselected-learner. {REASON} {QUESTION}\n\n{REQUEST}"
REPLY = f"{FEEDBACK} Unselected-tutor."
CHOSEN = {"reasoning": REASON, "question": QUESTION}
LATER = EVENING + timedelta(seconds=8)


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    with patch("socket.create_connection", side_effect=AssertionError):
        service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
        try:
            yield service
        finally:
            service.close()


def submission(text=WORDS, **changes):
    return Observation(
        origin="keyboard",
        modality="text",
        text=text,
        timestamp=EVENING,
        session_id="session",
        event_id="accepted",
        turn_id="turn",
    ).model_copy(update=changes)


def discussion(text=WORDS):
    return Exchange.from_submission(submission(text), pilot=True)


@pytest.mark.parametrize("with_feedback", [True, False])
def test_one_write_retry_and_fresh_index_even_when_ack_lost(
    lib, tmp_path, with_feedback
):
    turn = discussion()
    chosen = CHOSEN.copy()
    if with_feedback:
        turn = turn.answered(REPLY, at=LATER)
        chosen["feedback"] = FEEDBACK
    with (
        patch.object(worker, "enqueue", side_effect=OSError("lost acknowledgement")),
        pytest.raises(OSError),
    ):
        lib.save_lesson_task(turn, **chosen)
    (file,) = list(lib.root.rglob("*.md"))
    persisted = file.read_text(encoding="utf-8")
    assert REASON.split()[0] in persisted and "Unselected-" not in persisted
    assert "add that to my vault" not in persisted
    assert ("completed-reply" in persisted) == with_feedback
    assert digest(REPLY) not in persisted or with_feedback
    task = lib.save_lesson_task(turn, **chosen)
    assert lib.save_lesson_task(turn, **chosen) == task
    assert worker.control(lib.db_path)["counts"] == {"queued": 1}
    assert worker.run_one(lib, lib.db_path, idle_seconds=0) == "done"
    new = MemoryService(lib.root, tmp_path / "new.db", {})
    try:
        assert new.reindex_memories()["documents"] == 1
        ref = task["ref"]
        before = new.read_memory(ref)
        assert before["until"] == turn.reminder().until and before["body"] == TASK
        data = before["lesson"]
        assert data["prepared"] and data["policy"] == POLICY and data["source"] == ref
        assert data["events"][0] == {
            "id": "accepted",
            "speaker": "learner",
            "time": EVENING.isoformat(),
            "source": "keyboard",
            "revision": digest(WORDS),
        }
        assert data["source_revision"] == fingerprint(data["events"])
        if with_feedback:
            assert data["tutor_feedback"] == FEEDBACK
            assert data["events"][1] == {
                "id": fingerprint(["accepted", "tutor"]),
                "speaker": "tutor",
                "time": LATER.isoformat(),
                "source": "completed-reply",
                "revision": digest(REPLY),
            }
        else:
            assert data["tutor_feedback"] is None and len(data["events"]) == 1
            turn = turn.answered(REPLY, at=LATER)
        assert new.save_lesson_task(turn, **chosen)["ref"] == ref
        assert before == new.read_memory(ref)
        assert not new.get_briefing()["study"]
        assert not worker.control(new.db_path)["recent"]
        assert "Unselected-" not in str(new.recall(TASK))
    finally:
        new.close()
    assert not any(
        b"Unselected-" in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()
    )


@pytest.mark.parametrize(
    "change", ["resolve", "remove", "correct", "forget", "archive", "external"]
)
def test_stale_resubmission_cannot_restore_previous_words(lib, change):
    turn = discussion().answered(REPLY, at=LATER)
    args = dict(**CHOSEN, feedback=FEEDBACK)
    task = lib.save_lesson_task(turn, **args)
    ref = task["ref"]
    if change in ("resolve", "remove"):
        lib.edit_lesson(ref, task["revision"], change)
        if change == "resolve":
            data = lib.read_memory(ref)["lesson"]
            assert len(data["events"]) == 1 and not data["tutor_feedback"]
            assert digest(REPLY) not in str(data)
    elif change == "external":
        file = Path(lib.read_memory(ref)["path"])
        file.write_text(
            file.read_text(encoding="utf-8").replace("press", "forge"), encoding="utf-8"
        )
    else:
        lib.revise_memory(ref, change, body="Updated words")
    with patch.object(lib, "_sync"), pytest.raises(ValueError):
        lib.save_lesson_task(turn, **args)
    lib.reindex_memories()
    with pytest.raises(ValueError):
        lib.save_lesson_task(turn, **args)
    assert len(list((lib.root / "memories").rglob("*.md"))) == int(change != "forget")


def test_same_event_cannot_bind_different_selection_or_task(lib):
    turn = discussion()
    task = lib.save_lesson_task(turn, **CHOSEN)
    with pytest.raises(ValueError):
        lib.save_lesson_task(turn, reasoning="printing press")
    with pytest.raises(ValueError):
        lib.save_lesson_task(discussion(WORDS.replace(TASK, "study optics")), **CHOSEN)
    other = lib.save_lesson_task(discussion().answered(REPLY, at=LATER), **CHOSEN)
    assert task == other
    new = lib.save_lesson_task(replace(turn, event="another"), **CHOSEN)
    assert new["ref"] != task["ref"]
    assert lib.read_memory(task["ref"])["lesson"]["learner_explanation"] == REASON


@pytest.mark.parametrize(
    "prefix",
    [
        'The source said "I keep a copy."',
        "“I keep a copy.”",
        "'I keep a copy.'",
        "> I keep a copy.",
        "According to the book, I keep a copy.",
        "The author says I keep a copy.",
        "Assistant: I keep a copy.",
        "Article:\nI keep a copy.",
        "‘I keep a copy.’",
        "\x60\x60\x60text\nI keep a copy.\n\x60\x60\x60",
        "You said I keep a copy.",
    ],
)
def test_highlighting_inside_a_quote_does_not_make_it_mine(lib, prefix):
    turn = discussion(prefix + "\n" + REQUEST)
    assert turn.reminder() is None
    with pytest.raises(ValueError):
        lib.save_lesson_task(turn, reasoning="I keep a copy.")
    with pytest.raises(ValueError):
        turn.select(reasoning="I keep a copy.")
    with pytest.raises(ValueError):
        discussion().answered(prefix).select(
            reasoning=REASON, feedback="I keep a copy."
        )
    assert not lib.lesson_tasks()


@pytest.mark.parametrize(
    "changes",
    [
        {"final": False},
        {"attachment": "frame"},
        {"kind": "quote"},
        {"origin": "keyboard", "modality": "screen"},
        {"origin": "t3"},
        {"origin": "background", "modality": "voice"},
        {"origin": "local-whisper", "modality": "voice"},
        {"origin": "assistant"},
        {"locator": "captions"},
        {"retention": "save"},
    ],
)
def test_reject_ineligible_inputs(changes):
    with pytest.raises(ValueError):
        Exchange.from_submission(submission(**changes), pilot=True)


def test_pilot_off_or_unbound_and_cancelled_turns(lib):
    session = LiveSession([])
    turn = session.begin()
    note = submission(session_id=session.id, turn_id=turn.id)
    turn.stopped.set()
    assert not session.accept(note)
    session.interrupt()
    assert not session.accept(note)
    for exchange in (
        Exchange.from_submission(note),
        discussion(REQUEST),
        discussion(WORDS + "\n" + REQUEST),
        discussion(WORDS + " Never mind, cancel that."),
        discussion(REASON),
    ):
        assert not exchange.reminder()
        with pytest.raises(ValueError):
            lib.save_lesson_task(exchange, **CHOSEN)
    for args in (
        {},
        {"reasoning": REQUEST},
        {"reasoning": TASK},
        {**CHOSEN, "feedback": FEEDBACK},
    ):
        with pytest.raises(ValueError):
            lib.save_lesson_task(discussion(), **args)
    assert not lib.lesson_tasks()


def test_answer_has_one_completion_time_and_cannot_predate_submission(lib):
    turn = discussion()
    before = turn.answered(REPLY, at=EVENING - timedelta(seconds=1))
    with pytest.raises(ValueError):
        lib.save_lesson_task(before, **CHOSEN, feedback=FEEDBACK)
    assert not lib.lesson_tasks()
    completed = turn.answered(REPLY, at=LATER)
    assert completed.answered(REPLY) == completed
    assert completed.answered("Later local review prompt") == completed
    assert completed.select(**CHOSEN) == turn.select(**CHOSEN)


def test_old_checkpoints_stay_readable_and_damaged_events_fail_closed():
    task = {"ref": "personal:abc", "title": TASK, "body": TASK, "status": "saved"}
    data = discussion().answered(REPLY, at=LATER).select(**CHOSEN, feedback=FEEDBACK)
    data["task"] = lesson.binding(task)
    data["events"][1]["speaker"] = "learner"
    data["source_revision"] = fingerprint(data["events"])
    assert not lesson.checkpoint(task, {**data, "checksum": fingerprint(data)})
    del data["events"], data["policy"]
    old = lesson.checkpoint(task, {**data, "checksum": fingerprint(data)})
    assert old["policy"] == "legacy-selection" and not old["events"]


def test_cut_short_output_cannot_look_completed():
    response = BytesIO(
        b'{"message":{"content":"Half"},"done":true,"done_reason":"length"}\n'
    )
    response.status = 200
    with pytest.raises(ValueError, match="ran out"):
        list(LocalChat._read(response, Event()))
    response = BytesIO(
        b'{"message":{"content":"Half"},"done":true,"done_reason":"cancelled"}\n'
    )
    response.status = 200
    with pytest.raises(ValueError, match="stopped"):
        list(LocalChat._read(response, Event()))
    with pytest.raises(ValueError, match="too long"):
        list(contextual_turn(["Half", "@suggest " + "x" * 17000], None, WORDS, Event()))


@pytest.fixture
def ui(lib, desktop, monkeypatch):
    import tkinter as tk

    from brain.live import Client

    model = LocalChat("fake")
    calls = []

    def answer(prompt, history, image, stopped, style):
        calls.append((prompt, history))
        yield REPLY

    monkeypatch.setattr(model, "_stream", answer)
    window = tk.Toplevel(desktop)
    window.geometry("+10000+10000")
    client = Client(window, lib, model, [])
    window.update()
    try:
        yield client, calls
    finally:
        client.close()


def wait(client, until=lambda c: c.status.get() == "Ready"):
    deadline = time.monotonic() + 6
    while not until(client):
        assert time.monotonic() < deadline, client.status.get()
        client.root.update()
        time.sleep(0.01)


def mode(client, value):
    client.lessons()
    panel = client.lesson_panel
    panel.mode.set(value)
    with patch("brain.lesson_panel.messagebox.askokcancel", return_value=True):
        panel.change_mode()
    if client.lesson_panel:
        panel.close()
    assert client.lesson_mode == value


def submit(client):
    client.editor.insert("1.0", WORDS)
    client.submit_text()


def highlight(panel, key, phrase):
    widget = panel.feedback if key == "feedback" else panel.words
    index = widget.search(phrase, "1.0", exact=True)
    assert index
    widget.tag_remove("sel", "1.0", "end")
    widget.tag_add("sel", index, f"{index}+{len(phrase)}c")
    panel.pick(key)
    assert panel.selected[key] == phrase


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop")
@pytest.mark.parametrize("outcome", ["answered", "interrupted", "failed", "no-model"])
def test_desktop_save_from_submission_locally_with_optional_completed_reply(
    ui, lib, outcome
):
    client, calls = ui
    assert client.lesson_mode == "manual"
    mode(client, "pilot")
    if outcome == "no-model":
        client.chat = None
    if outcome in ("interrupted", "failed"):

        def incomplete(prompt, history, image, stopped, style):
            calls.append((prompt, history))
            yield "Never keep this partial response."
            if outcome == "interrupted":
                stopped.wait(6)
                yield "Stale response."
            raise ValueError("Cut short.")

        client.chat._stream = incomplete
    submit(client)
    if outcome == "interrupted":
        wait(client, lambda c: "partial" in c.reply)
        client.cancel_request()
    elif outcome == "failed":
        wait(client, lambda c: "Cut short" in c.status.get())
    elif outcome == "no-model":
        wait(client)
        assert "Open Lessons" in client.reply
    else:
        wait(client)
    assert not lib.lesson_tasks()
    assert "Review task" in client.lesson_button.cget("text")
    client.editor.insert("end", "Not submitted.")
    client.lessons()
    panel = client.lesson_panel
    assert not client.actions.pending
    panel.plan.invoke()
    assert panel.reminder.body == TASK and not panel.selected
    assert panel.reminder.until
    assert "Not submitted" not in panel.words.get("1.0", "end")
    assert REQUEST not in panel.words.get("1.0", "end")
    panel.save.invoke()
    assert not lib.lesson_tasks()
    highlight(panel, "reasoning", REASON)
    highlight(panel, "question", QUESTION)
    if outcome == "answered":
        assert "briefing" not in panel.feedback.get("1.0", "end")
        highlight(panel, "feedback", FEEDBACK)
    else:
        assert panel.feedback.get("1.0", "end").strip() == "No completed tutor answer."
    panel.save.invoke()
    assert client.lesson_panel is None and client.lesson_exchange is None, (
        panel.message.get()
    )
    (task,) = lib.lesson_tasks()
    saved = lib.read_memory(task["ref"])
    assert task["title"] == TASK and saved["until"] == panel.reminder.until
    assert saved["lesson"]["learner_explanation"] == REASON
    assert saved["lesson"]["tutor_feedback"] == (
        FEEDBACK if outcome == "answered" else None
    )
    assert "partial" not in Path(saved["path"]).read_text(encoding="utf-8")
    assert not lib.get_briefing()["study"] and len(calls) == int(outcome != "no-model")
    client.pause()
    assert client.lesson_mode == "manual"


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop")
@pytest.mark.parametrize("decision", ["yes", "cancel", "no", "skip"])
def test_existing_review_never_keeps_excerpts_or_leaves_duplicate_offer(
    ui, lib, decision
):
    client, _ = ui
    mode(client, "pilot")
    submit(client)
    wait(client)
    assert client.lesson_exchange.reminder() and client.actions.pending
    client.send(spoken=decision)
    wait(client)
    assert not client.lesson_exchange.reminder()
    assert len(lib.lesson_tasks()) == int(decision == "yes")
    if decision == "yes":
        assert "lesson" not in lib.read_memory(client.actions.focus["ref"])


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop")
def test_private_boundary_and_voice_review(ui, lib):
    client, calls = ui
    mode(client, "pilot")
    client.send(spoken=WORDS)
    wait(client)
    assert not client.lesson_exchange
    client.heard.insert(0, WORDS)
    client.submit_heard()
    wait(client)
    assert client.lesson_exchange.origin == "reviewed-voice"
    assert client.lesson_exchange.reminder()
    client.lessons()
    panel = client.lesson_panel
    panel.plan.invoke()
    highlight(panel, "reasoning", REASON)
    client.pause()
    assert not client.lesson_exchange and not client.lesson_panel
    mode(client, "private")
    submit(client)
    wait(client)
    assert not client.lesson_exchange and not client.actions.outcome
    assert "Private" in client.lesson_button.cget("text")
    client.pause()
    assert client.lesson_mode == "private"
    mode(client, "pilot")
    assert not client.lesson_exchange and not client.session.history
    assert not lib.lesson_tasks()
    submit(client)
    wait(client)
    assert not calls[-1][1]
    mode(client, "manual")
    assert not client.lesson_exchange
    submit(client)
    wait(client)
    assert client.lesson_exchange and not client.lesson_exchange.reminder()
    assert not lib.lesson_tasks()


def test_evidence_comparison_replays_identical_titles_without_network(
    tmp_path, monkeypatch
):
    from brain.plan_chat import PlanChat
    from scripts import evidence_replay as simulation

    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.setattr(simulation, "SUBJECTS", {"scale": simulation.SUBJECTS["scale"]})
    monkeypatch.setattr(simulation, "COUNT", len(simulation.STATES))
    chat = PlanChat(None, None, "offline")
    with patch("socket.create_connection", side_effect=AssertionError):
        results = list(simulation.replay(tmp_path, simulation.COUNT, chat))
    assert len(results) == simulation.COUNT and not chat.budget.requests
    assert {r["case"] for r in results} == {
        "1-scale-" + state for state in simulation.STATES
    }


def send_local(client, text):
    client.editor.delete("1.0", "end")
    client.editor.insert("1.0", text)
    client.submit_text()
    wait(client)


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop")
def test_conversation_controls_clear_discussion_and_disable_implicit_lookup(ui, lib):
    client, calls = ui
    mode(client, "pilot")
    submit(client)
    wait(client)
    assert client.lesson_exchange and client.session.history
    send_local(client, "Pause memory")
    assert client.memory_paused and lib.memory_state()[0]
    assert not client.session.history and not client.lesson_exchange
    assert "Paused" in client.lesson_button.cget("text")
    send_local(client, "Memory status")
    assert "Automatic capture is off" in client.reply and len(calls) == 1
    with patch.object(lib, "recall", side_effect=AssertionError):
        client.add_memories.set(True)
        send_local(client, "Teach me about tides")
        assert not client.lesson_exchange and not client.actions.outcome
        send_local(client, "Start a private session")
        send_local(client, "Resume memory")
        assert client.lesson_mode == "private" and not client.memory_paused
        client.add_memories.set(True)
        send_local(client, "Explain privatecanary")
        assert not client.lesson_exchange and not client.actions.outcome
        send_local(client, "End private session")
        assert client.lesson_mode == "manual" and not client.session.history
        send_local(client, "Help me understand waves")
        assert not calls[-1][1] and "privatecanary" not in str(calls[-1])
    assert len(calls) == 4 and not lib.lesson_tasks()


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop")
@pytest.mark.parametrize("how", ["local", "other", "disk"])
def test_no_stale_echo_or_playback_after_note_withdrawal(ui, lib, how):
    client, calls = ui
    note = lib.capture_memory("Windmills are powered by periwinklecanary")
    client.add_memories.set(True)
    send_local(client, "What powers windmills?")
    assert "periwinklecanary" in calls[-1][0]
    assert REPLY in str(client.session.history)
    client.add_memories.set(False)
    if how == "local":
        send_local(client, "Find my notes about windmills")
        send_local(client, "Forget that note")
        assert client.actions.pending
        send_local(client, "yes")
        assert not client.session.history and not client.actions.focus
    elif how == "other":
        second = MemoryService(lib.root, lib.db_path, {})
        second.revise_memory(note["ref"], "correct", "Windmills use wind.")
        second.close()
    else:
        path = Path(lib.read_memory(note["ref"])["path"])
        path.write_text(path.read_text().replace("periwinklecanary", "wind"))
    send_local(client, "Teach me a new subject")
    assert len(calls) == 2
    assert not calls[-1][1] and "periwinklecanary" not in str(calls[-1])
    assert REPLY not in str(calls[-1])


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop")
@pytest.mark.parametrize(("kind", "category"), [("interest", 1), ("note", 2)])
def test_desktop_update_and_inspect_a_subject_locally(ui, lib, kind, category):
    client, calls = ui
    body = "Original prose should stay private."
    ref = lib.capture_memory(body, title="Cache", kind=kind)["ref"]

    def choose():
        client.lessons()
        panel = client.lesson_panel
        panel.kind.current(category)
        panel.refresh()
        panel.chooser.current(0)
        panel.select()
        assert panel.item.ref == ref
        return panel

    old = "I think all keys are rebuilt at each step."
    new = "Earlier keys can be reused."
    for i, words in enumerate((old, new)):
        send_local(client, words)
        panel = choose()
        panel.attach.invoke()
        highlight(panel, "reasoning", words)
        if i:
            panel.update_choice.current(1)
        panel.save.invoke()
        if not i:
            panel.close()
        else:
            assert not client.lesson_panel
            assert client.actions.focus["ref"] == ref
            assert not client.session.history
            pending = choose()
            pending.history.invoke()
            assert "pending" in pending.caption.get()
            text = pending.preview.get("1.0", "end")
            assert text.index(old) < text.index(new) and "Superseded" not in text
            pending.close()
        assert worker.run_one(lib, lib.db_path, idle_seconds=0) == "done"
    panel = choose()
    assert body not in panel.item.preview() and old not in panel.item.preview()
    assert new in panel.item.preview()
    panel.share.set(True)
    panel.history.invoke()
    history = panel.preview.get("1.0", "end")
    assert history.index(old) < history.index(new)
    assert "Superseded" in history and "Your correction" in history
    assert not panel.share.get() and panel.start.instate(["disabled"])
    assert panel.permission.instate(["disabled"])
    panel.history.invoke()
    assert not panel.share.get() and panel.start.instate(["!disabled"])
    assert old not in panel.preview.get("1.0", "end")
    panel.close()
    send_local(client, "Why do you think that?")
    assert old in client.reply and new in client.reply
    assert len(calls) == 2 and lib.read_memory(ref)["body"] == body
