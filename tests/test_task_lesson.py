"""Next-day lessons use a selected task and approved, attributed source excerpts."""

import json
import os
import time
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

import pytest

from brain import lesson, worker
from brain.capabilities import Dispatcher
from brain.lesson import Exchange, Lesson
from brain.live_session import LocalChat, Observation
from brain.memory import MemoryService
from brain.plan_chat import PlanChat
from brain.service import BrainService
from scripts.lesson_replay import CASES, EVENING, TASK, trial

EXAMPLE, QUESTION, FEEDBACK = CASES["press"]


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    yield service
    service.close()


def exchange():
    return Exchange(
        "accepted",
        EVENING.isoformat(),
        f"Private learner text. {EXAMPLE} {QUESTION}",
    ).answered(f"Private tutor text. {FEEDBACK}", at=EVENING)


def capture(lib, *, feedback=True):
    task = lib.capture_memory(TASK, kind="task")
    lib.edit_lesson(
        task["ref"],
        task["revision"],
        "save",
        exchange=exchange(),
        reasoning=EXAMPLE,
        question=QUESTION,
        feedback=FEEDBACK if feedback else "",
    )
    return task["ref"]


def load(lib, ref):
    return Lesson.from_note(lib.read_memory(ref))


def job(lib):
    return worker.run_one(lib, lib.db_path, idle_seconds=0)


@pytest.mark.parametrize(
    ("case", "pending"),
    [
        ("task only", False),
        ("press", False),
        ("catalogue", False),
        ("press", True),
    ],
)
def test_real_overnight_preview_approval_rebuild_and_prompt(
    tmp_path, monkeypatch, case, pending
):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    chat = PlanChat(None, None, "offline")
    with patch("socket.create_connection", side_effect=AssertionError):
        result = trial(tmp_path, case, 3, chat, live=False, pending=pending)
    assert not chat.budget.requests
    material = result["context"]
    assert material["lesson_task"] == TASK
    if case == "task only":
        assert list(material) == ["lesson_task"]
    else:
        assert material["learner_explanation"] == CASES[case][0]
        assert material["tutor_feedback"] == CASES[case][2]


def test_generic_lookup_is_attributed_and_not_a_transcript(lib):
    ref = capture(lib)
    (found,) = lib.recall(TASK, kind="task")["results"]
    assert found["ref"] == ref and "printing press" not in str(found)
    task = lib.read_memory(found["ref"])
    point = task["lesson"]
    assert point["turn"] == "accepted" and point["source"] == ref
    assert point["submitted"] == EVENING.isoformat() and point["source_revision"]
    assert not point["prepared"] and point["learner_explanation"] == EXAMPLE
    assert point["open_question"] == QUESTION and point["tutor_feedback"] == FEEDBACK
    assert "Private" not in Path(task["path"]).read_text(encoding="utf-8")
    assert "lesson_evidence" not in task
    assert not BrainService(lib.root, lib.db_path).get_study_agenda()
    assert job(lib) == "done"
    assert job(lib) == "waiting"
    edited = lib.read_memory(ref)
    assert edited["body"] == TASK and edited["updated"] == task["updated"]
    assert edited["lesson"] == {**point, "prepared": True}
    assert lib.reindex_memories()["documents"] == 1


def test_reject_invented_tutor_attribution_drafts_and_answers_in_progress(lib):
    note = Observation(
        session_id="test", origin="keyboard", modality="text", text=EXAMPLE
    )
    for invalid in [
        note.model_copy(update={"final": False}),
        note.model_copy(update={"attachment": "frame"}),
        note.model_copy(update={"modality": "screen"}),
    ]:
        with pytest.raises(ValueError):
            Exchange.from_submission(invalid)
    task = lib.capture_memory(TASK, kind="task")
    turn = Exchange.from_submission(note)
    for args in [
        {"reasoning": EXAMPLE, "feedback": FEEDBACK},
        {"reasoning": FEEDBACK},
        {"reasoning": EXAMPLE, "question": QUESTION},
        {"reasoning": ""},
        {"reasoning": EXAMPLE, "feedback": EXAMPLE},
    ]:
        with pytest.raises(ValueError):
            lib.edit_lesson(
                task["ref"], task["revision"], "save", exchange=turn, **args
            )
    assert not load(lib, task["ref"]).checkpoint
    lib.edit_lesson(
        task["ref"], task["revision"], "save", exchange=turn, reasoning=EXAMPLE
    )
    assert load(lib, task["ref"]).material() == {
        "lesson_task": TASK,
        "learner_explanation": EXAMPLE,
    }


def test_one_confirmed_task_only_even_with_same_titles_and_existing_review(lib):
    first = lib.capture_memory(TASK, kind="task")
    other = lib.capture_memory("another task", kind="task", title=TASK)
    d = Dispatcher(lib)
    teacher = BrainService(lib.root, lib.db_path)
    d.focus = first
    assert d.dispatch("Start studying that").status == "pending"
    d.focus = other
    assert d.dispatch("Yes").status == "cancelled"
    assert not teacher.get_study_agenda()
    d.focus = first
    assert d.dispatch("Add that to my study agenda").status == "pending"
    assert d.dispatch("Yes").status == "done"
    item = load(lib, first["ref"])
    assert item.concept != load(lib, other["ref"]).concept
    assert not lib.read_memory(other["ref"])["teaching"]
    teacher.record_review(item.concept, 3, 2, "independent practice")
    before = teacher.read_note(item.concept)
    item.activate(lib).activate(lib)
    assert teacher.read_note(item.concept) == before
    assert [c["id"] for c in teacher.get_study_agenda()] == [item.concept]


@pytest.mark.parametrize("feedback", [True, False])
def test_context_permissions_and_no_questions(lib, feedback):
    ref = capture(lib, feedback=feedback)
    item = load(lib, ref).activate(lib)
    model = LocalChat("fake")
    calls = []

    def answer(prompt, history, image, stopped, style):
        calls.append((prompt, history, image, style))
        yield "A concrete example. Can you repeat your question?"

    with (
        patch.object(model, "_stream", side_effect=answer),
        patch.object(lib, "recall", side_effect=AssertionError),
    ):
        assert (
            "".join(item.teach(lib, model, Event(), share=False, questions=False))
            == item.preview()
        )
        stop = Event()
        stop.set()
        assert not list(item.teach(lib, model, stop, share=True, questions=True))
        assert not calls
        answer = "".join(item.teach(lib, model, Event(), share=True, questions=False))
    assert answer.strip() == "A concrete example."
    ((prompt, history, image, style),) = calls
    assert not history and image is None and "Do not ask questions" in style
    body = json.loads(prompt.split("\n")[-1])
    assert body["open_question"] == QUESTION
    assert ("tutor_feedback" in body) == feedback
    assert ("Check the previous tutor's claim independently" in prompt) == feedback
    assert ("Never attribute the tutor's mistake" in style) == feedback
    assert ("Do not infer an implied answer" in style) == feedback
    assert "events" not in body and "policy" not in body
    assert "Private" not in prompt and ref not in prompt and str(lib.root) not in prompt
    assert (FEEDBACK in prompt) == feedback


def test_resolving_then_forgetting_context_preserves_task_and_grade_state(lib):
    ref = capture(lib)
    item = load(lib, ref).activate(lib)
    assert worker.control(lib.db_path)["counts"] == {"queued": 1}
    lib.edit_lesson(ref, item.revision, "resolve")
    assert job(lib) == "done"
    lib.reindex_memories()
    active = load(lib, ref)
    assert "new worked application" in active.opening(False).style
    assert active.opening(False).request.startswith("Continue this lesson")
    assert QUESTION not in active.opening(False).request
    assert FEEDBACK not in active.opening(False).request
    assert active.material() == {
        "lesson_task": TASK,
        "learner_explanation": EXAMPLE,
        "learner_resolved_previous_question": True,
    }
    model = Mock()
    with pytest.raises(ValueError):
        list(item.teach(lib, model, Event(), share=True, questions=True))
    model.stream.assert_not_called()
    file = Path(lib.read_memory(ref)["path"])
    for value in (QUESTION, FEEDBACK):
        assert value not in file.read_text(encoding="utf-8")
    lib.edit_lesson(ref, active.revision, "remove")
    assert job(lib) == "waiting"
    lib.reindex_memories()
    assert load(lib, ref).material() == {"lesson_task": TASK}
    assert "printing press" not in file.read_text(encoding="utf-8")
    assert lib.get_briefing()["study"][0]["mastery"] == 0


@pytest.mark.parametrize("action", ["correct", "forget", "archive", "external"])
def test_stale_preview_and_idle_job_cannot_restore_context(lib, action):
    ref = capture(lib)
    before = load(lib, ref)
    if action == "external":
        path = Path(lib.read_memory(ref)["path"])
        path.write_text(
            path.read_text(encoding="utf-8").replace("printing press", "forged"),
            encoding="utf-8",
        )
    else:
        lib.revise_memory(ref, action, body="Updated task")
    assert job(lib) == {"external": "lost", "archive": "stale"}.get(action, "waiting")
    lib.reindex_memories()
    if action != "forget":
        assert "lesson" not in lib.read_memory(ref)
    model = Mock()
    with pytest.raises((ValueError, KeyError)):
        before.activate(lib)
    with pytest.raises((ValueError, KeyError)):
        list(before.teach(lib, model, Event(), share=True, questions=False))
    model.stream.assert_not_called()
    assert not BrainService(lib.root, lib.db_path).get_study_agenda()


def test_preempted_worker_and_changed_mind(lib):
    ref = capture(lib)
    with patch.object(worker, "available", side_effect=[True, True, False]):
        assert job(lib) == "queued"
    assert not load(lib, ref).checkpoint["prepared"]
    other = CASES["catalogue"]
    turn = Exchange("second", EVENING.isoformat(), " ".join(other[:2])).answered(
        other[2], at=EVENING
    )
    lib.edit_lesson(
        ref,
        load(lib, ref).revision,
        "save",
        exchange=turn,
        reasoning=other[0],
        question=other[1],
        feedback=other[2],
    )
    assert job(lib) == "done"
    lib.reindex_memories()
    material = load(lib, ref).material()
    assert EXAMPLE not in str(material) and FEEDBACK not in str(material)
    assert material["learner_explanation"] == other[0]
    assert material["open_question"] == other[1]


def test_idle_focus_is_a_supported_passage(lib):
    task = lib.capture_memory(TASK, kind="task")
    text = "An aside. Another unrelated idea. " + EXAMPLE + " A final aside."
    turn = Exchange("accepted", EVENING.isoformat(), text)
    lib.edit_lesson(
        task["ref"], task["revision"], "save", exchange=turn, reasoning=text
    )
    assert load(lib, task["ref"]).material()["learner_explanation"] == EXAMPLE
    assert job(lib) == "done"
    assert load(lib, task["ref"]).material()["learner_explanation"] == EXAMPLE


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop")
def test_panel_selects_a_submitted_exchange_and_opens_once_in_a_fresh_client(
    lib, desktop, monkeypatch
):
    import tkinter as tk

    from brain.live import Client

    model = LocalChat("fake")
    calls = []

    def answer(prompt, history, image, stopped, style):
        calls.append((prompt, history, image, style))
        if prompt.startswith("Begin this lesson."):
            yield "The press stays fixed. Can you recall the example?"
        else:
            yield FEEDBACK + " Private tutor text."

    monkeypatch.setattr(model, "_stream", answer)

    def open_client():
        window = tk.Toplevel(desktop)
        window.geometry("+10000+10000")
        client = Client(window, lib, model, [])
        window.update()
        return client

    def wait():
        deadline = time.monotonic() + 6
        while client.status.get() != "Ready":
            assert time.monotonic() < deadline, client.status.get()
            client.root.update()
            time.sleep(0.01)

    def choose():
        client.lessons()
        panel = client.lesson_panel
        assert not panel.share.get()
        assert panel.start.instate(["disabled"])
        panel.chooser.current(
            next(i for i, t in enumerate(panel.tasks) if t["ref"] == ref)
        )
        panel.select()
        return panel

    def highlight(widget, phrase, key):
        start = widget.search(phrase, "1.0", exact=True)
        assert start
        widget.tag_remove("sel", "1.0", "end")
        widget.tag_add("sel", start, f"{start}+{len(phrase)}c")
        panel.pick(key)
        assert panel.selected[key] == phrase

    client = open_client()
    try:
        submitted = f"{EXAMPLE} {QUESTION}\n\nI want to {TASK} tomorrow, can you add that to my vault as a task?"
        client.editor.insert("end", submitted)
        client.submit_text()
        wait()
        assert FEEDBACK in client.reply and "tomorrow" in client.reply
        client.send(spoken="yes")
        wait()
        ref = client.actions.focus["ref"]
        assert not load(lib, ref).checkpoint
        client.editor.insert("end", "Unsent draft from the editor")
        panel = choose()
        panel.attach.invoke()
        assert "Unsent draft" not in panel.words.get("1.0", "end")
        assert "tomorrow" not in panel.feedback.get("1.0", "end")
        highlight(panel.words, EXAMPLE, "reasoning")
        highlight(panel.words, QUESTION, "question")
        highlight(panel.feedback, FEEDBACK, "feedback")
        panel.edit("save")
        assert EXAMPLE in panel.preview.get("1.0", "end"), panel.message.get()
        assert len(calls) == 1 and not lib.get_briefing()["study"]
        client.pause()
        assert not client.lesson_exchange and not client.lesson_panel
    finally:
        client.close()
    assert job(lib) == "done"
    lib.reindex_memories()
    other = lib.capture_memory("Unselected", kind="task")
    client = open_client()
    try:
        client.session.history.append(
            {"role": "user", "content": "Unrelated recent chat"}
        )
        client.add_memories.set(True)
        client.conversation.session["questions"] = False
        panel = choose()
        assert panel.attach.instate(["disabled"])
        assert panel.check.instate(["disabled"])
        panel.start.invoke()
        wait()
        assert "Local preview" in client.reply and len(calls) == 1
        panel = choose()
        panel.permission.invoke()
        panel.chooser.current(
            next(i for i, t in enumerate(panel.tasks) if t["ref"] == other["ref"])
        )
        panel.select()
        assert not panel.share.get() and not panel.item.checkpoint
        panel.close()
        panel = choose()
        panel.permission.invoke()
        with patch.object(lib, "recall", side_effect=AssertionError):
            panel.start.invoke()
            wait()
        assert client.reply.strip() == "The press stays fixed."
        assert len(calls) == 2
        prompt, history, image, style = calls[-1]
        assert EXAMPLE in prompt and FEEDBACK in prompt and QUESTION in prompt
        assert (
            "Private" not in prompt
            and "Unrelated" not in prompt
            and "Unselected" not in prompt
        )
        assert not history and not image and "Do not ask questions" in style
        assert not lib.read_memory(other["ref"])["teaching"]
        assert EXAMPLE not in str(client.session.history)
        assert not client.lesson_exchange
        client.speaker.progress.append("Private lesson")
        client.interrupt()
        assert not client.speaker.marker
    finally:
        client.close()


def test_foreground_starts_while_job_pending_or_just_finished(lib):
    ref = capture(lib)
    preview = load(lib, ref)
    assert job(lib) == "done"
    assert preview.activate(lib).material() == preview.material()


def test_forget_while_preparing_withdraws_lease_and_cannot_recreate(lib):
    ref = capture(lib)
    process = lesson.consolidate

    def forget(row, data):
        result = process(row, data)
        lib.revise_memory(ref, "forget")
        return result

    with patch.object(lesson, "consolidate", side_effect=forget):
        assert job(lib) == "lost"
    assert lib.reindex_memories()["documents"] == 0
    assert not list((lib.root / "memories").rglob("*.md"))
    assert not worker.control(lib.db_path)["recent"]


def test_file_changes_before_watcher_notices_block_a_send(lib):
    ref = capture(lib)
    item = load(lib, ref).activate(lib)
    path = Path(lib.read_memory(ref)["path"])
    chat = Mock()
    path.write_text(
        path.read_text(encoding="utf-8").replace("printing press", "forged"),
        encoding="utf-8",
    )
    with patch.object(lib, "_sync"), pytest.raises(ValueError):
        list(item.teach(lib, chat, Event(), share=True, questions=False))
    chat.stream.assert_not_called()
    assert not load(lib, ref).checkpoint


def test_worker_retry_and_cancellation_dont_change_the_opening(lib):
    ref = capture(lib)
    item = load(lib, ref)
    with patch.object(lesson, "consolidate", side_effect=RuntimeError("private")):
        assert job(lib) == "queued"
    assert "private" not in str(worker.control(lib.db_path))
    assert item == load(lib, ref)
    with patch.object(worker.time, "time", return_value=time.time() + 10):
        assert job(lib) == "done"
    assert item.material() == load(lib, ref).material()
