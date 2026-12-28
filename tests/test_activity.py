import json
from io import BytesIO
from queue import Queue
from unittest.mock import Mock, patch

import pytest

from brain import research
from brain.activity import Activity, source_key
from brain.course_host import Host, read_messages
from brain.memory import MemoryService

SOURCE = {
    "kind": "video",
    "title": "Test",
    "url": "https://www.youtube.com/watch?v=Example1234&t=10s",
    "at": 10,
}


@pytest.fixture
def service(tmp_path):
    return MemoryService(tmp_path / "vault", tmp_path / "test.db", {})


def sample(a, i, pos, epoch=0, **fields):
    return {
        "op": "sample",
        "seq": i,
        "at": pos,
        "session": a.session,
        "epoch": epoch,
        **fields,
    }


def test_player_chapter_must_contain_saved_moment_and_clears_on_seek(service):
    a = Activity(service, SOURCE)
    a.observe(sample(a, 1, 50, duration=100, chapter={"start": 10, "end": 75}))
    assert a.state["chapter"] == {"origin": "player", "start": 10, "end": 75}
    a.stop()
    b = Activity(service, SOURCE)
    b.observe(sample(b, 1, 10, duration=100, chapter={"start": 0, "end": 11}))
    assert b.state["chapter"]["end"] == 75
    b.observe(sample(b, 2, 79, epoch=1, duration=100))
    assert "chapter" not in b.state
    b.observe(sample(b, 3, 80, epoch=1, duration=100, chapter={"start": 0, "end": 120}))
    assert "chapter" not in b.state
    b.observe(sample(b, 4, 80, epoch=1, duration="nan"))
    assert "duration" not in b.state
    b.stop()


def test_watch_seek_sleep_and_resume(service):
    time = [0]
    a = Activity(service, SOURCE, timer=lambda: time[0])
    a.observe(sample(a, 1, 10, rate=1.5, playing=True, caption="partial derivatives"))
    time[0] = 4
    a.observe(sample(a, 2, 16, rate=1.5, playing=True))
    assert "partial derivatives" in a.prompt("What does that mean?")
    time[0] = 5
    a.observe(sample(a, 3, 2000, 1, rate=1.5, playing=True))
    a.cue(16, "late fragment", "speech", 0)
    assert not a.evidence()
    assert not a.observe(sample(a, 4, 0, 0))
    with pytest.raises(ValueError):
        a.prompt("what?")
    time[0] = 7
    a.observe(
        sample(a, 5, 2003, 1, rate=1.5, playing=False, caption="a computational graph")
    )
    time[0] = 105
    a.observe(sample(a, 6, 2003, 1, rate=1.5, playing=False))
    assert a.state["covered"] == [[10, 16], [2000, 2003]]
    assert a.position == 2003
    a.record_question("Why?", "To scale the value.")
    a.bookmark("return here")
    a.stop()
    assert not a.recent and not a.turns
    with pytest.raises(ValueError):
        a.observe(sample(a, 9, 3010, 1))
    service.catalog.unlink()
    new = Activity(service, dict(SOURCE, url=SOURCE["url"].split("&")[0]))
    assert new.saved == 2003 and new.session != a.session
    assert new.resume_info()["questions"][0]["question"] == "Why?"
    new.stop()
    (resumed,) = service.recent_activities()
    assert resumed["position"] == 2003
    assert resumed["resume_url"].endswith("Example1234&t=2003s")
    assert resumed["covered_seconds"] == 9
    assert not service.recall(kind="transcript")["results"]


def test_reading_revision_and_boundaries(service):
    source = {
        "kind": "article",
        "url": "https://study.invalid/wiki/Topic#first",
        "title": "Reading",
        "revision": "7",
    }
    a = Activity(service, source)
    a.observe(
        sample(a, 1, 0, heading="Section", anchor="anchor", text="Original sentence")
    )
    assert "Original sentence" in a.prompt("Please explain")
    a.stop()
    assert "Original sentence" not in service.read_memory(a.ref)["body"]
    a = Activity(service, dict(source, revision="8"))
    assert a.revised and not a.resume_info()["anchor"]
    assert a.context_text == ""
    assert source_key("https://study.invalid/a?private=123").find("private") == -1
    with pytest.raises(ValueError):
        source_key("file:///private.txt")


@pytest.mark.parametrize(
    "old,new", [("7", "8"), ("7", ""), ("", ""), ("", "7"), ("7", "7")]
)
def test_article_history_in_actual_prompt(service, old, new):
    source = {
        "kind": "article",
        "url": "https://study.invalid/wiki/Test",
        "title": "Test",
        "revision": old,
    }
    a = Activity(service, source)
    a.observe(
        sample(a, 1, 0, heading="Old heading", anchor="old", text="Transient text")
    )
    a.record_question("Old question", "Old explanation")
    a.state["questions"][-1]["second_opinion"] = {
        "answer": "Old opinion",
        "via": "T3",
        "source": "Old citation",
        "uncertainty": "unsure",
    }
    a.stop()
    b = Activity(service, dict(source, revision=new))
    same = bool(old and old == new)
    assert bool(b.resume_info()["questions"]) == same
    assert b.return_point()["revised"] == (not same)
    b.observe(sample(b, 1, 0, heading="Current", text="Current evidence"))
    prompt = b.prompt("Explain this")
    assert "Current evidence" in prompt and "Transient text" not in prompt
    for part in ("Old question", "Old explanation", "Old opinion", "Old citation"):
        assert (part in prompt) == same
    b.record_question("New question", "New explanation")
    assert "New explanation" in b.prompt("Why?")
    b.stop()
    body = service.read_memory(b.ref)["body"]
    assert "Old opinion" in body
    if not same:
        assert "Earlier article" in body
    service.revise_memory(b.ref, "forget")
    assert service.reindex_memories()["documents"] == 0


def test_legacy_article_turn_has_no_proven_revision(service):
    source = {
        "kind": "article",
        "url": "https://study.invalid/wiki/Test",
        "title": "Test",
        "revision": "7",
    }
    a = Activity(service, source)
    a.record_question("Why?", "Unverified answer")
    del a.state["questions"][-1]["revision"]
    a.stop()
    b = Activity(service, source)
    assert "Unverified answer" not in b.prompt("Explain", passage="New text")
    assert "Unverified answer" in service.read_memory(b.ref)["body"]


def test_rewind_reuses_only_earlier_speech_from_same_source(service):
    a = Activity(service, SOURCE)
    a.observe(sample(a, 1, 23, caption="use the chain rule"))
    a.observe(sample(a, 2, 34, caption="now simplify"))
    a.observe(sample(a, 3, 25, epoch=1))
    a.cue(24, "arrived after a seek", "speech", 0)
    evidence = a.evidence()
    assert "use the chain rule" in evidence
    assert "simplify" not in evidence and "arrived" not in evidence
    a.prompt("What is visible?", visual=True, frame_at=25)
    assert "frame at 0:00:25" in a.context_label
    a.observe(sample(a, 4, 420, epoch=2))
    assert not a.evidence()
    a.stop()


def test_archive_and_forget_while_in_progress(service):
    a = Activity(service, SOURCE, archive=True)
    a.observe(sample(a, 1, 12, caption="A uniquely identifiable sentence"))
    a.checkpoint()
    assert len(service.recall(kind="transcript")["results"]) == 1
    assert "uniquely identifiable sentence" not in service.read_memory(a.ref)["body"]
    a.observe(sample(a, 2, 900, epoch=1))
    with pytest.raises(ValueError, match="replay"):
        a.prompt("What is here?")
    a.observe(sample(a, 3, 13, epoch=2))
    assert "[archive] A uniquely identifiable sentence" in a.prompt("What is here?")
    assert "private pasted text" in a.prompt("Explain", passage="private pasted text")
    assert "private pasted text" not in service.read_memory(a.ref)["body"]
    service.revise_memory(a.ref, "forget")
    with pytest.raises(KeyError):
        a.stop()
    assert not a.active and not a.recent
    assert service.reindex_memories()["documents"] == 0
    assert not list((service.root / "memories").rglob("*.md"))


def test_concurrent_session_cannot_overwrite(service):
    a = Activity(service, SOURCE)
    b = Activity(service, SOURCE)
    with pytest.raises(ValueError, match="changed"):
        a.checkpoint()
    b.stop()


def test_detour_does_not_grade(service):
    events = []
    h = Host(service, events.append)
    h.dispatch({"op": "open", "source": SOURCE})
    a = h.activity
    h.dispatch(sample(a, 1, 50, caption="Chain rule"))
    h.dispatch({"op": "study", "topic": "Chain rule", "session": a.session})
    h.dispatch({"op": "study", "topic": "Chain rule", "session": a.session})
    assert len(service.read_memory(a.ref)["teaching"]) == 1
    assert service.get_briefing()["study"][0]["mastery"] == 0
    assert a.position == 50
    h.dispatch({"op": "stop", "session": a.session})


def test_stale_reply_and_cancellation(service):
    h = Host(service, lambda _: None)
    h.dispatch({"op": "open", "source": SOURCE})
    a = h.activity
    h.dispatch(sample(a, 1, 45, caption="Example"))
    h.dispatch({"op": "cancel", "session": a.session})
    h.dispatch({"op": "_answer", "text": "late answer", "turn": 0})
    assert not a.state["questions"]
    h.dispatch({"op": "forget", "session": a.session})
    assert not a.active and not service.recent_activities()


def test_choose_evidence_and_reject_empty_generation(service):
    events = []
    h = Host(service, events.append)
    h.dispatch({"op": "open", "source": SOURCE})
    a = h.activity
    h.dispatch(sample(a, 1, 25, caption="How to think clearly"))
    h.models = ["qwen3:8b", "qwen3-vl:2b"]
    event = {"op": "ask", "image": "YQ==", "epoch": 0, "session": a.session}
    with patch("brain.course_host.LocalChat") as chat:
        chat.return_value.stream.return_value = iter(())
        h.dispatch(dict(event, question="What was the speaker explaining?"))
        h.inference.join(timeout=3)
        chat.assert_called_with(
            "qwen3:8b", budget=h.budget, ensure_model=h.ensure_model
        )
        h.dispatch(h.queue.get(timeout=1))
        assert events[-1]["op"] == "error" and not a.state["questions"]
        chat.return_value.stream.return_value = iter(["A chart."])
        h.dispatch(dict(event, question="Explain the diagram"))
        h.inference.join(timeout=3)
        chat.assert_called_with(
            "qwen3-vl:2b", budget=h.budget, ensure_model=h.ensure_model
        )
        h.dispatch(h.queue.get(timeout=1))
        h.dispatch(h.queue.get(timeout=1))
        assert a.state["questions"][0]["assistant"] == "A chart."
    h.dispatch({"op": "stop", "session": a.session})


def test_study_local_text_vision_and_background_share_one_allowance(
    service, monkeypatch
):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "1")
    events = []
    host = Host(service, events.append)
    host.models = ["qwen3:8b", "qwen3-vl:2b"]
    host.dispatch({"op": "open", "source": SOURCE})
    a = host.activity
    host.dispatch(sample(a, 1, 25, caption="A red triangle."))
    conn = Mock()
    answer = BytesIO(b'{"message":{"content":"Red."},"done":true}\n')
    answer.status = 200
    conn.getresponse.return_value = answer

    def send(op, **fields):
        host.dispatch(dict(op=op, epoch=0, session=a.session, **fields))
        if op == "ask":
            host.inference.join(timeout=3)
            assert not host.inference.is_alive()
        while not host.queue.empty():
            host.dispatch(host.queue.get_nowait())

    with patch(
        "brain.live_session.LocalChat._checked_connection", return_value=(conn, False)
    ):
        send("ask", question="What colour is this?")
        assert events[-1]["text"] == "Red."
        send("ask", question="Explain the diagram", image="YQ==")
        assert events[-1]["op"] == "error" and "request limit" in events[-1]["text"]
        send("coordinate", action="think", query="Topic")
        if not host.coordinator.work.finished:
            host.dispatch(host.queue.get(timeout=3))
        assert "request limit" in host.coordinator.work.error
    assert (
        host.budget.requests
        == conn.request.call_count
        == len(a.state["questions"])
        == 1
    )
    assert host.budget.input_bytes == len(conn.request.call_args.args[2])
    assert host.budget.known_charge_cents == 0
    send("stop")


@pytest.mark.parametrize(
    ("limit", "excerpt", "lookups", "dispatches"),
    [
        ("1000", "Short.", 0, 0),
        ("2000", "🙂" * 1000, 1, 0),
        ("2000", "Short.", 1, 1),
    ],
)
def test_study_checks_research_envelopes_before_lookup_and_local_startup(
    service, monkeypatch, limit, excerpt, lookups, dispatches
):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "1")
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", limit)
    events = []
    host = Host(service, events.append)
    host.models = ["qwen3:8b"]
    host.dispatch({"op": "open", "source": SOURCE})
    session = host.activity.session
    response = BytesIO(b'{"message":{"content":"An answer."},"done":true}\n')
    response.status = 200
    conn = Mock()
    conn.getresponse.return_value = response
    try:
        with (
            patch.object(research, "available", return_value=True),
            patch.object(
                research, "collect", return_value=[research.Source("T", "url", excerpt)]
            ) as collect,
            patch.object(host, "ensure_runtime") as start,
            patch(
                "brain.live_session.LocalChat._checked_connection",
                return_value=(conn, False),
            ) as metadata,
        ):
            host.dispatch(
                {
                    "op": "coordinate",
                    "session": session,
                    "epoch": 0,
                    "action": "research",
                    "query": "Topic",
                }
            )
            host.dispatch(host.queue.get(timeout=3))
        assert collect.call_count == lookups
        assert start.call_count == metadata.call_count == dispatches
        assert conn.request.call_count == host.budget.requests == dispatches
        assert host.budget.remaining == 1 - dispatches
        assert events[-1]["done"] and events[-1]["success"] == bool(dispatches)
        if dispatches:
            assert excerpt in conn.request.call_args.args[2].decode()
        else:
            assert "context limit" in events[-1]["text"]
    finally:
        host.dispatch({"op": "stop", "session": session})


def test_activity_records_require_structured_capture(service):
    for kind in ("activity", "transcript"):
        with pytest.raises(ValueError, match="Study Along"):
            service.capture_memory("freeform", kind=kind)


def test_timeout_and_host_framing(service):
    h = Host(service, lambda _: None)
    h.dispatch({"op": "open", "source": SOURCE})
    h.activity.last_active -= 1000
    with patch("socket.create_connection", side_effect=AssertionError):
        h.run()
    assert not h.activity.active
    q = Queue()
    data = json.dumps({"op": "stop"}).encode()
    read_messages(BytesIO(len(data).to_bytes(4, "little") + data), q)
    assert q.get()["op"] == "stop"
    assert q.get()["op"] == "disconnect"


def test_audio_endpoints_and_sizes():
    from brain.course_audio import Transcriber

    pytest.importorskip("faster_whisper")
    import base64
    from types import SimpleNamespace

    audio = Transcriber()

    class Fake:
        def transcribe(self, samples, **kwargs):
            return [SimpleNamespace(end=2.0, text="spoken", no_speech_prob=0.1)], None

    audio.model = Fake()
    assert audio.decode(base64.b64encode(b"\0\1" * 64000), 20, 26) == [(23.0, "spoken")]
    assert not audio.decode(base64.b64encode(b"\0\0" * 64000), 20, 26)
    with pytest.raises(ValueError):
        audio.decode("", 20, 1)
