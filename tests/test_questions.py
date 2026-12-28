"""Reproduce learner-controlled question resumption in disposable vaults."""

import pytest

from brain.activity import Activity
from brain.memory import MemoryService

VIDEO = {
    "kind": "video",
    "title": "Calculus",
    "url": "https://www.youtube.com/watch?v=Example1234",
    "at": 72.5,
}


@pytest.fixture
def library(tmp_path):
    service = MemoryService(tmp_path / "vault", tmp_path / "brain.db", {})
    yield service
    service.close()


def test_submission_survives_interruption_restart_and_reindex(library):
    a = Activity(library, VIDEO)
    assert a.return_point() is None
    qid = a.begin_question("Why multiply?")
    assert not a.state["questions"]
    assert "Possible next question" in library.read_memory(a.ref)["body"]
    a.observe({"session": a.session, "seq": 1, "epoch": 1, "at": 900})
    a.stop()
    library.reindex_memories()
    now = [0]
    b = Activity(library, dict(VIDEO, at=0), timer=lambda: now[0])
    assert b.saved == 900
    point = b.resume_info()["return_point"]
    assert point["id"] == qid and point["status"] == "candidate"
    assert point["at"] == 72.5 and point["assistant"] == ""
    assert point["resume_url"].endswith("&t=72s")
    now[0] = 23
    assert b.update_question(qid, "resume")["resume_seconds"] == 23
    b.update_question(qid, "resume")
    b.record_question("Try an example", "Try x=2", preserve_point=True)
    b.stop()
    recent = library.recent_activities()[0]
    assert recent["return_point"]["id"] == qid
    assert recent["position"] == 900
    assert recent["question_feedback"] == {"resumed": 1, "within_30s": 1}
    assert not library.get_briefing()["study"]


def test_explicit_open_survives_followups_and_resolves_without_grade(library):
    a = Activity(library, VIDEO)
    qid = a.begin_question("Why multiply?")
    a.update_question(qid, "open")
    a.record_question("Why multiply?", "Because of the chain rule", question_id=qid)
    a.record_question("What next?", "Evaluate it")
    assert a.return_point()["assistant"] == "Because of the chain rule"
    assert a.return_point()["id"] == qid
    assert "Open question" in library.read_memory(a.ref)["body"]
    assert a.update_question(qid, "resolve") is None
    assert a.update_question(qid, "resolve") is None
    a.stop()
    assert "Open question" not in library.read_memory(a.ref)["body"]
    assert library.recent_activities()[0]["return_point"] is None
    assert len(library.read_memory(a.ref)["activity"]["questions"]) == 2
    assert not library.get_briefing()["study"]


def test_ignore_dismiss_and_stale_events(library):
    a = Activity(library, VIDEO)
    first = a.begin_question("First")
    second = a.begin_question("Second")
    a.record_question("First", "late", question_id=first)
    assert not a.state["questions"]
    with pytest.raises(ValueError, match="changed"):
        a.update_question(first, "dismiss")
    for _ in range(2):
        assert a.update_question(second, "ignore")["id"] == second
    assert a.update_question(second, "dismiss") is None
    assert a.update_question(second, "dismiss") is None
    assert a.resume_info()["question_feedback"] == {"ignored": 1, "dismissed": 1}
    a.stop()


def test_mcp_feedback_while_active_preserves_progress_and_projects(library):
    a = Activity(library, VIDEO)
    qid = a.begin_question("Why multiply?")
    project = library.capture_memory("Prototype", kind="project")
    library.update_question(a.ref, qid, "open", project["ref"])
    a.record_question("Why multiply?", "Chain rule", question_id=qid)
    point = a.return_point()
    assert point["status"] == "open" and point["project_ref"] == project["ref"]
    assert point["assistant"] == "Chain rule"
    assert library.read_memory(a.ref)["body"].count("## Open question") == 1
    other = library.capture_memory("Replacement", kind="project")
    library.update_question(a.ref, qid, "open", other["ref"])
    assert [link["ref"] for link in library.read_memory(a.ref)["links"]] == [
        other["ref"]
    ]
    a.observe({"session": a.session, "seq": 1, "epoch": 1, "at": 800})
    library.update_question(a.ref, qid, "resolve")
    a.stop()
    assert library.recent_activities()[0]["position"] == 800
    assert library.recent_activities()[0]["return_point"] is None
    assert "Open question" not in library.read_memory(a.ref)["body"]
    b = Activity(library, VIDEO)
    b.begin_question("New question")
    assert b.return_point()["project_ref"] == other["ref"]
    b.stop()
    library.revise_memory(other["ref"], "forget")
    assert library.recent_activities()[0]["return_point"]["project_ref"] is None
    library.revise_memory(a.ref, "forget")
    assert not library.recent_activities()


def test_article_revision_disables_old_jump(library):
    article = {
        "kind": "article",
        "title": "Integral",
        "url": "https://study.invalid/wiki",
        "revision": "7",
    }
    a = Activity(library, article)
    a.observe(
        {
            "session": a.session,
            "seq": 1,
            "epoch": 0,
            "at": 0,
            "anchor": "A B",
            "heading": "Definitions",
        }
    )
    qid = a.begin_question("Which definition?")
    assert a.return_point()["resume_url"] == "https://study.invalid/wiki#A%20B"
    a.stop()
    b = Activity(library, dict(article, revision="8"))
    assert b.return_point()["revised"] and b.return_point()["resume_url"] is None
    with pytest.raises(ValueError, match="changed"):
        b.update_question(qid, "resume")
    assert b.update_question(qid, "resolve") is None
    b.stop()
