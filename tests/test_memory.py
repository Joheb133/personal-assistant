from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

import pytest

from brain.memory import MemoryService
from brain.models import now
from brain.service import BrainService


@pytest.fixture
def library(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    return MemoryService(tmp_path / "vault", tmp_path / "brain.db", {"old": old})


def restart(lib):
    return MemoryService(lib.root, lib.db_path, {"old": lib.roots["old"]})


def test_capture_and_restore(library):
    saved = library.capture_memory(
        "A line\n\nA quotation 🎬", kind="quote", retry_key="msg:1", locator="scene 4"
    )
    assert library.capture_memory("retry", retry_key="msg:1") == saved
    assert library.read_memory(saved["ref"])["body"] == "A line\n\nA quotation 🎬"
    library.capture_memory("https://example.com/lecture", kind="resource")
    library.capture_memory("something strange", kind="arbitrary")
    library.catalog.unlink()
    lib = restart(library)
    assert lib.reindex_memories()["documents"] == 3
    assert lib.read_memory(saved["ref"])["locator"] == "scene 4"
    assert len(lib.recall(kind="resource")["results"]) == 1
    assert len(lib.recall(offset=1, limit=1)["results"]) == 1


def test_learning_only_by_choice(library):
    teacher = BrainService(library.root, library.db_path)
    interest = library.capture_memory(
        "Discuss John Searle", kind="interest", motivation="AI and the human mind"
    )
    ref = interest["ref"]
    assert (
        library.recall(kind="interest")["results"][0]["motivation"]
        == "AI and the human mind"
    )
    assert teacher.get_study_agenda() == []
    assert (
        library.start_learning(ref, "searle", "Philosophy")["concept"]["mastery"] == 0
    )
    assert library.read_memory(ref)["teaching"] == ["concept:searle"]
    teacher.record_review("searle", 3, 2, "practice")
    assert library.start_learning(ref, "searle", "changed")["concept"]["mastery"] == 2
    assert teacher.read_note("searle")["frontmatter"]["title"] == "Philosophy"


def test_recall_read_only(library):
    old = library.roots["old"]
    path = old / "Sesotho.md"
    path.write_text(
        "#video\nA childhood trip to Lesotho. Who left? Who came back?",
        encoding="utf-8",
    )
    initial = path.read_bytes(), path.stat().st_mtime_ns
    ref = "old:Sesotho.md"
    for other in ("Biology", "Music", "Maps"):
        library.capture_memory(other)
    found = library.recall("video about returning home and growth")
    assert ref in [r["ref"] for r in found["results"]]
    with pytest.raises(ValueError):
        library.revise_memory(ref, "forget")
    with pytest.raises(ValueError):
        library.revise_memory(ref, "correct", "bad")
    output = library.capture_memory(
        "Filming a personal documentary", kind="inference", evidence=[ref]
    )
    assert library.read_memory(output["ref"])["origin"] == "assistant"
    assert library.revise_memory(ref, "exclude")["original_retained"]
    assert (path.read_bytes(), path.stat().st_mtime_ns) == initial
    assert restart(library).reindex_memories()["documents"] == 3
    assert not library.recall(vault="old")["results"]


def test_correction_forget_and_stale_jobs(library):
    item = library.capture_memory("Prefer biographies", retry_key="a")
    ref = item["ref"]
    derived = library.publish_suggestion(
        ref, item["revision"], "A biography project", "j"
    )
    library.capture_memory(
        "related recommendation", evidence=[derived["ref"]], kind="summary"
    )
    updated = library.revise_memory(ref, "correct", "Prefer essays")
    assert library.reindex_memories()["documents"] == 1
    with pytest.raises(ValueError):
        library.publish_suggestion(ref, item["revision"], "stale", "j")
    with pytest.raises(ValueError):
        library.revise_memory(ref, "forget", revision=item["revision"])
    library.revise_memory(ref, "forget")
    with pytest.raises(KeyError):
        library.publish_suggestion(ref, updated["revision"], "stale", "new")
    with pytest.raises(ValueError):
        library.capture_memory("Prefer biographies", retry_key="a")
    assert restart(library).reindex_memories()["documents"] == 0
    assert not list((library.root / "memories").rglob("*.md"))


def test_connections_and_feedback(library):
    idea = library.capture_memory("Living weather", kind="idea")["ref"]
    project = library.capture_memory("Prototype", kind="project", links=[idea])["ref"]
    hit = library.suggest_connections(ref=project)[0]
    assert hit["ref"] == idea and "Living weather" in hit["experiment"]
    key = hit["suggestion_id"]
    library.record_feedback(key, "snoozed", (now() + timedelta(days=1)).isoformat())
    assert library.suggest_connections(ref=project) == []
    library.record_feedback(key, "snoozed", (now() - timedelta(days=1)).isoformat())
    assert library.suggest_connections(ref=project)
    library.record_feedback(key, "dismissed")
    library.reindex_memories()
    assert restart(library).suggest_connections(ref=project) == []
    assert library.read_memory(idea)["body"] == "Living weather"


def test_note_changes_and_deletes(library):
    entry = library.capture_memory("Ancient", kind="idea")
    p = Path(library.read_memory(entry["ref"])["path"])
    p.write_text(
        p.read_text(encoding="utf-8").replace("Ancient", "New"), encoding="utf-8"
    )
    assert library.read_memory(entry["ref"])["body"] == "New"
    p.unlink()
    assert not library.recall()["results"]


def test_retries_across_services(library):
    with ThreadPoolExecutor(4) as threads:
        refs = list(
            threads.map(
                lambda _: restart(library).capture_memory("Game", retry_key="retry")[
                    "ref"
                ],
                range(8),
            )
        )
    assert len(set(refs)) == 1
    assert len(library.recall()["results"]) == 1


def test_legacy_is_not_instruction(library):
    path = library.roots["old"] / "note.md"
    path.write_text(
        "---\nkind: suggestion\nid: ../../x\nevidence: {other: fake}\n---\nContent"
    )
    assert library.read_memory("old:note.md")["kind"] == "legacy"
    with pytest.raises(ValueError):
        MemoryService(library.root, library.db_path, {"old": library.root})
    assert "Content" in path.read_text()


def test_project_resumption(library):
    project = library.capture_memory("Build a game", kind="project")["ref"]
    library.capture_memory("Compare fog effects", kind="next_action", links=[project])
    library.capture_memory("Use noise", kind="decision", links=[project])
    library.capture_memory("Unrelated purchase", kind="decision")
    library.capture_memory("Learn shading", kind="interest", links=[project])
    context = restart(library).get_briefing(project)
    assert context["work"][0]["excerpt"] == "Compare fog effects"
    assert [r["title"] for r in context["decisions"]] == ["Use noise"]
    assert context["curiosities"][0]["title"] == "Learn shading"
    assert library.get_briefing()["study"] == []


def test_duplicate_legacy_alias_and_local_config(library, monkeypatch):
    import json

    old = library.roots["old"]
    (old / "entry.md").write_text("Plain markdown")
    with pytest.raises(ValueError):
        MemoryService(library.root, library.db_path, {"one": old, "two": old})
    library.db_path.with_name("brain.db.legacy.json").write_text(
        json.dumps({"backup": str(old)})
    )
    assert (
        MemoryService(library.root, library.db_path).read_memory("backup:entry.md")[
            "body"
        ]
        == "Plain markdown"
    )
    monkeypatch.setenv("AI_TEACHER_LEGACY_VAULTS", "{}")
    assert MemoryService(library.root, library.db_path).recall()["results"] == []


def test_moved_managed_file_and_preserved_derivative(library):
    ref = library.capture_memory("Background", kind="idea")["ref"]
    derived = library.capture_memory("Insight", kind="summary", evidence=[ref])["ref"]
    path = Path(library.read_memory(derived)["path"])
    new = path.parent.parent / "A" / path.name
    new.parent.mkdir()
    path.rename(new)
    assert library.read_memory(derived)["body"] == "Insight"
    library.revise_memory(ref, "defer", until=(now() + timedelta(days=1)).isoformat())
    assert new.is_file()
    assert not library.suggest_connections(context="Background")
    library.reindex_memories()
    library.revise_memory(ref, "forget")
    assert not new.exists()
