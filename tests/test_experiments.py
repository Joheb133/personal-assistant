"""Exercise creative proposals using only disposable synthetic vaults."""

from datetime import timedelta
from pathlib import Path

import pytest

from brain.activity import Activity
from brain.experiments import suggest
from brain.memory import MemoryService
from brain.models import now


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    old = tmp_path / "ideas"
    old.mkdir()
    return MemoryService(tmp_path / "vault", tmp_path / "test.db", {"old": old})


def restart(lib):
    return MemoryService(lib.root, lib.db_path, {"old": lib.roots["old"]})


def pair(lib):
    topic = lib.capture_memory("John Searle and the Chinese Room", kind="discussion")
    work = lib.capture_memory("My two-player puzzle game prototype", kind="idea")
    return topic["ref"], work["ref"]


def test_grounding_reuse_and_feedback(library):
    topic, work = pair(library)
    originals = [library.read_memory(ref) for ref in (topic, work)]
    assert suggest(library, context="Prune my roses") is None
    proposal = suggest(library, context="What about Searle?")
    assert proposal["minutes"] == 10
    assert "rulebook" in proposal["experiment"]
    assert "change your view" in proposal["follow_up"]
    assert [s["ref"] for s in proposal["sources"]] == [topic, work]
    assert [s["excerpt"] for s in proposal["sources"]] == [n["body"] for n in originals]
    note = library.read_memory(proposal["ref"])
    assert note["origin"] == "assistant" and note["kind"] == "suggestion"
    assert set(note["evidence"]) == {topic, work}
    assert [library.read_memory(n["ref"])["revision"] for n in originals] == [
        n["revision"] for n in originals
    ]
    assert suggest(restart(library), ref=work) == proposal
    assert library.reindex_memories()["documents"] == 3
    assert suggest(library, ref=topic, proactive=True) is None
    library.record_feedback(proposal["suggestion_id"], "dismissed")
    library.revise_memory(topic, "correct", "John Searle’s Chinese Room experiment")
    assert suggest(library, ref=work) is None
    assert restart(library).reindex_memories()["documents"] == 2
    assert suggest(restart(library), context="puzzle game") is None
    library.capture_memory("Another game prototype", kind="project")
    library.capture_memory("Chinese Room and the mind", kind="interest")
    assert suggest(restart(library)) is None


def test_find_older_work_beyond_recent_window(library):
    game = library.capture_memory(
        "An asymmetric boardgame for two players", kind="project"
    )
    for i in range(35):
        library.capture_memory(f"Watering schedule {i}", kind="project")
    topic = library.capture_memory("Read John Searle", kind="interest")
    proposal = suggest(library, ref=topic["ref"])
    assert proposal["sources"][1]["ref"] == game["ref"]
    library.revise_memory(proposal["ref"], "forget")
    assert suggest(restart(library), ref=topic["ref"]) is None


def test_context_gating_and_no_derivative_rabbit_hole(library):
    game = library.capture_memory("A game about pigeons", kind="project")
    library.capture_memory("Learn French cooking", kind="interest")
    library.capture_memory("Chinese Room", kind="summary", evidence=[game["ref"]])
    assert suggest(library) is None
    source = library.capture_memory("John Searle", kind="interest")
    assert suggest(library, ref="missing") is None
    assert suggest(library, ref=game["ref"], context="French cooking") is None
    library.revise_memory(source["ref"], "archive")
    assert suggest(library) is None


def test_pause_defer_snooze_and_accept(library):
    _, work = pair(library)
    later = (now() + timedelta(days=1)).isoformat()
    library.record_feedback("", "pause")
    assert suggest(library) is None
    library.record_feedback("", "resume")
    library.revise_memory(work, "defer", until=later)
    assert suggest(library) is None
    library.revise_memory(work, "resume")
    proposal = suggest(library)
    key = proposal["suggestion_id"]
    library.record_feedback(key, "snoozed", later)
    assert suggest(restart(library)) is None
    library.record_feedback(key, "snoozed", (now() - timedelta(days=1)).isoformat())
    assert suggest(library, ref=work)["ref"] == proposal["ref"]
    library.record_feedback(key, "accepted")
    assert suggest(library) is None


def test_article_context_survives_progress_and_forget(library):
    a = Activity(
        library,
        {
            "title": "John Searle",
            "url": "https://wiki.invalid/searle",
            "kind": "article",
        },
    )
    a.record_question("Can symbols convey meaning?", "Confidential generated answer")
    library.capture_memory("Puzzle game prototype", kind="project")
    proposal = suggest(library, ref=a.ref)
    assert "Can symbols" in proposal["sources"][0]["excerpt"]
    assert "Confidential" not in repr(proposal)
    a.record_question("Could we build a rulebook?", "Second answer")
    refreshed = suggest(library, ref=a.ref)
    assert refreshed["ref"] == proposal["ref"]
    assert refreshed["suggestion_id"] == proposal["suggestion_id"]
    assert "build a rulebook" in refreshed["sources"][0]["excerpt"]
    a.stop()
    library.revise_memory(a.ref, "forget")
    assert restart(library).reindex_memories()["documents"] == 1
    assert not list((library.root / "memories" / "Assistant").glob("*.md"))


def test_legacy_read_only_and_exclusion(library):
    path = library.roots["old"] / "Hidden world.md"
    path.write_text("Worldbuilding for my fantasy novel", encoding="utf-8")
    initial = path.read_bytes(), path.stat().st_mtime_ns
    library.capture_memory("How does a rain shadow form?", kind="question")
    proposal = suggest(library, ref="old:Hidden world.md")
    assert "mountain" in proposal["experiment"]
    derived = Path(library.read_memory(proposal["ref"])["path"])
    library.revise_memory("old:Hidden world.md", "exclude")
    assert not derived.exists()
    assert suggest(restart(library)) is None
    assert (path.read_bytes(), path.stat().st_mtime_ns) == initial


def test_unanswered_question_is_valid_evidence_for_an_experiment(library):
    a = Activity(
        library,
        {
            "title": "Philosophy seminar",
            "url": "https://wiki.invalid/mind",
            "kind": "article",
        },
    )
    library.capture_memory("Cooperative game prototype", kind="project")
    assert suggest(library, ref=a.ref) is None
    a.begin_question("What does Searle mean by understanding?")
    a.stop()
    proposal = suggest(restart(library), ref=a.ref)
    assert "Searle" in proposal["sources"][0]["excerpt"]
    assert "rulebook" in proposal["experiment"]


def test_link_and_unlisted_subject(library):
    topic = library.capture_memory("Cinematography in silent films", kind="interest")
    project = library.capture_memory(
        "A dashboard for exploring cinematography", kind="project"
    )
    hit = suggest(library)
    assert "cinematography" in hit["why"]
    assert "screen" in hit["experiment"]
    library.revise_memory(project["ref"], "forget")
    idea = library.capture_memory(
        "YouTube video about chess", kind="idea", links=[topic["ref"]]
    )
    assert "openings" in suggest(library, ref=idea["ref"])["experiment"]


@pytest.mark.parametrize(
    ("interest", "project", "keyword"),
    [
        ("Gradient descent", "A puzzle game", "score"),
        ("Spaced repetition", "A tracker app", "prediction"),
        ("Personal growth", "A YouTube video", "narration"),
    ],
)
def test_specific_experiment(library, interest, project, keyword):
    library.capture_memory(interest, kind="interest")
    library.capture_memory(project, kind="project")
    assert keyword in suggest(library)["experiment"]
