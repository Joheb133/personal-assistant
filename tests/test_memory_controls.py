"""Withdrawal must survive the UI, worker leases and a disposable catalog."""

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from unittest.mock import patch

import pytest

from brain import lesson, worker
from brain.capabilities import Dispatcher
from brain.lesson import Exchange, Lesson
from brain.memory import MemoryService
from brain.plan_chat import PlanChat
from brain.service import BrainService
from scripts.lesson_replay import EVENING, open_reviewed

REASON = "I think copperquill caches every page."
QUESTION = "Does duskquill ever expire?"
FEEDBACK = "Check amberquill expiration independently."
CORRECTED = "I now think only fresh pages can be reused."
CLAIM = "orchildetour"
SUMMARY = "velvetripple"
TASK = "Learn about caching"
WORDS = {"reasoning": REASON, "question": QUESTION, "feedback": FEEDBACK}


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    with patch("socket.create_connection", side_effect=AssertionError):
        service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
        try:
            yield service
        finally:
            service.close()


def exchange():
    return Exchange("first", EVENING.isoformat(), REASON + " " + QUESTION).answered(
        FEEDBACK, at=EVENING
    )


def capture(lib):
    task = lib.capture_memory(TASK, kind="task", retry_key="same-task")
    return lib.edit_lesson(
        task["ref"], task["revision"], "save", exchange=exchange(), **WORDS
    )


def derivatives(lib, ref):
    claim = lib.capture_memory(
        CLAIM, kind="inference", evidence=[ref], retry_key="claim"
    )
    summary = lib.capture_memory(SUMMARY, kind="summary", evidence=[claim["ref"]])
    worker.enqueue(lib.db_path, summary["ref"], summary["revision"])
    return claim, summary


def saved_bytes(lib):
    return b"\n".join(
        p.read_bytes() for p in (lib.catalog, *lib.root.rglob("*.md"))
    ).lower()


def assert_absent(lib, *words):
    stored = saved_bytes(lib)
    for word in words:
        assert word.lower().encode() not in stored


def test_explain_and_scoped_forget_are_local_and_require_current_approval(lib):
    d = Dispatcher(lib)
    d.focus = capture(lib)
    ref = d.focus["ref"]
    for text in (
        "Why do you think that?",
        "What did we leave unresolved?",
        "What do you remember about caching?",
    ):
        result = d.dispatch(text)
        assert result.status == "done"
        for term in (
            TASK,
            REASON,
            QUESTION,
            FEEDBACK,
            "Your explanation",
            "Tutor feedback",
            EVENING.date().isoformat(),
        ):
            assert term in result.text
    prompt = d.dispatch("Forget tutor feedback")
    assert prompt.status == "pending" and "formal reviews" in prompt.text
    assert d.dispatch("no").status == "cancelled"
    assert FEEDBACK in d.dispatch("Why do you think that?").text
    d.dispatch("Forget tutor feedback")
    grant = d.prepare("Yes")
    assert d.execute(*grant).status == "done"
    assert d.execute(*grant).status == "cancelled"
    item = Lesson.from_note(lib.read_memory(ref))
    assert item.material() == {
        "lesson_task": TASK,
        "learner_explanation": REASON,
        "open_question": QUESTION,
    }
    assert [e["speaker"] for e in item.checkpoint["events"]] == ["learner"]
    assert_absent(lib, "amberquill")
    assert d.dispatch("Forget my open question").status == "pending"
    assert d.dispatch("Yes").status == "done"
    assert "no matching" in d.dispatch("What did we leave unresolved?").text
    assert not lib.read_memory(ref)["lesson"]["resolved"]
    d.focus = lib.read_memory(ref)
    assert d.dispatch("Forget that explanation").status == "pending"
    assert d.dispatch("yes").status == "done"
    assert "lesson" not in lib.read_memory(ref)
    assert_absent(lib, "copperquill", "duskquill", "amberquill")
    assert worker.control(lib.db_path)["recent"] == []


def test_withdrawal_survives_restart_rebuild_and_reviewed_model_input(lib):
    saved = capture(lib)
    ref = saved["ref"]
    item = Lesson.from_note(lib.read_memory(ref)).activate(lib)
    teacher = BrainService(lib.root, lib.db_path)
    teacher.record_review(item.concept, 3, 2, "independent practice")
    review = teacher.read_note(item.concept)
    claim, summary = derivatives(lib, ref)
    other = lib.capture_memory(
        "Independent caching experiment", kind="interest", links=[summary["ref"]]
    )
    other_claim = lib.capture_memory(
        "Separate hypothesis", kind="inference", evidence=[other["ref"]]
    )
    with lib.transaction() as conn:
        key = conn.execute(
            "SELECT id FROM passages WHERE ref=?", (summary["ref"],)
        ).fetchone()[0]
        conn.execute("INSERT INTO passage_vectors VALUES(?,?)", (key, b"vectorproof"))
        independent = conn.execute(
            "SELECT id FROM passages WHERE ref=?", (other_claim["ref"],)
        ).fetchone()[0]
        conn.execute(
            "INSERT INTO passage_vectors VALUES(?,?)", (independent, b"preserved")
        )
    d = Dispatcher(lib)
    d.focus = claim
    why = d.dispatch("Why do you think that?").text
    assert "unconfirmed" in why and CLAIM in why and TASK in why
    d.focus = lib.read_memory(ref)
    assert (
        "Replace your explanation"
        in d.dispatch("Correct my explanation to " + CORRECTED).text
    )
    assert d.dispatch("Yes").status == "done"
    changes = d.dispatch("What changed in my understanding of caching?").text
    assert "Your correction" in changes and CORRECTED in changes
    assert REASON not in changes and "1" in changes
    assert (
        "Independent caching experiment"
        in d.dispatch("What have I been interested in lately?").text
    )
    assert "Separate hypothesis" == lib.read_memory(other_claim["ref"])["body"]
    forbidden = (
        "copperquill",
        "duskquill",
        "amberquill",
        CLAIM,
        SUMMARY,
        "vectorproof",
    )
    assert_absent(lib, *forbidden)
    with lib.transaction() as conn:
        for record in (claim, summary):
            key = record["ref"]
            assert not conn.execute(
                "SELECT 1 FROM documents WHERE ref=?", (key,)
            ).fetchone()
            for table in ("links", "evidence"):
                assert not conn.execute(
                    f"SELECT 1 FROM {table} WHERE src=? OR dst=?", (key, key)
                ).fetchone()
            assert key not in json.dumps(worker.control(lib.db_path))
        assert [
            tuple(row) for row in conn.execute("SELECT * FROM passage_vectors")
        ] == [(independent, b"preserved")]
    assert summary["ref"] not in Path(lib.read_memory(other["ref"])["path"]).read_text()
    lib.close()
    again = MemoryService(lib.root, lib.db_path, {})
    try:
        again.reindex_memories()
        assert_absent(again, *forbidden)
        current = again.read_memory(ref)
        assert current["lesson"]["corrected"]
        assert again.read_memory(other_claim["ref"])["body"] == "Separate hypothesis"
        with pytest.raises(ValueError):
            again.capture_memory(
                CLAIM, kind="inference", evidence=[ref], retry_key="claim"
            )
        with pytest.raises(ValueError):
            again.edit_lesson(
                ref,
                current["revision"],
                "save",
                exchange=exchange(),
                reasoning="copperquill",
            )
        with pytest.raises(ValueError):
            again.publish_suggestion(ref, saved["revision"], CLAIM, "retry")
        chat = PlanChat(None, None, "offline")
        open_reviewed(
            Lesson.from_note(current),
            again,
            chat,
            {"lesson_task": TASK, "learner_explanation": CORRECTED},
            live=False,
        )
        again.revise_memory(ref, "forget")
        again.reindex_memories()
        assert_absent(again, *forbidden, CORRECTED)
        assert teacher.read_note(item.concept) == review
        assert (
            again.read_memory(other["ref"])["body"] == "Independent caching experiment"
        )
    finally:
        again.close()


def test_in_flight_offsets_cannot_publish_after_withdrawal(lib, monkeypatch):
    task = capture(lib)
    entered, finish = Event(), Event()
    original = lesson.consolidate

    def slow(*args):
        data = original(*args)
        entered.set()
        assert finish.wait(8)
        return data

    monkeypatch.setattr(lesson, "consolidate", slow)
    with ThreadPoolExecutor(1) as jobs:
        future = jobs.submit(worker.run_one, lib, lib.db_path, idle_seconds=0)
        try:
            assert entered.wait(8)
            lib.edit_lesson(task["ref"], task["revision"], "remove")
        finally:
            finish.set()
        assert future.result(timeout=8) == "lost"
    assert worker.control(lib.db_path)["recent"] == []
    lib.reindex_memories()
    assert "lesson" not in lib.read_memory(task["ref"])
    assert_absent(lib, "copperquill", "amberquill")


def test_pause_private_scope_and_stale_selection(lib, tmp_path):
    other = MemoryService(tmp_path / "other", tmp_path / "other.db", {})
    try:
        first = capture(lib)
        second = capture(other)
        assert first["ref"] == second["ref"]
        d = Dispatcher(lib)
        d.focus = first
        d.dispatch("Forget this lesson context")
        d.service = other
        assert d.dispatch("yes").status == "failed"
        assert REASON in str(other.read_memory(second["ref"]))
        d.service = lib
        d.focus = first
        d.dispatch("forget that note")
        d.focus = lib.capture_memory("different note")
        assert d.dispatch("yes").status == "failed"
        assert lib.read_memory(first["ref"])
        assert "Automatic capture is off" in d.dispatch("Memory status").text
        assert "paused" in d.dispatch("Pause memory").text
        again = MemoryService(lib.root, lib.db_path, {})
        assert again.memory_state()[0] and not other.memory_state()[0]
        with pytest.raises(ValueError, match="paused"):
            again.edit_lesson(
                first["ref"], first["revision"], "save", exchange=exchange(), **WORDS
            )
        assert "Private session" in d.dispatch("Start a private session").text
        assert "Private session" in d.dispatch("Resume memory").text
        assert not again.memory_state()[0] and not Dispatcher(again).private
        d.focus = first
        assert (
            d.dispatch("Correct my explanation to " + CORRECTED).status == "unavailable"
        )
        assert d.dispatch("Forget lesson context").status == "pending"
        assert d.dispatch("yes").status == "done"
        assert d.dispatch("End private session").status == "done" and not d.private
        assert REASON in str(other.read_memory(second["ref"]))
        again.close()
    finally:
        other.close()


@pytest.mark.parametrize("operation", ["exclude", "external", "missing"])
def test_read_only_sources_and_late_filesystem_notification(lib, tmp_path, operation):
    folder = tmp_path / "import"
    folder.mkdir()
    original = folder / "lighthouse.md"
    original.write_text("A visit to marzipanshore")
    source = "archive:lighthouse.md"
    vault = MemoryService(lib.root, lib.db_path, {"archive": folder})
    try:
        claim, summary = derivatives(vault, source)
        paths = [
            Path(vault.read_memory(item["ref"])["path"]) for item in (claim, summary)
        ]
        other = vault.capture_memory("Independent memory", links=[claim["ref"]])
        d = Dispatcher(vault)
        d.focus = vault.read_memory(source)
        if operation == "exclude":
            prompt = d.dispatch("Forget that note")
            assert "read-only original stays" in prompt.text
            assert d.dispatch("yes").status == "done"
            assert original.read_text() == "A visit to marzipanshore"
        else:
            if operation == "external":
                original.write_text("A different visit")
            else:
                original.unlink()
            with patch.object(vault, "_sync"):
                assert not vault.recall(SUMMARY)["results"]
        assert not any(path.exists() for path in paths)
        assert not vault.read_memory(other["ref"])["links"]
        assert_absent(vault, "marzipanshore", CLAIM, SUMMARY)
        if operation != "exclude":
            original.write_text("A visit to marzipanshore")
        vault.reindex_memories()
        assert_absent(vault, CLAIM, SUMMARY)
        assert not vault.recall(SUMMARY)["results"]
        assert not worker.control(vault.db_path)["recent"]
        if operation == "exclude":
            with pytest.raises(KeyError):
                vault.read_memory(source)
    finally:
        vault.close()


def test_linked_sources_survive_when_only_one_explanation_changes(lib):
    first = capture(lib)
    second = lib.capture_memory("Another independent caching example", kind="task")
    lib.edit_lesson(
        second["ref"], second["revision"], "save", exchange=exchange(), **WORDS
    )
    both = lib.capture_memory(
        "Combined caching theory",
        kind="summary",
        evidence=[first["ref"], second["ref"]],
    )
    independent = lib.capture_memory(
        "Other caching theory", kind="inference", evidence=[second["ref"]]
    )
    d = Dispatcher(lib)
    assert "records · 2" in d.dispatch("What did we leave unresolved?").text
    d.focus = first
    d.dispatch("forget my explanation")
    assert d.dispatch("yes").status == "done"
    assert "records · 1" in d.dispatch("What did we leave unresolved?").text
    with pytest.raises(KeyError):
        lib.read_memory(both["ref"])
    assert "Other caching theory" == lib.read_memory(independent["ref"])["body"]
    lib.reindex_memories()
    assert lib.read_memory(second["ref"])["lesson"]["learner_explanation"] == REASON
    assert "lesson" not in lib.read_memory(first["ref"])


def test_changed_task_and_restored_stale_excerpts_cannot_reauthorize_a_lesson(lib):
    saved = capture(lib)
    ref = saved["ref"]
    claim, summary = derivatives(lib, ref)
    path = Path(lib.read_memory(ref)["path"])
    before = path.read_bytes()
    path.write_bytes(before.replace(b"copperquill", b"forgedquill"))
    with patch.object(lib, "_sync"), pytest.raises(KeyError):
        lib.read_memory(summary["ref"])
    assert_absent(lib, CLAIM, SUMMARY)
    assert not worker.control(lib.db_path)["recent"]
    path.write_bytes(before)
    lib.reindex_memories()
    assert "lesson" not in lib.read_memory(ref)
    assert b"copperquill" not in lib.catalog.read_bytes().lower()
    with pytest.raises(KeyError):
        lib.read_memory(claim["ref"])


def test_late_revocation_after_lookup_never_calls_the_provider(lib):
    from brain.live_session import Observation, respond

    item = lib.capture_memory("periwinklecanary and windmills")
    state = lib.memory_state()
    search = lib.recall

    def forget(*args, **kwargs):
        hits = search(*args, **kwargs)
        assert "periwinklecanary" in str(hits)
        lib.revise_memory(item["ref"], "forget")
        return hits

    note = Observation(
        session_id="test", text="windmills", modality="text", origin="keyboard"
    )
    chat = PlanChat(None, None, "offline")
    with patch.object(lib, "recall", forget), patch.object(chat, "stream") as stream:
        with pytest.raises(ValueError, match="Memory changed"):
            list(
                respond(
                    note,
                    lib,
                    "Discuss",
                    Event(),
                    chat=chat,
                    use_memories=True,
                    memory_scope=(state, {}),
                )
            )
        stream.assert_not_called()


def test_explicit_correction_rechecks_original_review_and_source(lib):
    task = capture(lib)
    d = Dispatcher(lib)
    d.focus = task
    request = d.prepare("Correct my explanation to " + CORRECTED, reviewed_voice=True)
    assert d.execute(*request).status == "pending"
    assert d.dispatch("Yes").status == "done"
    record = lib.read_memory(task["ref"])
    assert record["lesson"]["events"][0]["source"] == "reviewed-voice"
    assert d.dispatch("Forget my explanation").status == "pending"
    lib.edit_lesson(task["ref"], record["revision"], "remove")
    assert d.dispatch("yes").status == "failed"
    assert (
        d.propose({"name": "memory_control", "args": {"command": "resume"}}, "").status
        == "failed"
    )


def test_link_edit_arriving_before_watcher_cannot_partially_delete_source(lib):
    task = capture(lib)
    source = Path(lib.read_memory(task["ref"])["path"])
    first = lib.capture_memory("Independent note", links=[task["ref"]])
    second = lib.capture_memory("Second note", links=[task["ref"]])
    linked = Path(lib.read_memory(second["ref"])["path"])
    linked.write_bytes(linked.read_bytes().replace(b"Second note", b"External edit"))
    with (
        patch.object(lib, "_sync"),
        pytest.raises(ValueError, match="Linked note changed"),
    ):
        lib.revise_memory(task["ref"], "forget", revision=task["revision"])
    assert source.is_file()
    assert task["ref"] in str(lib.read_memory(first["ref"])["links"])
    assert worker.control(lib.db_path)["counts"] == {"queued": 1}
    lib.revise_memory(task["ref"], "forget", revision=task["revision"])
    assert not source.exists()
    assert not lib.read_memory(first["ref"])["links"]
    assert lib.read_memory(second["ref"])["body"] == "External edit"
    assert task["ref"].encode() not in linked.read_bytes()
