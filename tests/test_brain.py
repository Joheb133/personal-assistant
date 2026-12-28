from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fsrs import Scheduler
from pydantic import ValidationError

from brain import vault_io as vault
from brain.models import Concept, now
from brain.seed import seed
from brain.service import BrainService


@pytest.fixture
def brain(tmp_path):
    return BrainService(tmp_path / "vault", tmp_path / "data" / "brain.db")


def source(brain, **kwargs):
    return brain.upsert_source(
        "lesson",
        "video",
        "Visual learning",
        "A [[chunk]]",
        ["learning"],
        requires=[{"concept": "chunk", "target_mastery": 4, "evidence": "minute 20"}],
        **kwargs,
    )


def test_atomic_roundtrip(tmp_path, monkeypatch):
    note = Concept(id="alpha", title="Éire: #1", gaps=["yes", "a\nb"], custom="extra")
    path = tmp_path / "alpha.md"
    body = "\n## Heading\n---\n[[concepts/beta#x|see]] and [[gamma]]"
    vault.write_note(path, note, body)
    assert vault.read_note(path) == (note, body)
    assert vault.wikilinks(body) == {"beta", "gamma"}

    def fail(src, dst):
        assert src.parent == dst.parent
        raise OSError("interrupted")

    monkeypatch.setattr(vault.os, "replace", fail)
    with pytest.raises(OSError):
        vault.write_note(path, note, "replacement")
    assert vault.read_note(path) == (note, body)
    assert list(tmp_path.iterdir()) == [path]


def test_stub_and_graph(brain):
    source(brain, auto_stub=False)
    assert brain.reindex_vault()["notes"] == 1
    source(brain)
    note = brain.read_note("chunk")
    assert note["frontmatter"]["mastery"] == 0
    assert note["required_by_sources"] == ["lesson"]
    assert note["backlinks"] == ["lesson"]
    assert brain.get_learner_context()["dashboard"]["unmet_requirements"][0]["gap"] == 4
    brain.record_review("chunk", 3, 2, "partial")
    source(brain)
    assert brain.read_note("chunk")["frontmatter"]["mastery"] == 2


def test_history_and_retry(brain, monkeypatch):
    source(brain)
    result = brain.record_review("chunk", 4, 4, "transfer", "first", ["example"])
    path = next(brain.root.glob("reviews/????-??/first.md"))
    original = path.read_bytes()
    record, body = vault.read_note(path)
    assert record.mastery_before == 0 and record.mastery_after == 4
    assert record.fsrs.state == "review" and record.fsrs.due > record.timestamp
    assert "transfer" in body
    assert vault.load_card(record.fsrs).last_review == record.timestamp
    with pytest.raises(FileExistsError):
        vault.write_note(path, record, "rewrite")
    second = brain.record_review(
        "chunk", 1, 2, "forgot", "second", ["new"], ["example"]
    )
    assert second["fsrs"]["card_id"] == result["fsrs"]["card_id"]
    assert second["fsrs"]["reps"] == 2 and second["fsrs"]["lapses"] == 1
    edited = brain.upsert_concept(
        "chunk", "Chunking", "revised", ["learning"], strengths=["draws"]
    )
    assert edited["fsrs"] == second["fsrs"] and edited["mastery"] == 2
    assert edited["gaps"] == ["new"]
    before = (brain.root / "concepts/chunk.md").stat().st_mtime_ns
    monkeypatch.setattr(
        Scheduler, "review_card", lambda *a: pytest.fail("graded again")
    )
    assert brain.record_review("chunk", 2, 3, "retry", "first") == result
    assert (brain.root / "concepts/chunk.md").stat().st_mtime_ns == before
    assert path.read_bytes() == original
    assert len(brain.read_note("chunk")["recent_reviews"]) == 2


def test_recover_after_interruption(brain, monkeypatch):
    source(brain)
    write = vault.write_note

    def interrupt(path, note, body):
        if isinstance(note, Concept):
            raise OSError("power failure")
        write(path, note, body)

    with monkeypatch.context() as patch:
        patch.setattr(vault, "write_note", interrupt)
        with pytest.raises(OSError):
            brain.record_review("chunk", 3, 2, "partial", "saved")
    monkeypatch.setattr(
        Scheduler, "review_card", lambda *a: pytest.fail("graded again")
    )
    result = brain.record_review("chunk", 4, 5, "retry", "saved")
    assert result["mastery_after"] == 2
    assert brain.read_note("chunk")["frontmatter"]["fsrs"] == result["fsrs"]


def test_agenda(brain):
    source(brain)
    brain.upsert_concept("base", "Base", "", ["other"], priority="low")
    brain.upsert_concept("chunk", "Chunk", "", ["learning"], prerequisites=["base"])
    brain.upsert_concept("hidden", "Archive", "", [], relevance="archive")
    brain.upsert_concept("old", "Old", "", ["learning"], relevance="maintenance")
    first, last = brain.get_study_agenda(source_id="lesson")
    assert first["id"] == "base" and last["blocked_by"] == ["base"]
    assert last["requirements"] == [
        {
            "source_id": "lesson",
            "concept": "chunk",
            "target_mastery": 4,
            "gap": 4,
            "evidence": "minute 20",
        }
    ]
    brain.record_review("base", 3, 2, "ready")
    assert brain.get_study_agenda()[0]["id"] == "chunk"
    brain.record_review("old", 4, 5, "solid")
    path = brain.root / "concepts/old.md"
    old, body = vault.read_note(path)
    old.fsrs.due = now() - timedelta(days=1)
    vault.write_note(path, old, body)
    agenda = brain.get_study_agenda()
    assert [i["id"] for i in agenda] == ["old", "chunk", "base"]
    assert any("FSRS" in reason for reason in agenda[0]["reason"])
    assert brain.get_learner_context()["dashboard"]["due_count"] == 1
    brain.record_review("chunk", 4, 4, "transfer")
    assert brain.get_study_agenda(source_id="lesson")[0]["requirements"] == []


def test_search_manual_edit_delete(brain):
    source(brain)
    brain.upsert_concept(
        "chunk", "Visual grouping", "oldword", ["learning"], gaps=["compression"]
    )
    assert len(brain.search_vault("visual")) == 2
    assert brain.search_vault("visual", type="source")[0]["neighbors"]["requires"] == [
        "chunk"
    ]
    assert brain.search_vault("compression", domain="learning")[0]["id"] == "chunk"
    assert not brain.search_vault("visual", domain="other")
    path = brain.root / "concepts/chunk.md"
    path.write_text(
        path.read_text(encoding="utf-8").replace("oldword", "newword"), encoding="utf-8"
    )
    assert brain.search_vault("newword") and not brain.search_vault("oldword")
    (brain.root / "sources/lesson.md").unlink()
    assert not brain.search_vault("visual", type="source")
    assert not brain.read_note("chunk")["required_by_sources"]
    assert not brain.get_study_agenda()[0]["requirements"]


def test_rebuild(brain):
    seed(brain.root)
    pedagogy = brain.get_learner_context()["pedagogy"]
    assert (
        "FSRS recall rating (1\u20134)" in pedagogy and "Mastery (0\u20135)" in pedagogy
    )
    key = "working-memory"
    result = brain.record_review(key, 3, 2, "initial reasoning", "rev1", ["analogy"])
    brain.log_session("Memory", "Drew a diagram", [key])

    def state():
        return (
            brain.read_note(key),
            brain.get_study_agenda(),
            brain.get_learner_context(),
            brain.search_vault("memory"),
            brain.search_vault("diagram"),
        )

    before = state()
    seed(brain.root)
    brain.db_path.unlink()
    assert brain.reindex_vault() == {
        "notes": 6,
        "edges": 6,
        "requirements": 2,
        "reviews": 1,
        "warnings": [],
    }
    assert before == state()
    assert brain.record_review(key, 4, 5, "retry", "rev1") == result
    assert state() == before


@pytest.mark.parametrize("key", ["../escape", "a/b", "a\\b", "a:stream"])
def test_invalid_ids(brain, key):
    with pytest.raises(ValidationError):
        brain.upsert_concept(key, "Invalid", "", [])


def test_concurrent_retry(brain):
    source(brain)
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda _: brain.record_review("chunk", 3, 2, "same", "shared"), range(4)
            )
        )
    assert results == [results[0]] * 4
    assert brain.read_note("chunk")["frontmatter"]["fsrs"]["reps"] == 1
    assert brain.reindex_vault()["reviews"] == 1


@pytest.mark.parametrize(("rating", "mastery"), [(0, 2), (5, 2), (3, -1), (3, 6)])
def test_invalid_grades_leave_no_record(brain, rating, mastery):
    source(brain)
    with pytest.raises(ValidationError):
        brain.record_review("chunk", rating, mastery, "invalid")
    assert brain.reindex_vault()["reviews"] == 0
    assert brain.read_note("chunk")["frontmatter"]["fsrs"]["state"] == "new"


def test_drafts_do_not_break_queries(brain):
    source(brain)
    drafts = {
        "concepts/draft.md": "# Untitled",
        "reviews/draft.md": "---\ntype: review\nrating: 8\n---",
        "sessions/draft.md": "---\n- list\n---",
        "sources/draft.md": "---\ntitle: [broken\n---",
        "sources/unknown.md": "---\ntype: [source]\n---",
    }
    for name, text in drafts.items():
        path = brain.root / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    assert brain.search_vault("visual")
    assert brain.get_study_agenda()[0]["id"] == "chunk"
    for result in (brain.get_learner_context(), brain.reindex_vault()):
        assert {
            w["path"] for w in result["warnings"] if w["code"] == "invalid_note"
        } == drafts.keys()
    for name in drafts:
        (brain.root / name).unlink()
    assert brain.get_learner_context()["warnings"] == []


def test_partial_upserts(brain):
    before = source(
        brain, priority="high", relevance="interest", url="https://example.org"
    )
    after = brain.upsert_source("lesson", "video", "Edited")
    for field in ("priority", "relevance", "requires", "url", "domains"):
        assert after[field] == before[field]
    assert brain.read_note("lesson")["body"] == "A [[chunk]]"
    before = brain.upsert_concept(
        "chunk",
        "Chunk",
        "keep",
        ["topic"],
        "maintenance",
        "low",
        ["base"],
        ["gap"],
        ["skill"],
    )
    after = brain.upsert_concept("chunk", "Renamed")
    for field in (
        "priority",
        "relevance",
        "domains",
        "prerequisites",
        "gaps",
        "strengths",
    ):
        assert after[field] == before[field]
    assert brain.read_note("chunk")["body"] == "keep"
    assert (
        brain.upsert_source("lesson", "video", "Edited", requires=[], url="")[
            "requires"
        ]
        == []
    )
    assert brain.upsert_concept("chunk", "Chunk", body="", gaps=[])["gaps"] == []
    assert brain.read_note("chunk")["body"] == ""


def test_orphaned_pending_review(brain, monkeypatch):
    source(brain)
    with monkeypatch.context() as patch:

        def interrupt(*args):
            raise OSError("interrupted")

        patch.setattr(vault, "write_note", interrupt)
        with pytest.raises(OSError):
            brain.record_review("chunk", 3, 2, "partial", "saved")
    original = brain.root / "concepts/chunk.md"
    original.rename(original.with_name("renamed.md"))
    assert brain.read_note("chunk")["frontmatter"]["mastery"] == 0
    assert not (brain.root / ".brain-pending.json").exists()
    for result in (brain.reindex_vault(), brain.get_learner_context()):
        (warning,) = result["warnings"]
        assert warning["code"] == "orphaned_review"
        assert (brain.root / warning["path"]).is_file()
    assert brain.record_review("chunk", 4, 3, "fresh")["mastery_after"] == 3


def test_review_id_collision(brain):
    source(brain)
    brain.upsert_concept("other", "Other")
    brain.record_review("chunk", 3, 2, "partial", "shared")
    with pytest.raises(ValueError, match="review_id shared.*chunk.*other"):
        brain.record_review("other", 4, 4, "different", "shared")
    assert brain.read_note("other")["recent_reviews"] == []


def test_reactivate_source_and_diagnose_prerequisites(brain):
    source(brain, relevance="archive")
    assert not brain.get_study_agenda()
    brain.upsert_source("lesson", "video", "Lesson", relevance="active")
    assert brain.get_study_agenda(source_id="lesson")[0]["id"] == "chunk"
    brain.upsert_concept(
        "chunk",
        "Chunk",
        "preserved",
        relevance="archive",
        prerequisites=["base", "missing", "old"],
    )
    brain.upsert_concept("base", "Base", prerequisites=["chunk"])
    brain.upsert_concept("old", "Old", relevance="archive")
    brain.upsert_source("lesson", "video", "Lesson")
    assert brain.read_note("chunk")["body"] == "preserved"
    items = {i["id"]: i["reason"] for i in brain.get_study_agenda(source_id="lesson")}
    assert set(items) == {"base", "chunk"}
    assert all(any("cycle" in r for r in reasons) for reasons in items.values())
    assert "Missing prerequisite: missing" in items["chunk"]
    assert "Archived prerequisite: old" in items["chunk"]


def test_nested_metadata_and_strength_history(brain):
    req = {
        "concept": "chunk",
        "target_mastery": 3,
        "evidence": "demo",
        "custom": {"page": 2},
    }
    brain.upsert_source("lesson", "video", "Lesson", requires=[req])
    assert brain.upsert_source("lesson", "video", "Edited")["requires"] == [req]
    path = brain.root / "concepts/chunk.md"
    note, body = vault.read_note(path)
    note.fsrs.custom = {"tag": "keep"}
    note.strengths = ["old", "keep"]
    vault.write_note(path, note, body)
    brain.reindex_vault()
    brain.upsert_concept("chunk", "Chunk")
    brain.record_review(
        "chunk",
        3,
        2,
        "reason",
        "first",
        new_strengths=["new", "keep"],
        resolved_strengths=["old"],
    )
    brain.record_review("chunk", 4, 4, "transfer", "second")
    result = brain.read_note("chunk")
    assert result["frontmatter"]["strengths"] == ["keep", "new"]
    assert result["frontmatter"]["fsrs"]["custom"] == {"tag": "keep"}
    event = next(r for r in result["recent_reviews"] if r["review_id"] == "first")
    assert event["new_strengths"] == ["new", "keep"]
    assert event["resolved_strengths"] == ["old"]


@pytest.mark.skipif(vault.os.name != "nt", reason="Windows sharing violation")
def test_windows_replace_retry(tmp_path, monkeypatch):
    replace = vault.os.replace
    calls = []

    def busy(src, dst):
        calls.append(dst)
        if len(calls) < 3:
            raise PermissionError("busy")
        replace(src, dst)

    monkeypatch.setattr(vault.os, "replace", busy)
    path = tmp_path / "note.md"
    vault.atomic_write(path, "ok")
    assert path.read_text() == "ok" and len(calls) == 3


def test_corrupt_pending_review_is_preserved(brain):
    source(brain)
    pending = brain.root / ".brain-pending.json"
    pending.write_text("{", encoding="utf-8")
    (warning,) = brain.reindex_vault()["warnings"]
    assert (brain.root / warning["path"]).read_text() == "{"
    assert brain.get_study_agenda()[0]["id"] == "chunk"
