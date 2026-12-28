import io
import json
import socket
from contextlib import contextmanager

import pytest

from brain import worker
from brain.memory import MemoryService


@pytest.fixture
def library(tmp_path, monkeypatch):
    def offline(*args, **kwargs):
        pytest.fail("Unexpected network access")

    monkeypatch.setattr(socket, "create_connection", offline)
    monkeypatch.delenv("AI_TEACHER_LOCAL_MODEL", raising=False)
    return MemoryService(tmp_path / "vault", tmp_path / "brain.db")


def run(lib, **options):
    return worker.run_one(lib, lib.db_path, idle_seconds=0, **options)


def test_outline_worker_leaves_local_model_jobs_queued(library, monkeypatch):
    db = library.db_path
    note = library.capture_memory("An observatory trip", kind="note")
    worker.enqueue(db, note["ref"], note["revision"], operation="local")
    monkeypatch.setenv("AI_TEACHER_OUTLINES_ONLY", "1")
    assert worker._claim(db, 30) is None
    worker.enqueue(db, note["ref"], note["revision"], operation="outline")
    assert worker._claim(db, 30)["operation"] == "outline"


def test_zero_launch_limit_defers_local_model_and_keeps_templates(library, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "0")
    db = library.db_path
    note = library.capture_memory("An observatory trip", kind="note")
    worker.enqueue(db, note["ref"], note["revision"], operation="local")
    worker.enqueue(db, note["ref"], note["revision"], operation="outline")
    assert run(library) == "done"
    assert run(library) == "waiting"
    assert worker.control(db)["counts"] == {"done": 1, "queued": 1}


def test_worker_context_includes_schema_and_does_not_retry_overflow(
    library, monkeypatch
):
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", "128")
    db = library.db_path
    note = library.capture_memory("Private fixture", kind="note")
    worker.enqueue(db, note["ref"], note["revision"], operation="local")
    assert run(library) == "failed"
    state = worker.control(db)
    assert state["recent"][0]["error"] == "context_limit"
    assert "Private fixture" not in repr(state)
    assert run(library) == "waiting"


def test_worker_retry_stays_within_the_daily_launch_cap(library, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "1")
    note = library.capture_memory("Fixture", kind="note")
    worker.enqueue(library.db_path, note["ref"], note["revision"], operation="local")

    def fail(*args):
        raise OSError("Unreachable")

    monkeypatch.setattr(worker, "generate", fail)
    monkeypatch.setattr(worker.time, "time", lambda: 10_000)
    assert run(library) == "queued"
    monkeypatch.setattr(worker.time, "time", lambda: 11_000)
    assert run(library) == "waiting"
    assert worker.control(library.db_path)["recent"][0]["attempts"] == 1


def test_restart_after_publication(library, monkeypatch):
    note = library.capture_memory("Cooperative puzzle", kind="idea")
    db = library.db_path
    job = worker._claim(db, 30)
    assert job["id"] == worker.enqueue(db, note["ref"], note["revision"])
    assert worker._claim(db, 30) is None
    library.publish_suggestion(note["ref"], note["revision"], "Experiment", job["id"])
    library.catalog.unlink()
    lib2 = MemoryService(library.root, db)
    assert run(lib2) == "waiting"
    monkeypatch.setattr(worker.time, "time", lambda: job["ready"] + 1)
    assert run(lib2) == "done"
    assert worker.control(db)["counts"] == {"done": 1}
    files = list((lib2.root / "memories" / "Assistant").glob("*.md"))
    assert len(files) == 1
    assert "Experiment" in files[0].read_text(encoding="utf-8")
    lib2.revise_memory(note["ref"], "forget")
    assert not files[0].exists()


def test_idle_budget_and_cancel(library, monkeypatch):
    db = library.db_path
    note = library.capture_memory("Prototype", kind="project")
    job_id = worker.enqueue(db, note["ref"], note["revision"])
    assert worker.control(db, "pause")["paused"]
    assert run(library) == "waiting"
    worker.control(db, "resume")
    assert run(library, daily_limit=0) == "waiting"
    assert worker.control(db)["recent"][0]["attempts"] == 0
    conditions = iter([True, True, False])
    monkeypatch.setattr(worker, "available", lambda seconds: next(conditions))
    assert run(library) == "queued"
    assert worker.control(db)["recent"][0]["attempts"] == 0
    assert worker.control(db, "cancel", job_id)["counts"] == {"cancelled": 1}
    assert not (library.root / "memories" / "Assistant").exists()


@pytest.mark.parametrize("when", ["before", "during"])
def test_forget(library, monkeypatch, when):
    note = library.capture_memory("a private source")
    db = library.db_path
    worker.enqueue(db, note["ref"], note["revision"], operation="local")

    def forget(*args):
        library.revise_memory(note["ref"], "forget")
        return "discard this", {}

    if when == "before":
        forget()
    monkeypatch.setattr(worker, "generate", forget)
    assert run(library) == ("waiting" if when == "before" else "lost")
    assert not worker.control(db)["recent"]
    assert not list(library.root.glob("memories/*/*.md"))
    assert "private source" not in json.dumps(worker.control(db))


def test_retry_limit(library, monkeypatch):
    note = library.capture_memory("secret")
    worker.enqueue(library.db_path, note["ref"], note["revision"], operation="local")

    def fail(*args):
        raise OSError("secret")

    monkeypatch.setattr(worker, "generate", fail)
    for i, expected in enumerate(["queued", "queued", "failed", "waiting"]):
        monkeypatch.setattr(worker.time, "time", lambda i=i: 10000 + 10 * i)
        assert run(library) == expected
    state = worker.control(library.db_path)
    assert state["recent"][0]["error"] == "OSError"
    assert "secret" not in json.dumps(state)


def test_local_generation(library, monkeypatch):
    @contextmanager
    def request(path, payload):
        if path == "/api/show":
            yield io.BytesIO(b'{"details":{"format":"gguf"}}')
        else:
            assert payload["keep_alive"] == 0
            assert "Puzzle" in payload["prompt"]
            answer = json.dumps(
                {"experiment": "Try drawing a map", "check": "Can a friend solve it?"}
            )
            events = [{"response": answer}, {"done": True, "done_reason": "stop"}]
            yield io.BytesIO(b"\n".join(json.dumps(e).encode() for e in events))

    monkeypatch.setattr(worker, "_request", request)
    monkeypatch.setenv("AI_TEACHER_LOCAL_MODEL", "qwen3:4b")
    note = library.capture_memory("Puzzle", kind="idea")
    assert run(library) == "done"
    file = next(library.root.glob("memories/Assistant/*.md"))
    assert "Try drawing a map" in file.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="GGUF"):
        worker.generate(note, "remote:cloud", lambda: None)
