"""Exercise opt-in weekly returns with synthetic clocks and temporary notes."""

from contextlib import closing
from datetime import datetime, timedelta

import pytest

from brain import memory, weekly
from brain.activity import Activity
from brain.memory import MemoryService
from brain.models import now


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    clock = [now()]
    monkeypatch.setattr(weekly, "now", lambda: clock[0])
    monkeypatch.setattr(memory, "now", lambda: clock[0])
    service = MemoryService(tmp_path / "vault", tmp_path / "db", {})

    def advance(days):
        clock[0] += timedelta(days=days)

    service.advance = advance
    yield service
    service.close()


def lesson(lib, chapter=None, *, end=18000, pos=60, progress=True):
    a = Activity(
        lib,
        {
            "kind": "video",
            "url": "https://www.youtube.com/watch?v=Example1234",
            "title": "Private test lecture",
            "at": pos,
        },
    )
    if progress:
        a.state["covered"] = [[0, pos]]
    a.state.update(duration=end, chapter=chapter)
    a.touch()
    a.stop()
    return a.ref


def test_real_chapter_media_time_once_per_week_and_single_use(library):
    ref = lesson(library, {"origin": "player", "start": 10, "end": 780})
    original = library.read_memory(ref)
    library.advance(6)
    assert library.get_briefing()["weekly"] is None
    library.advance(1)
    brief = library.get_briefing()
    card = brief["weekly"]
    assert card["ref"] == ref and card["chapter_remaining_seconds"] == 720
    assert "0:12:00" in card["next_step"]
    assert card["resume_url"].endswith("&t=60s")
    assert not brief["experiment"] and not brief["suggestions"] and not brief["study"]
    assert not library.get_briefing()["weekly"]
    assert "Private test lecture" not in library.controls.read_text()
    with pytest.raises(ValueError):
        library.weekly_action("invented", "drop")
    key = card["suggestion_id"]
    with pytest.raises(ValueError):
        library.weekly_action(key, "archive")
    with closing(MemoryService(library.root, library.db_path, {})) as other:
        assert other.weekly_action(key, "continue")["resume_url"] == card["resume_url"]
    with pytest.raises(ValueError):
        library.weekly_action(key, "continue")
    assert library.read_memory(ref) == original
    assert library.preferences()["weekly"]["counts"] == {"shown": 1, "continue": 1}
    library.advance(7)
    assert library.get_briefing()["weekly"] is None


@pytest.mark.parametrize(
    "chapter",
    [
        None,
        {"start": 0, "end": 780, "origin": "transcript"},
        {"start": 0, "end": 30, "origin": "player"},
        {"start": 61, "end": 120, "origin": "player"},
        {"start": 0, "end": 20000, "origin": "player"},
        {"start": 0, "end": "nan", "origin": "player"},
    ],
)
def test_never_infer_a_chapter_length(library, chapter):
    lesson(library, chapter)
    library.advance(8)
    card = library.get_briefing()["weekly"]
    assert card["chapter_remaining_seconds"] is None
    assert "chapter" not in card["next_step"]


@pytest.mark.parametrize("started,pos", [(False, 500), (True, 18000)])
def test_seek_or_completed_video_does_not_create_work(library, started, pos):
    lesson(library, progress=started, pos=pos)
    library.advance(8)
    assert library.get_briefing()["weekly"] is None


def test_an_explicit_open_article_question_beats_a_passive_save(library):
    library.capture_memory("Read Searle someday", kind="interest")
    source = {
        "kind": "article",
        "url": "https://example.test/essay",
        "title": "Philosophy",
        "revision": "1",
    }
    a = Activity(library, source)
    a.observe(
        {
            "session": a.session,
            "seq": 0,
            "epoch": 0,
            "at": 0,
            "heading": "An argument",
            "anchor": "Chinese Room",
        }
    )
    a.update_question(a.begin_question("A private question"), "open")
    a.stop()
    library.advance(8)
    card = library.get_briefing()["weekly"]
    assert card["resume_url"] == "https://example.test/essay#Chinese%20Room"
    assert "private question" not in repr(card)
    a = Activity(library, dict(source, revision="2"))
    a.stop()
    with pytest.raises(ValueError, match="changed"):
        library.weekly_action(card["suggestion_id"], "continue")
    library.advance(8)
    assert library.get_briefing()["weekly"] is None


def test_relevant_link_resurface_snooze_drop_and_forget(library):
    old = library.capture_memory("Dormant interest", kind="resource")
    unrelated = library.capture_memory("Other", kind="project")
    library.advance(8)
    assert not library.get_briefing()["weekly"]
    project = library.capture_memory("Build a map", kind="project", links=[old["ref"]])
    assert not library.get_briefing(unrelated["ref"])["weekly"]
    library.record_feedback("", "pause")
    assert not library.get_briefing(project["ref"])["weekly"]
    library.record_feedback("", "resume")
    card = library.get_briefing(project["ref"])["weekly"]
    assert card["ref"] == old["ref"] and card["context_ref"] == project["ref"]
    assert "Build a map" in card["why"]
    library.advance(1)
    until = library.weekly_action(card["suggestion_id"], "later")["until"]
    assert datetime.fromisoformat(until) == weekly.now() + weekly.WEEK
    library.advance(6)
    assert not library.get_briefing()["weekly"]
    library.advance(1)
    with closing(MemoryService(library.root, library.db_path, {})) as other:
        other.reindex_memories()
        card = other.get_briefing()["weekly"]
        assert "later" in card["why"]
        other.weekly_action(card["suggestion_id"], "drop")
    assert library.read_memory(old["ref"])["revision"] == old["revision"]
    library.advance(8)
    library.capture_memory("New topic", kind="project", links=[old["ref"]])
    assert not library.get_briefing()["weekly"]
    library.revise_memory(old["ref"], "forget")
    assert old["ref"] not in library.controls.read_text()


def test_title_match_with_grounded_reason_uses_only_eligible_sources(library):
    old = library.capture_memory("Thermodynamics resource", kind="resource")
    library.advance(8)
    library.capture_memory("Thermodynamics", kind="project", origin="assistant")
    assert not library.get_briefing()["weekly"]
    new = library.capture_memory("Thermodynamics simulation", kind="project")
    card = library.get_briefing()["weekly"]
    assert card["context_ref"] == new["ref"] and card["ref"] == old["ref"]
    assert "thermodynamics" in card["why"]
    library.revise_memory(new["ref"], "forget")
    assert new["ref"] not in library.controls.read_text()
    with pytest.raises(ValueError):
        library.weekly_action(card["suggestion_id"], "continue")


def test_only_due_deferrals_and_no_archived_or_forgotten_notes(library):
    due = (weekly.now() + timedelta(days=2)).isoformat()
    for action in ("archive", "defer", "forget"):
        ref = library.capture_memory(action, kind="task")["ref"]
        library.revise_memory(ref, action)
    item = library.capture_memory("Try this next week", kind="idea")
    library.revise_memory(item["ref"], "defer", until=due)
    assert not library.get_briefing()["weekly"]
    library.advance(2)
    card = library.get_briefing()["weekly"]
    assert card["ref"] == item["ref"] and "deferral" in card["why"]
    library.revise_memory(item["ref"], "forget")
    with pytest.raises(ValueError):
        library.weekly_action(card["suggestion_id"], "later")
    library.advance(8)
    assert not library.get_briefing()["weekly"]


def test_context_correction_prevents_using_old_relevance(library):
    task = library.capture_memory("Something interesting", kind="task")
    library.advance(8)
    library.capture_memory("Prototype something interesting", kind="project")
    assert library.get_briefing()["weekly"] is None
    work = library.capture_memory(
        "Make a short film", kind="project", links=[task["ref"]]
    )
    card = library.get_briefing()["weekly"]
    assert card["context_ref"] == work["ref"]
    library.revise_memory(work["ref"], "correct", "New direction")
    assert card["suggestion_id"] not in library.controls.read_text()
    with pytest.raises(ValueError, match="no longer available"):
        library.weekly_action(card["suggestion_id"], "continue")


def test_new_relevance_overrides_stale_weekly_card(library):
    first = lesson(library)
    second = library.capture_memory("A future task", kind="task")["ref"]
    library.advance(8)
    old = library.get_briefing()["weekly"]
    assert old["ref"] == first
    library.capture_memory("New work", kind="project", links=[second])
    assert not library.get_briefing()["weekly"]
    library.advance(7)
    with pytest.raises(ValueError):
        library.weekly_action(old["suggestion_id"], "drop")
    library.capture_memory("New mention", kind="discussion", links=[second])
    new = library.get_briefing()["weekly"]
    assert new["ref"] == second
    library.record_feedback("", "pause")
    with pytest.raises(ValueError):
        library.weekly_action(new["suggestion_id"], "continue")
