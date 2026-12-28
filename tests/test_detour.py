"""Teacher detours use disposable vaults and simulated browser acknowledgements."""

import pytest

from brain import detour
from brain.activity import Activity
from brain.memory import MemoryService

VIDEO = {
    "kind": "video",
    "url": "https://www.youtube.com/watch?v=Example1234&t=250s",
    "title": "Calculus",
}
ARTICLE = {
    "kind": "article",
    "url": "https://study.invalid/wiki/Calculus",
    "title": "Reading",
    "revision": "edition-a",
}


@pytest.fixture
def library(tmp_path):
    service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    try:
        yield service
    finally:
        service.close()


def observe(a, t, *, seek=False, rate=1.5, **kwargs):
    a.observe(
        {
            "session": a.session,
            "seq": a.last_sequence + 1,
            "at": t,
            "rate": rate,
            "epoch": a.epoch + int(seek),
            **kwargs,
        }
    )


def test_two_rewinds_restart_and_return_with_original_speed(library):
    a = Activity(library, VIDEO)
    observe(a, 110, caption="Review the previous example.")
    observe(a, 114, caption="Now differentiate the outer term")
    observe(a, 119.5, caption="without forgetting the inner one.")
    pin = detour.begin(a, "Hang on. What is a derivative?", mode="study")
    assert a.mode == "teach"
    assert pin["replay_at"] == 114 and pin["at"] == 119.5
    assert pin["resume_url"].endswith("Example1234&t=114s")
    a.record_question(pin["question"], "The derivative describes local change.")
    assert detour.plan_return(a) == pin
    observe(a, 58, seek=True, rate=2)
    observe(a, 12, seek=True, rate=1)
    assert detour.begin(a, "What is a slope?") == pin
    a.stop()
    assert "Now differentiate" not in library.read_memory(a.ref)["body"]
    with pytest.raises(ValueError):
        detour.complete(a, pin["id"], at=114, rate=1.5)
    library.catalog.unlink()
    b = Activity(library, dict(VIDEO, url=VIDEO["url"].split("&")[0]))
    assert b.saved == 12 and detour.info(b) == pin
    prompt = detour.context(b)
    assert "What is a derivative?" in prompt and "worked example" in prompt
    assert "previous_assistant_explanation" in prompt and "local change" in prompt
    with pytest.raises(ValueError, match="no longer current"):
        detour.complete(b, pin["id"], at=114, rate=1.5)
    assert detour.plan_return(b) == pin
    assert detour.complete(b, pin["id"], at=114.4, rate=1.5) == "study"
    assert b.mode == "study" and b.position == 114.4
    assert b.state["speed"] == 1.5
    assert b.state["covered"] == []
    assert detour.context(b) == ""
    assert not library.get_briefing()["study"]
    b.stop()
    c = Activity(library, VIDEO)
    assert detour.info(c) is None and c.saved == 114.4
    assert len(library.recent_activities()) == 1


def test_failed_stale_or_duplicate_acks_do_not_clear_pin(library):
    a = Activity(library, VIDEO)
    observe(a, 21)
    pin = detour.begin(a, "Why?")
    assert pin["replay_at"] == 13
    detour.plan_return(a)
    for wrong in (
        {"at": 1, "rate": 1.5},
        {"at": 13, "rate": 1},
        {"at": float("nan"), "rate": 1.5},
        {"at": 13},
        {},
    ):
        with pytest.raises(ValueError):
            detour.complete(a, pin["id"], **wrong)
        assert detour.info(a) == pin
    assert detour.discard(a) == "follow" and a.position == 21
    second = detour.begin(a, "Try another example.")
    detour.plan_return(a)
    with pytest.raises(ValueError):
        detour.complete(a, pin["id"], at=13, rate=1.5)
    assert detour.info(a) == second
    detour.complete(a, second["id"], at=13, rate=1.5)
    with pytest.raises(ValueError):
        detour.complete(a, second["id"], at=13, rate=1.5)
    with pytest.raises(ValueError):
        detour.plan_return(a)


def test_source_guard_and_retry_after_failed_checkpoint(library, monkeypatch):
    a = Activity(library, VIDEO)
    observe(a, 98)
    pin = detour.begin(a, "Why?")
    detour.plan_return(a)
    with monkeypatch.context() as m:
        m.setattr(a, "url", "https://study.invalid/other-video")
        with pytest.raises(ValueError):
            detour.complete(a, pin["id"], at=90, rate=1.5)
        assert not detour.info(a)["available"] and not detour.context(a)

    def failed():
        raise OSError("Temporary disk failure")

    with monkeypatch.context() as m:
        m.setattr(a, "checkpoint", failed)
        with pytest.raises(OSError):
            detour.complete(a, pin["id"], at=90, rate=1.5)
        assert detour.info(a) == pin
    detour.complete(a, pin["id"], at=90, rate=1.5)
    assert detour.info(a) is None


@pytest.mark.parametrize("revision", ["edition-a", ""])
def test_detour_does_not_reuse_unverified_article_answer(library, revision):
    source = dict(ARTICLE, revision=revision)
    a = Activity(library, source)
    observe(a, 0, heading="Rule", anchor="rule")
    detour.begin(a, "Why?")
    a.record_question("Why?", "Earlier explanation")
    assert "Earlier explanation" in detour.context(a)
    a.stop()
    b = Activity(library, dict(source, revision="edition-b" if revision else ""))
    assert not detour.info(b)["available"]
    assert detour.context(b) == ""
    assert detour.info(b)["resume_url"] is None
    other = Activity(library, VIDEO)
    assert detour.other(other) is None
    other.stop()
    detour.discard(b)
    observe(b, 0, heading="Rule", anchor="rule")
    detour.begin(b, "Why?")
    assert "Earlier explanation" not in detour.context(b)


def test_article_anchor_and_revision_protection(library):
    a = Activity(library, ARTICLE)
    observe(a, 0, anchor="Rule 1", heading="Chain rule", text="Private paragraph")
    pin = detour.begin(a, "Why multiply?", mode="collaborate")
    assert pin["resume_url"].endswith("#Rule%201")
    observe(a, 0, anchor="Rule 2", heading="Product rule")
    detour.plan_return(a)
    with pytest.raises(ValueError, match="section"):
        detour.complete(a, pin["id"], anchor="Rule 2")
    assert detour.complete(a, pin["id"], anchor="Rule 1") == "collaborate"
    assert a.state["heading"] == "Chain rule"
    pin = detour.begin(a, "Why is the order important?")
    a.stop()
    assert "Private paragraph" not in str(library.read_memory(a.ref))
    b = Activity(library, dict(ARTICLE, revision="edition-b"))
    assert not detour.info(b)["available"]
    assert detour.context(b) == ""
    with pytest.raises(ValueError, match="revision"):
        detour.plan_return(b)
    with pytest.raises(ValueError):
        detour.begin(b, "Something different?")
    assert detour.info(b)["id"] == pin["id"]
    detour.discard(b)
    assert detour.info(b) is None
    missing = detour.begin(b, "No anchor yet?")
    assert not missing["available"]
    with pytest.raises(ValueError, match="anchor"):
        detour.plan_return(b)
    assert "No anchor yet?" in detour.context(b)


def test_source_change_offers_only_a_link_and_forgetting_removes_it(library):
    a = Activity(library, VIDEO)
    observe(a, 60)
    detour.begin(a, "Private discussion")
    a.stop()
    b = Activity(
        library, dict(VIDEO, url="https://www.youtube.com/watch?v=abcdefghijk")
    )
    assert detour.info(b) is None
    with pytest.raises(ValueError, match="no active"):
        detour.plan_return(b)
    assert detour.other(b) == {
        "title": "Calculus",
        "location": "0:01:00",
        "resume_url": "https://www.youtube.com/watch?v=Example1234&t=52s",
    }
    assert b.position == 0 and not b.state["questions"]
    library.revise_memory(a.ref, "forget")
    assert detour.other(b) is None


def test_paste_is_used_only_for_timing_and_queries_are_redacted(library):
    a = Activity(library, dict(VIDEO, url="https://study.invalid/watch?token=private"))
    observe(a, 60)
    pin = detour.begin(
        a,
        "Why?",
        passage="[45s] Intro.\n[52s] Begin.\n[56s] Private words\n[73s] Future.",
    )
    assert pin["replay_at"] == 56
    assert pin["resume_url"] is None
    assert "Private words" not in detour.context(a)
    a.stop()
    saved = str(library.read_memory(a.ref))
    assert "Private words" not in saved and "token=private" not in saved
    b = Activity(library, VIDEO)
    assert detour.other(b)["resume_url"] is None


def test_whisper_segment_ends_and_short_or_missing_context(library):
    a = Activity(library, VIDEO)
    observe(a, 3)
    assert detour.begin(a, "Why?")["replay_at"] == 0
    detour.discard(a)
    observe(a, 125, seek=True)
    a.cue(119, "Previous sentence.", "speech", a.epoch)
    a.cue(124, "Last sentence.", "speech", a.epoch)
    assert detour.begin(a, "Why?")["replay_at"] == 119
    detour.discard(a)
    observe(a, 450, seek=True)
    assert detour.begin(a, "Why?")["replay_at"] == 442
