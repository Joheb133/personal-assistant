"""Reviewed updates to one subject. No live provider, personal files or grades."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest

from brain import worker
from brain.capabilities import Dispatcher
from brain.lesson import Exchange, Lesson
from brain.memory import MemoryService
from brain.plan_chat import PlanChat
from brain.service import BrainService
from scripts.lesson_replay import EVENING, open_reviewed

TITLE = "Caching"
PROSE = "# Caching\n\nA learner's own prose.\n\n- Keep  spacing and [[links]].\n"
OLD = "I think every new query rebuilds all keys."
ANALOGY = "I picture a printing press with fixed type."
QUESTION = "Does having the earlier context require recomputation?"
FEEDBACK = "A stored key can be reused for a new query."
CHANGE = "I now think a new query can reuse earlier keys."
REASON = "A new query scores the stored keys because the scores depend on the query."


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    with (
        patch("socket.create_connection", side_effect=AssertionError),
        closing(MemoryService(tmp_path / "vault", tmp_path / "test.db", {})) as vault,
    ):
        yield vault


def subject(lib, kind="interest"):
    return lib.capture_memory(
        TITLE if kind == "task" else PROSE, kind=kind, title=TITLE
    )["ref"]


def update(lib, ref, number, words, *, question="", feedback="", action=None):
    before = lib.read_memory(ref)
    when = EVENING + timedelta(days=number)
    exchange = Exchange(
        f"review-{number}", when.isoformat(), f"Private draft. {words} {question}"
    )
    if feedback:
        exchange = exchange.answered(
            feedback + " Private reply.", at=when + timedelta(seconds=2)
        )
    return lib.edit_lesson(
        ref,
        before["revision"],
        action or ("append" if "lesson" in before else "save"),
        exchange=exchange,
        reasoning=words,
        question=question,
        feedback=feedback,
    )


def work(lib):
    return worker.run_one(lib, lib.db_path, idle_seconds=0)


def inspect(lib, ref):
    d = Dispatcher(lib)
    d.focus = lib.read_memory(ref)
    return d.dispatch("Why do you think that?").text


@pytest.mark.parametrize("kind", ["task", "interest", "note"])
def test_changes_are_dated_and_only_current_evidence_reaches_the_lesson(lib, kind):
    ref = subject(lib, kind)
    original = lib.read_memory(ref)
    update(lib, ref, 0, ANALOGY + " " + OLD, question=QUESTION, feedback=FEEDBACK)
    assert work(lib) == "done"
    update(lib, ref, 1, CHANGE, action="reconsider")
    update(lib, ref, 2, REASON)
    assert worker.control(lib.db_path)["counts"] == {"queued": 1}
    pending = Lesson.from_note(lib.read_memory(ref))
    assert REASON in pending.preview() and OLD not in pending.preview()
    assert "pending" in inspect(lib, ref).lower()
    assert (
        "no matching" in Dispatcher(lib).dispatch("What did we leave unresolved?").text
    )
    assert work(lib) == "done"
    assert work(lib) == "waiting"
    record = lib.read_memory(ref)
    assert record["body"] == original["body"] and record["title"] == TITLE
    assert len(list((lib.root / "memories").rglob("*.md"))) == 1
    assert not BrainService(lib.root, lib.db_path).get_study_agenda()
    assert "Private" not in Path(record["path"]).read_text(encoding="utf-8")
    timeline = lib.learner_history(ref)
    by_text = {x["excerpt"]: x for x in timeline["observations"]}
    assert by_text[OLD]["status"] == "superseded"
    assert by_text[ANALOGY]["type"] == "analogy"
    assert by_text[FEEDBACK]["speaker"] == "tutor"
    assert by_text[FEEDBACK]["turn"] != by_text[OLD]["turn"]
    assert by_text[CHANGE]["type"] == "correction"
    assert by_text[REASON]["type"] == "reasoning"
    for entry in by_text.values():
        assert entry["subject"] == ref and entry["revision"] and entry["id"]
        assert entry["confidence"] and entry["reason"] and entry["observed"]
    assert len({x["id"] for x in by_text.values()}) == len(by_text)
    answer = (
        Dispatcher(lib).dispatch("What changed in my understanding of caching?").text
    )
    assert answer.index(OLD) < answer.index(CHANGE) < answer.index(REASON)
    assert "Superseded" in answer and "Tutor" in answer and FEEDBACK in answer
    for i in range(3):
        assert (EVENING + timedelta(days=i)).date().isoformat() in answer
    with closing(
        MemoryService(lib.root, lib.db_path.with_name("fresh.db"), {})
    ) as fresh:
        assert fresh.reindex_memories()["documents"] == 1
        assert fresh.learner_history(ref) == timeline
        item = Lesson.from_note(fresh.read_memory(ref))
        assert not item.opening(False).checks
        assert not any(word in item.preview() for word in (OLD, FEEDBACK, PROSE))
        with pytest.raises(ValueError):
            pending.activate(fresh)
        material = {
            "lesson_task": TITLE,
            "learner_explanation": REASON,
            "learner_correction": CHANGE,
            "learner_analogy": ANALOGY,
        }
        assert item.material() == material
        active = item.activate(fresh)
        open_reviewed(
            active, fresh, PlanChat(None, None, "offline"), material, live=False
        )
        assert fresh.learner_history(ref) == timeline


def test_conflicting_reports_and_self_assessment_are_not_a_grade(lib):
    ref = subject(lib)
    opposite = "I think every new query does not rebuild all keys."
    update(lib, ref, 0, OLD)
    update(lib, ref, 1, opposite)
    update(lib, ref, 2, "I do not understand this yet.")
    assert work(lib) == "done"
    history = lib.learner_history(ref)["observations"]
    assert [x["status"] for x in history[:2]] == ["disputed", "disputed"]
    assert history[2]["type"] == "self_assessment"
    assert "Tutor feedback" not in inspect(lib, ref)
    item = Lesson.from_note(lib.read_memory(ref))
    assert "learner_explanation" not in item.material()
    assert item.material()["conflicting_statements"] == [OLD, opposite]
    assert "tutor_feedback" not in item.material()
    assert "Do not ask questions" in item.opening(False).style
    assert not BrainService(lib.root, lib.db_path).get_study_agenda()
    assert "conversation" not in lib.preferences()
    update(lib, ref, 3, "New queries can use the existing keys.", action="reconsider")
    assert work(lib) == "done"
    current = Lesson.from_note(lib.read_memory(ref))
    assert "conflicting_statements" not in current.material()
    assert "self_assessment" not in current.material()
    assert "existing keys" in current.preview()


def test_single_change_of_mind_excludes_past_hypothetical_and_missing_critique(lib):
    ref = subject(lib, "task")
    past = "I used to think the weights change for each answer"
    now = "now I think the inputs change."
    update(
        lib,
        ref,
        0,
        f"{past}, but {now} What if the model started over?",
        question=QUESTION,
    )
    assert work(lib) == "done"
    observations = lib.learner_history(ref)["observations"]
    assert [r["type"] for r in observations] == [
        "prior_belief",
        "correction",
        "hypothetical",
        "question",
    ]
    assert observations[0]["status"] == "earlier"
    assert all(r["speaker"] == "learner" for r in observations)
    item = Lesson.from_note(lib.read_memory(ref))
    assert past not in item.preview() and now in item.preview()
    assert QUESTION in item.preview() and "tutor_feedback" not in item.material()
    assert "What if" not in item.preview()


def test_worker_yields_retries_and_foreground_never_waits_for_extraction(
    lib, monkeypatch
):
    from brain import reasoning

    ref = subject(lib)
    update(lib, ref, 0, ANALOGY, question=QUESTION)
    update(lib, ref, 1, REASON)
    entered, finish = Event(), Event()
    consolidate = reasoning.consolidate

    def slow(*args):
        entered.set()
        assert finish.wait(8)
        return consolidate(*args)

    with (
        ThreadPoolExecutor(1) as pool,
        patch.object(reasoning, "consolidate", side_effect=slow),
    ):
        job = pool.submit(work, lib)
        try:
            assert entered.wait(8)
            pending = Lesson.from_note(lib.read_memory(ref))
            assert REASON in pending.preview() and not pending.checkpoint["prepared"]
            worker.control(lib.db_path, "pause")
        finally:
            finish.set()
        assert job.result(8) == "queued"
    worker.control(lib.db_path, "resume")
    assert not lib.learner_history(ref)["observations"]
    with patch.object(reasoning, "consolidate", side_effect=RuntimeError("private")):
        assert work(lib) == "queued"
    assert not lib.learner_history(ref)["observations"]
    monkeypatch.setattr(worker.time, "time", lambda: 9000000000)
    assert work(lib) == "done"
    assert work(lib) == "waiting"
    assert len(lib.learner_history(ref)["observations"]) == 3
    assert "private" not in json.dumps(worker.control(lib.db_path))


def test_question_survives_another_example_without_attributing_old_feedback_to_it(lib):
    ref = subject(lib)
    update(lib, ref, 0, ANALOGY, question=QUESTION, feedback=FEEDBACK)
    update(lib, ref, 1, REASON)
    pending = Dispatcher(lib).dispatch("What did we leave unresolved?").text
    assert "pending" in pending.lower() and QUESTION in pending
    assert work(lib) == "done"
    record = lib.read_memory(ref)
    item = Lesson.from_note(record)
    assert item.material() == {
        "lesson_task": TITLE,
        "learner_analogy": ANALOGY,
        "learner_explanation": REASON,
        "open_question": QUESTION,
    }
    assert FEEDBACK in inspect(lib, ref)
    for field in ("learner_analogy", "open_question", "learner_explanation"):
        source = record["lesson"]["sources"][field]
        assert source["turn"] == (
            "review-1" if field == "learner_explanation" else "review-0"
        )
        assert source["revision"] and source["speaker"] == "learner"
    assert "review-0" not in item.opening(False).request
    assert "tutor_feedback" not in item.opening(False).request


def test_restating_an_old_view_does_not_reinstate_it(lib):
    ref = subject(lib)
    update(lib, ref, 0, OLD)
    update(lib, ref, 1, CHANGE)
    update(lib, ref, 2, "I used to think every new query rebuilds all keys.")
    assert work(lib) == "done"
    current = Lesson.from_note(lib.read_memory(ref))
    assert current.material() == {"lesson_task": TITLE, "learner_correction": CHANGE}
    assert [o["status"] for o in lib.learner_history(ref)["observations"]] == [
        "superseded",
        "current",
        "earlier",
    ]


@pytest.mark.parametrize(
    "action", ["forget", "correct", "remove", "forget_feedback", "external"]
)
def test_worker_cannot_restore_history_after_withdrawal_or_edit(lib, action):
    from brain import reasoning

    ref = subject(lib, "note")
    update(lib, ref, 0, ANALOGY, question=QUESTION, feedback=FEEDBACK)
    assert work(lib) == "done"
    update(lib, ref, 1, REASON)
    before = lib.read_memory(ref)
    path = Path(before["path"])
    prepared = reasoning.consolidate

    def change(*args):
        result = prepared(*args)
        if action in ("forget", "correct"):
            lib.revise_memory(ref, action, body="Learn another subject")
        elif action == "external":
            path.write_bytes(
                path.read_bytes().replace(b"printing press", b"edited example")
            )
        else:
            lib.edit_lesson(ref, before["revision"], action)
        return result

    with patch.object(reasoning, "consolidate", side_effect=change):
        assert work(lib) == "lost"
    assert work(lib) == ("done" if action == "forget_feedback" else "waiting")
    lib.reindex_memories()
    if action == "forget":
        assert not path.exists()
        with pytest.raises(KeyError):
            lib.learner_history(ref)
    elif action == "forget_feedback":
        active = lib.learner_history(ref)["observations"]
        assert {o["excerpt"] for o in active} == {ANALOGY, QUESTION, REASON}
        assert all(o["speaker"] == "learner" for o in active)
        assert not lib.read_memory(ref)["lesson"]["has_feedback"]
        assert FEEDBACK not in path.read_text(encoding="utf-8")
    else:
        assert not lib.learner_history(ref)["observations"]
        assert "lesson" not in lib.read_memory(ref)
    assert FEEDBACK.encode() not in lib.catalog.read_bytes()
    assert (
        FEEDBACK
        not in Dispatcher(lib)
        .dispatch("What changed in my understanding of caching?")
        .text
    )


def test_explicit_correction_erases_the_whole_history_and_its_dependants(lib):
    ref = subject(lib, "task")
    update(lib, ref, 0, OLD, question=QUESTION, feedback=FEEDBACK)
    update(lib, ref, 1, CHANGE)
    saved = lib.capture_memory("Stale interpretation", kind="inference", evidence=[ref])
    assert work(lib) == "done"
    assert lib.read_memory(saved["ref"])
    item = Lesson.from_note(lib.read_memory(ref)).activate(lib)
    teacher = BrainService(lib.root, lib.db_path)
    teacher.record_review(item.concept, 3, 2, "A separate exercise.")
    review = teacher.read_note(item.concept)
    d = Dispatcher(lib)
    d.focus = lib.read_memory(ref)
    preview = d.dispatch("Correct my explanation to " + REASON)
    assert "entire discussion history" in preview.text
    assert d.dispatch("Yes").status == "done"
    assert work(lib) == "done"
    lib.reindex_memories()
    current = lib.read_memory(ref)
    text = Path(current["path"]).read_text(encoding="utf-8")
    for secret in (OLD, QUESTION, FEEDBACK, CHANGE):
        assert secret not in text and secret.encode() not in lib.catalog.read_bytes()
    observations = lib.learner_history(ref)["observations"]
    assert [o["excerpt"] for o in observations] == [REASON]
    assert observations[0]["type"] == "correction"
    assert teacher.read_note(item.concept) == review
    with pytest.raises(KeyError):
        lib.read_memory(saved["ref"])
    for i, words in enumerate((OLD, CHANGE)):
        with pytest.raises(ValueError):
            update(lib, ref, i, words, action="save")
    with pytest.raises(ValueError):
        item.activate(lib)


def test_same_title_other_subject_retry_bounds_and_pause(lib):
    from brain.reasoning import MAX_TURNS

    a, b = subject(lib), subject(lib)
    update(lib, a, 0, ANALOGY)
    update(lib, b, 0, "Separate subject.")
    assert work(lib) == "done"
    assert work(lib) == "done"
    update(lib, a, 1, REASON)
    retry = update(lib, a, 1, REASON)
    with pytest.raises(ValueError):
        update(lib, a, 1, "Changed source.")
    lib.pause_observations(True)
    assert work(lib) == "waiting"
    with pytest.raises(ValueError, match="paused"):
        update(lib, a, 2, CHANGE)
    lib.pause_observations(False)
    assert work(lib) == "done"
    assert update(lib, a, 1, REASON)["ref"] == retry["ref"]
    assert work(lib) == "waiting"
    before = lib.learner_history(a)
    for i in range(2, MAX_TURNS):
        update(lib, a, i, "Reasoning from this discussion.")
    with pytest.raises(ValueError, match="updates"):
        update(lib, a, MAX_TURNS, "Do not evict prior evidence.")
    assert work(lib) == "done" and work(lib) == "waiting"
    after = lib.learner_history(a)
    assert len(after["observations"]) == MAX_TURNS
    assert after["observations"][:2] == before["observations"]
    assert lib.reindex_memories()["documents"] == 2
    assert "Separate subject." not in str(after)
    assert len(lib.learner_history(b)["observations"]) == 1
    assert "Separate subject." in str(lib.learner_history(b))
    assert not list(lib.root.rglob("*.txt"))


def test_dismissed_or_failed_analysis_does_not_invent_a_result(lib):
    ref = subject(lib)
    update(lib, ref, 0, ANALOGY)
    job = worker.control(lib.db_path)["recent"][0]
    worker.control(lib.db_path, "cancel", job["id"])
    assert "unavailable" in inspect(lib, ref)
    assert not lib.learner_history(ref)["observations"]
    assert ANALOGY in Lesson.from_note(lib.read_memory(ref)).preview()


def test_source_order_scoped_forget_and_rebuild(lib):
    ref = subject(lib, "task")
    update(lib, ref, 0, OLD, feedback=FEEDBACK, question=QUESTION)
    update(lib, ref, 2, REASON)
    with pytest.raises(ValueError, match="newer"):
        update(lib, ref, 1, "Stale new event.")
    assert work(lib) == "done"
    d = Dispatcher(lib)
    d.focus = lib.read_memory(ref)
    assert "all saved questions" in d.dispatch("Forget my open question").text
    assert d.dispatch("yes").status == "done"
    assert work(lib) == "done"
    lib.reindex_memories()
    history = lib.learner_history(ref)
    assert {e["excerpt"] for e in history["observations"]} == {OLD, REASON}
    assert "no matching" in d.dispatch("What did we leave unresolved?").text
    assert not lib.read_memory(ref)["lesson"]["resolved"]


def test_next_day_history_replay_across_six_subjects(tmp_path, monkeypatch):
    from scripts import evidence_replay, reasoning_cases

    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    chat = PlanChat(None, None, "offline")
    with patch("socket.create_connection", side_effect=AssertionError):
        results = list(evidence_replay.replay(tmp_path, 50, chat, history=True))
    assert {row["case"] for row in results} == {
        f"1-{subject}-{state}"
        for subject in evidence_replay.SUBJECTS
        for state in reasoning_cases.STATES
    }
    assert not chat.budget.requests and len(results) == evidence_replay.COUNT


def test_repeated_disagreement_requires_an_opposing_pair_and_a_real_correction(lib):
    ref = subject(lib)
    opposite = "I think every new query does not rebuild all keys."
    update(lib, ref, 0, OLD, question=QUESTION)
    update(lib, ref, 1, opposite)
    update(lib, ref, 2, opposite)
    assert work(lib) == "done"
    item = Lesson.from_note(lib.read_memory(ref))
    assert item.material()["conflicting_statements"] == [OLD, opposite]
    assert [
        r["turn"] for r in item.checkpoint["sources"]["conflicting_statements"]
    ] == ["review-0", "review-2"]
    update(lib, ref, 3, CHANGE)
    assert work(lib) == "done"
    assert Lesson.from_note(lib.read_memory(ref)).material() == {
        "lesson_task": TITLE,
        "learner_correction": CHANGE,
        "open_question": QUESTION,
    }


def test_previous_belief_references_and_uncertain_updates_are_not_proof(lib):
    ref = subject(lib)
    update(lib, ref, 0, OLD)
    update(lib, ref, 1, "I used to think every new query rebuilds all keys.")
    pending = Lesson.from_note(lib.read_memory(ref))
    assert pending.material() == {"lesson_task": TITLE}
    assert work(lib) == "done"
    assert Lesson.from_note(lib.read_memory(ref)).material() == pending.material()
    assert {r["status"] for r in lib.learner_history(ref)["observations"]} == {
        "earlier"
    }
    update(lib, ref, 2, "I think every document is reused.", question=QUESTION)
    update(lib, ref, 3, "I am unsure.", action="reconsider")
    assert work(lib) == "done"
    item = Lesson.from_note(lib.read_memory(ref))
    assert item.material() == {"lesson_task": TITLE, "self_assessment": "I am unsure."}


def test_bounded_analysis_reports_omissions_and_never_joins_disjoint_passages(lib):
    from brain.reasoning import MAX_PARTS
    from brain.task_evidence import LIMITS

    ref = subject(lib)
    update(lib, ref, 0, ANALOGY + " " + " ".join(f"Sentence {i}." for i in range(10)))
    update(lib, ref, 1, CHANGE)
    long = ("A " * 780) + "result."
    update(lib, ref, 2, long)
    assert work(lib) == "done"
    history = lib.learner_history(ref)
    assert history["partial"] and len(history["observations"]) == MAX_PARTS + 2
    assert "Sentence 4" not in str(history) and "Sentence 9." in str(history)
    assert "only the opening" in inspect(lib, ref).lower()
    item = Lesson.from_note(lib.read_memory(ref))
    assert item.material()["learner_explanation"] == long
    assert (
        sum(len(v) for k, v in item.material().items() if k != "lesson_task")
        <= LIMITS["reasoning"]
    )
    assert item.material() == {"lesson_task": TITLE, "learner_explanation": long}


def test_replacing_history_blocks_restored_selections_and_intermediate_revisions(lib):
    ref = subject(lib, "note")
    path = Path(lib.read_memory(ref)["path"])
    snapshots = []
    for i, words in enumerate((OLD, CHANGE, REASON)):
        update(lib, ref, i, words)
        snapshots.append(path.read_bytes())
        assert work(lib) == "done"
        snapshots.append(path.read_bytes())
    update(lib, ref, 3, "Replacement.", action="save")
    assert work(lib) == "done"
    for snapshot in snapshots:
        path.write_bytes(snapshot)
        lib.reindex_memories()
        assert "lesson" not in lib.read_memory(ref)
        assert not lib.learner_history(ref)["observations"]
        assert work(lib) == "waiting"


def test_existing_interest_reuses_its_active_teaching_link(lib):
    ref = subject(lib)
    lib.start_learning(ref, "old-cache", "My existing concept")
    teacher = BrainService(lib.root, lib.db_path)
    teacher.record_review("old-cache", 3, 2, "Graded independently.")
    before = teacher.read_note("old-cache")
    update(lib, ref, 0, REASON)
    assert work(lib) == "done"
    lesson = Lesson.from_note(lib.read_memory(ref))
    assert lesson.concept == "old-cache"
    lesson.activate(lib)
    assert lib.read_memory(ref)["teaching"] == ["concept:old-cache"]
    assert teacher.read_note("old-cache") == before
