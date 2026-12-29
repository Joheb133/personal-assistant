"""A reviewed reminder can keep a submitted thought without a finished answer."""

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
def ui(lib, monkeypatch):
    from brain.live import Client

    model = LocalChat("fake")
    calls = []

    def answer(prompt, history, image, stopped, style):
        calls.append((prompt, history))
        yield REPLY

    monkeypatch.setattr(model, "_stream", answer)
    monkeypatch.setenv("AI_TEACHER_PRACTICE", "1")
    monkeypatch.setenv("AI_TEACHER_VOICE_WARMUP", "0")
    client = Client(lib, model, [])
    try:
        yield client, calls
    finally:
        client.close()


def wait(client, until=lambda c: c.status.get() == "Ready"):
    deadline = time.monotonic() + 6
    while not until(client):
        assert time.monotonic() < deadline, client.status.get()
        client.tick()
        time.sleep(0.01)


def mode(client, value):
    client.lessons()
    panel = client.lesson_panel
    options = panel.open()
    change = {"id": options["id"], "action": "mode", "mode": value}
    if "private" in (value, client.lesson_mode):
        with pytest.raises(ValueError, match="Confirm"):
            panel.handle({**change, "confirmed": "true"})
        assert client.lesson_mode != value
    panel.handle({**change, "confirmed": True})
    if client.lesson_panel:
        panel.close()
    assert client.lesson_mode == value


def submit(client):
    client.editor.set(WORDS)
    client.submit_text()


def reminder_review(client):
    client.lessons()
    panel = client.lesson_panel
    options = panel.open()
    assert options["reminder"] and not client.actions.pending
    review = panel.handle({"id": options["id"], "action": "review"})
    assert review["reminder"] and review["view"] == "excerpts"
    return panel, review


def save(review, selection, update="save"):
    return {
        "id": review["id"],
        "action": "save",
        "update": update,
        "selection": selection,
    }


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
    client.editor.set("Not submitted.")
    panel, review = reminder_review(client)
    reminder = panel.reminder
    assert reminder.body == TASK and reminder.until
    assert TASK in review["title"]
    assert "Not submitted" not in review["words"] and REQUEST not in review["words"]
    with pytest.raises(ValueError, match="explanation"):
        panel.handle(save(review, {}))
    assert not lib.lesson_tasks()
    selection = CHOSEN.copy()
    if outcome == "answered":
        assert "briefing" not in review["tutor"] and FEEDBACK in review["tutor"]
        selection["feedback"] = FEEDBACK
    else:
        assert not review["tutor"]
        with pytest.raises(ValueError):
            panel.handle(save(review, {**selection, "feedback": FEEDBACK}))
    panel.handle(save(review, selection))
    assert client.lesson_panel is None and client.lesson_exchange is None
    with pytest.raises(ValueError):
        panel.handle(save(review, selection))
    (task,) = lib.lesson_tasks()
    saved = lib.read_memory(task["ref"])
    assert task["title"] == TASK and saved["until"] == reminder.until
    assert saved["lesson"]["learner_explanation"] == REASON
    assert saved["lesson"]["tutor_feedback"] == (
        FEEDBACK if outcome == "answered" else None
    )
    assert "partial" not in Path(saved["path"]).read_text(encoding="utf-8")
    assert not lib.get_briefing()["study"] and len(calls) == int(outcome != "no-model")
    client.pause()
    assert client.lesson_mode == "manual"


@pytest.mark.parametrize("decision", ["yes", "cancel", "no", "skip"])
def test_existing_review_never_keeps_excerpts_or_leaves_duplicate_offer(
    ui, lib, decision
):
    client, _ = ui
    mode(client, "pilot")
    submit(client)
    wait(client)
    assert client.lesson_exchange.reminder() and client.actions.pending
    client.acknowledge(client.pending_display)
    client.send(spoken=decision)
    wait(client)
    assert not client.lesson_exchange.reminder()
    assert len(lib.lesson_tasks()) == int(decision == "yes")
    if decision == "yes":
        assert "lesson" not in lib.read_memory(client.actions.focus["ref"])


def test_private_boundary_and_voice_review(ui, lib):
    client, calls = ui
    mode(client, "pilot")
    client.send(spoken=WORDS)
    wait(client)
    assert not client.lesson_exchange
    client.heard.set(WORDS)
    client.submit_heard()
    wait(client)
    assert client.lesson_exchange.origin == "reviewed-voice"
    assert client.lesson_exchange.reminder()
    panel, review = reminder_review(client)
    assert REASON in review["words"]
    client.pause()
    with pytest.raises(ValueError):
        panel.handle(save(review, CHOSEN))
    assert not client.lesson_exchange and not client.lesson_panel
    mode(client, "private")
    submit(client)
    wait(client)
    assert not client.lesson_exchange and not client.actions.outcome
    assert client.actions.private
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


@pytest.mark.parametrize(
    "action",
    ["remove", "resolve", "forget_feedback", "forget_question", "save", "correct"],
)
def test_panel_requires_confirmation_bound_to_the_current_view(ui, lib, action):
    client, calls = ui
    task = lib.save_lesson_task(
        discussion().answered(REPLY, at=LATER), **CHOSEN, feedback=FEEDBACK
    )
    ref = task["ref"]
    before = lib.read_memory(ref)
    revision = "I now think the type stays in place."
    client.set_exchange(Exchange("new", LATER.isoformat(), revision))
    client.lessons()
    panel = client.lesson_panel
    preview = panel.open(ref)
    if action in ("save", "correct"):
        view = panel.handle({"id": preview["id"], "action": "review"})
        command = save(view, {"reasoning": revision}, action)
    else:
        command = {"id": preview["id"], "action": action}
    for confirmed in (False, 1, "yes", None):
        with pytest.raises(ValueError, match="Confirm"):
            panel.handle({**command, "confirmed": confirmed})
    assert lib.read_memory(ref) == before
    panel.handle({**command, "confirmed": True})
    after = lib.read_memory(ref)
    assert after["body"] == before["body"] and after["until"] == before["until"]
    assert not calls and not lib.get_briefing()["study"]
    if action == "remove":
        assert "lesson" not in after
    else:
        point = after["lesson"]
        assert point["corrected"] == (action == "correct")
        assert point["resolved"] == (action == "resolve")
        assert point["has_question"] == (action == "forget_feedback")
        assert not point["has_feedback"]
        if action in ("save", "correct"):
            assert point["turns"] == 1 and point["learner_explanation"] == revision
    with pytest.raises(ValueError):
        panel.handle({**command, "confirmed": True})
    assert lib.read_memory(ref) == after


def test_panel_rejects_replaced_exchange_and_changed_target(ui, lib):
    client, calls = ui
    task = lib.capture_memory(TASK, kind="task")
    client.set_exchange(discussion())
    client.lessons()
    panel = client.lesson_panel
    preview = panel.open(task["ref"])
    review = panel.handle({"id": preview["id"], "action": "review"})
    client.set_exchange(discussion().answered(REPLY, at=LATER))
    with pytest.raises(ValueError, match="discussion changed"):
        panel.handle(save(review, CHOSEN))
    assert "lesson" not in lib.read_memory(task["ref"])
    client.lessons()
    panel = client.lesson_panel
    preview = panel.open(task["ref"])
    review = panel.handle({"id": preview["id"], "action": "review"})
    for selection in (
        {"reasoning": FEEDBACK},
        {**CHOSEN, "exchange": "forged"},
        {"reasoning": 1},
    ):
        with pytest.raises(ValueError):
            panel.handle(save(review, selection))
    lib.edit_lesson(
        task["ref"], task["revision"], "save", exchange=discussion(), reasoning=REASON
    )
    with pytest.raises(ValueError, match="changed"):
        panel.handle(save(review, CHOSEN))
    assert not lib.read_memory(task["ref"])["lesson"]["has_question"] and not calls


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
    client.editor.set(text)
    client.submit_text()
    wait(client)


def test_conversation_controls_clear_discussion_and_disable_implicit_lookup(ui, lib):
    client, calls = ui
    mode(client, "pilot")
    submit(client)
    wait(client)
    assert client.lesson_exchange and client.session.history
    send_local(client, "Pause memory")
    assert client.memory_paused and lib.memory_state()[0]
    assert not client.session.history and not client.lesson_exchange
    client.lessons()
    panel = client.lesson_panel
    options = panel.open()
    assert options["paused"] and not options["reminder"]
    with pytest.raises(ValueError):
        panel.handle({"id": options["id"], "action": "mode", "mode": "pilot"})
    panel.close()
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
        client.acknowledge(client.pending_display)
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


@pytest.mark.parametrize("kind", ["interest", "note"])
def test_desktop_update_and_inspect_a_subject_locally(ui, lib, kind):
    client, calls = ui
    body = "Original prose should stay private."
    ref = lib.capture_memory(body, title="Cache", kind=kind)["ref"]

    def choose():
        client.lessons()
        panel = client.lesson_panel
        (row,) = lib.lesson_tasks(kind=kind)
        preview = panel.open(row["ref"])
        assert panel.item.ref == ref and body not in str(preview)
        return panel, preview

    old = "I think all keys are rebuilt at each step."
    new = "Earlier keys can be reused."
    for i, words in enumerate((old, new)):
        send_local(client, words)
        panel, preview = choose()
        assert preview["attach"]
        review = panel.handle({"id": preview["id"], "action": "review"})
        assert words in review["words"] and review["updating"] == bool(i)
        update = "reconsider" if i else "save"
        panel.handle(save(review, {"reasoning": words}, update))
        if not i:
            panel.close()
        else:
            assert not client.lesson_panel
            assert client.actions.focus["ref"] == ref
            assert not client.session.history
            pending, preview = choose()
            timeline = pending.handle({"id": preview["id"], "action": "history"})
            assert "pending" in timeline["status"]
            text = " ".join(timeline["entries"])
            assert text.index(old) < text.index(new) and "Superseded" not in text
            pending.close()
        assert worker.run_one(lib, lib.db_path, idle_seconds=0) == "done"
    panel, preview = choose()
    assert old not in preview["text"] and new in preview["text"]
    timeline = panel.handle({"id": preview["id"], "action": "history"})
    history = " ".join(timeline["entries"])
    assert history.index(old) < history.index(new)
    assert "Superseded" in history and "Your correction" in history
    for key in (timeline["id"], preview["id"]):
        with pytest.raises(ValueError):
            panel.begin(key, True, True)
    returned = panel.handle({"id": timeline["id"], "action": "back"})
    assert returned["available"] and returned["id"] != preview["id"]
    assert old not in returned["text"]
    panel.close()
    send_local(client, "Why do you think that?")
    assert old in client.reply and new in client.reply
    assert len(calls) == 2 and lib.read_memory(ref)["body"] == body
