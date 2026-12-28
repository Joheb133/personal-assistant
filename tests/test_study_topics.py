"""Deterministic playback, disposable Markdown and the real idle queue."""

import json
from unittest.mock import patch

import pytest

from brain import detour, study_topics, worker
from brain.activity import Activity
from brain.course_host import Host
from brain.memory import MemoryService

VIDEO = {
    "kind": "video",
    "title": "Synthetic motion",
    "url": "https://study.invalid/physics",
    "at": 10,
}
ARTICLE = {
    "kind": "article",
    "title": "Reading",
    "url": "https://study.invalid/article",
    "revision": "v1",
}
OLD = "Speed is 99 metres per second."
NEW = "Correction: speed is 6 metres per second."
FUTURE = "Later calculus uses futuremarker."
QUESTION = "Why are we dividing by seconds?"


@pytest.fixture
def lib(tmp_path):
    service = MemoryService(tmp_path / "vault", tmp_path / "brain.db", {})
    yield service
    service.close()


class Trace:
    def __init__(self, lib, *, archive=False, source=VIDEO):
        self.t = 0
        self.a = Activity(lib, source, timer=lambda: self.t, archive=archive)

    def send(self, at, caption="", *, seek=False, playing=True, elapsed=2, **fields):
        self.t += elapsed
        a = self.a
        assert a.observe(
            {
                "session": a.session,
                "seq": a.last_sequence + 1,
                "epoch": a.epoch + int(seek),
                "at": at,
                "playing": playing,
                "caption": caption,
                **fields,
            }
        )


def data(prompt):
    return json.loads(prompt.split("\nUser question: ")[0].split("\n")[-1])


def test_legacy_questions_require_a_verifiable_position():
    past = {"location": "0:00:10", "question": "Earlier question"}
    future = {"location": "0:00:12", "question": "Later question"}
    state = {"type": "video", "questions": ["unlocated", past, future]}
    assert study_topics.recent_questions(state, 11) == [past]
    del state["type"]
    assert not study_topics.recent_questions(state, 11)


def test_reopen_and_ask_from_an_empty_thread_after_rebuild(lib):
    trace = Trace(lib)
    a = trace.a
    trace.send(10, OLD)
    trace.send(12, NEW)
    trace.send(14, playing=False)
    a.record_question(QUESTION, "My earlier interpretation")
    a.update_question(a.return_point()["id"], "open")
    # Keep an explicit unresolved question even outside the last two turns.
    for i in range(3):
        a.record_question("Follow-up " + str(i), "Another interpretation")
    a.stop()
    assert "99 metres" not in study_topics.block(a.state)
    assert not lib.recall(kind="transcript")["results"]
    assert NEW not in lib.read_memory(a.ref)["body"]
    lib.catalog.unlink()
    lib.reindex_memories()
    (activity,) = lib.recent_activities()
    assert activity["source"] == VIDEO["url"]
    assert activity["topics"][0]["through"] == 12
    assert "6 metres" in activity["topics"][0]["summary"]
    messages = []
    h = Host(lib, messages.append)
    h.dispatch({"op": "open", "source": dict(VIDEO, at=14)})
    b = h.activity
    assert messages[-1]["topics"] == activity["topics"]
    assert not b.turns and messages[-1]["return_point"]["question"] == QUESTION
    with patch.object(h, "generate") as generate:
        h.dispatch(
            {
                "op": "ask",
                "session": b.session,
                "epoch": 0,
                "question": "How did we work out the speed?",
            }
        )
    prompt = generate.call_args.args[0]
    assert generate.call_args.args[3] == ()
    assert "99 metres" not in prompt and "6 metres" in prompt
    assert "local topic summary" in b.context_label
    record = data(prompt)
    assert record["unresolved_learner_question"]["question"] == QUESTION
    assert record["previous_questions"][-1]["assistant"] == "Another interpretation"
    assert record["current_evidence"] == ""
    (topic,) = record["local_topic_summaries"]
    assert topic["speaker"] == "course captions" and topic["at"] == 10
    assert "interpretation" not in topic["summary"]
    assert not b.turn_excerpt
    b.stop()


def test_rewind_inside_a_topic_filters_later_questions_and_cues(lib):
    trace = Trace(lib)
    a = trace.a
    trace.send(10, "Mass is measured in kilograms.")
    trace.send(12, "Acceleration depends on force.")
    trace.send(14, FUTURE)
    a.record_question("Future question?", "Later interpretation")
    a.state["questions"][-1]["second_opinion"] = {
        "answer": "Later opinion",
        "via": "T3",
        "source": "Future citation",
        "uncertainty": "low",
    }
    trace.send(11, seek=True, playing=False)
    assert not a.turns
    a.cue(10, "stale worker", "speech", 0)
    prompt = a.prompt("What is mass?")
    assert "kilograms" in prompt
    for wrong in (
        "futuremarker",
        "Acceleration",
        "Future question",
        "Later interpretation",
        "Later opinion",
        "Future citation",
        "stale worker",
    ):
        assert wrong not in prompt
    detour.begin(a, "Explain mass")
    assert "futuremarker" not in detour.context(a)
    a.stop()
    b = Activity(lib, dict(VIDEO, at=11))
    for checkpoint in (b.resume_info(), lib.recent_activities()[0]):
        assert "futuremarker" not in str(checkpoint["topics"])
        assert not checkpoint["questions"]
        assert not checkpoint["return_point"]["assistant"]
        assert checkpoint["return_point"]["at"] == 14  # Replay is still available.
    assert "futuremarker" not in b.prompt("Mass?")
    b.stop()


def test_skip_without_playback_cannot_supply_a_topic_or_an_answer(lib):
    trace = Trace(lib)
    trace.send(10, "Gravity pulls objects downward.")
    trace.send(12, "Weight depends on local gravity.")
    trace.send(57, "Skipped spectrometer", seek=True)
    trace.send(200, "Current topic is refraction.", seek=True)
    trace.send(202, playing=False)
    a = trace.a
    assert a.state["covered"] == [[10, 12], [200, 202]]
    assert "spectrometer" not in str(a.state)
    assert "gravity" not in str(a.topics("gravity"))
    trace.send(55, seek=True, playing=False)
    assert not a.topics()
    with pytest.raises(ValueError, match="replay"):
        a.prompt("What does that mean?")
    a.stop()


@pytest.mark.parametrize("archive", [True, False])
def test_archive_is_separate_and_reuse_requires_opt_in(lib, archive):
    trace = Trace(lib, archive=archive)
    trace.send(10, "Objects accelerate. A private sentence omitted from the summary.")
    trace.send(12, playing=False)
    trace.a.prompt("Explain", passage="Transient pasted passage")
    trace.a.stop()
    assert bool(lib.recall(kind="transcript")["results"]) == archive
    note = lib.read_memory(trace.a.ref)
    assert "private sentence" not in str(note) and "Transient pasted" not in str(note)
    b = Activity(lib, dict(VIDEO, at=12), archive=False)
    assert "private sentence" not in b.prompt("What do we know?")
    b.stop()
    c = Activity(lib, dict(VIDEO, at=12), archive=True)
    assert ("private sentence" in c.prompt("What is said?")) == archive
    c.stop()


@pytest.mark.parametrize("revision", ["v1", "v2", ""])
def test_article_context_is_section_and_revision_bound(lib, revision):
    trace = Trace(lib, source=ARTICLE)
    trace.send(0, heading="Earlier", anchor="e", text="Waves carry energy.")
    trace.send(
        0, heading="Later", anchor="l", text="Light is electromagnetic radiation."
    )
    trace.send(
        0,
        heading="Later",
        anchor="l",
        text="Transient selected private text",
        selected=True,
    )
    trace.a.stop()
    assert "Transient selected" not in str(lib.read_memory(trace.a.ref))
    b = Trace(lib, source=dict(ARTICLE, revision=revision))
    assert ("electromagnetic" in str(b.a.resume_info()["topics"])) == (revision == "v1")
    b.send(0, heading="Earlier", anchor="e", text="")
    if revision == "v1":
        prompt = b.a.prompt("What was happening?")
        assert "Waves" in prompt and "electromagnetic" not in prompt
    else:
        assert not b.a.topics()
        with pytest.raises(ValueError):
            b.a.prompt("Earlier?")
    b.a.stop()


def test_group_boundaries_and_retention_are_bounded(lib):
    trace = Trace(lib)
    chapter = {"start": 0, "end": 12}
    trace.send(10, "Wavelength is measured in metres.", duration=50, chapter=chapter)
    trace.send(
        12,
        "Wavelength is inversely related to frequency.",
        duration=50,
        chapter={"start": 12, "end": 50},
    )
    trace.a.cue(11, "Radio signals carry information.", "speech", 0)
    assert len(trace.a.state["topics"]) == 3
    assert trace.a.topics(at=11)[0]["speaker"] == "course audio (transcribed)"
    for i in range(1, study_topics.MAX_TOPICS + 12):
        at = 100 * i
        trace.send(at, f"Topic {i} on reflection.", seek=True)
        trace.send(at + 1, "A different example.")
    a = trace.a
    assert len(a.state["topics"]) == study_topics.MAX_TOPICS
    assert all(len(t["marks"]) <= study_topics.MAX_MARKS for t in a.state["topics"])
    assert len(a.topics("reflection")) <= study_topics.MAX_SUMMARIES
    a.stop()


def completed(lib, archive=False):
    """Two related fragments in a continuous interval, from different sessions."""
    first = Trace(lib, archive=archive)
    first.send(10, "Force depends on mass.")
    first.send(12, "Force is measured in newtons.")
    first.a.stop()
    second = Trace(lib, archive=archive)
    second.send(12, "Force acts on the cart.")
    second.send(14, "Force causes acceleration.")
    second.a.stop()
    assert len(second.a.state["topics"]) == 2
    return second.a


def run(lib):
    return worker.run_one(lib, lib.db_path, idle_seconds=0)


def test_idle_consolidation_retry_preemption_and_rebuild(lib, monkeypatch):
    a = completed(lib)
    db = lib.db_path
    last_visit = lib.read_memory(a.ref)["updated"]
    monkeypatch.setenv("AI_TEACHER_OUTLINES_ONLY", "1")
    with patch.object(
        study_topics, "consolidate", side_effect=OSError("private failure")
    ):
        assert run(lib) == "queued"
    assert "private" not in str(worker.control(db))
    with patch.object(worker.time, "time", return_value=worker.time.time() + 10):
        with patch.object(worker, "available", side_effect=[True, True, True, False]):
            assert run(lib) == "queued"
        assert worker.control(db)["recent"][0]["attempts"] == 1
        assert lib.read_memory(a.ref)["revision"] == a.revision
        with patch.object(
            worker, "generate", side_effect=AssertionError("unexpected inference")
        ):
            assert run(lib) == "done"
            assert run(lib) == "waiting"
    lib.reindex_memories()
    note = lib.read_memory(a.ref)
    assert note["updated"] == last_visit
    assert len(note["activity"]["topics"]) == 1
    assert "acceleration" in note["body"]
    assert "acceleration" not in str(worker.control(db)).lower()
    assert not lib.recall(kind="suggestion")["results"]


@pytest.mark.parametrize("archive", [True, False])
def test_forget_during_consolidation_removes_every_private_derivative(lib, archive):
    a = completed(lib, archive)
    original = study_topics.consolidate

    def forget(state, check):
        result = original(state, check)
        lib.revise_memory(a.ref, "forget")
        return result

    with patch.object(study_topics, "consolidate", forget):
        assert run(lib) == "lost"
    assert not worker.control(lib.db_path)["recent"]
    assert run(lib) == "waiting"
    assert lib.reindex_memories()["documents"] == 0
    assert not lib.recall("acceleration")["results"]
    assert not list((lib.root / "memories").rglob("*.md"))


def test_foreground_reopen_wins_over_a_worker_already_running(lib):
    a = completed(lib)
    assert worker.control(lib.db_path)["counts"] == {"queued": 1}
    original = study_topics.consolidate
    live = []

    def resume(state, check):
        result = original(state, check)
        b = Trace(lib, source=dict(VIDEO, at=14))
        live.append(b)
        assert "acceleration" in b.a.prompt("How does force help?")
        b.send(14, "Momentum depends on velocity.")
        b.send(16, playing=False)
        b.a.checkpoint()
        return result

    with patch.object(study_topics, "consolidate", resume):
        assert run(lib) == "stale"
    assert "Momentum" in lib.read_memory(a.ref)["body"]
    live[0].a.stop()
    assert run(lib) == "done"
    assert "Momentum" in lib.read_memory(a.ref)["body"]


def test_silent_follow_is_local_even_with_a_plan_and_a_configured_worker(
    lib, monkeypatch
):
    from unittest.mock import Mock

    from brain.provider_budget import ProviderBudget

    chat = Mock(
        model="plan", quick=None, budget=ProviderBudget(plan=True, max_requests=0)
    )
    monkeypatch.setenv("AI_TEACHER_LOCAL_MODEL", "unused")
    sent = []
    h = Host(lib, sent.append, cloud=chat)
    h.dispatch({"op": "open", "planAware": True, "source": VIDEO})
    a = h.activity
    t = 0
    a.timer = lambda: t

    def send(op, **data):
        h.dispatch(dict(data, op=op, session=a.session))

    for seq in range(8):
        t += 1
        send(
            "sample",
            seq=seq,
            epoch=0,
            at=10 + seq,
            playing=True,
            caption=f"Rainfall is {seq} mm.",
        )
    send("recap")
    assert any(msg["op"] == "topics" for msg in sent)
    send("sample", seq=8, epoch=1, at=2)
    assert sent[-1] == {"op": "topics", "topics": [], "epoch": 1}
    send("stop")
    with patch.object(
        worker, "generate", side_effect=AssertionError("unexpected worker inference")
    ):
        assert run(lib) == "done"
    assert not chat.method_calls and not h.budget.requests
    assert not lib.recent_activities()[0]["topics"]


@pytest.mark.parametrize("revision", ["new", ""])
def test_old_video_revision_or_legacy_hints_are_never_current(lib, revision):
    trace = Trace(lib, archive=True, source=dict(VIDEO, revision="old"))
    trace.send(10, "The original is confidential.")
    trace.send(12, playing=False)
    trace.a.record_question("Old question", "Old answer")
    trace.a.state["outline"] = {"0:00:00": ["legacyhint"]}
    trace.a.stop()
    b = Activity(lib, dict(VIDEO, revision=revision, at=12), archive=True)
    assert not b.topics() and not b.state["covered"]
    assert not b.resume_info()["questions"] and b.return_point()["revised"]
    with pytest.raises(ValueError):
        b.prompt("Here?")
    prompt = b.prompt("Here?", passage="New content")
    assert not any(w in prompt for w in ["Old answer", "legacyhint", "confidential"])
    b.stop()


def test_relevant_topic_at_open_question_is_separate_from_current_topic(lib):
    trace = Trace(lib)
    a = trace.a
    trace.send(10, "The original rate is 6 kilometres per hour.")
    trace.send(12, "The rate uses distance and time.")
    a.update_question(a.begin_question(QUESTION), "open")
    for at in range(14, 48, 2):
        trace.send(at, f"Annual interest rate is {at} percent.")
    a.stop()
    assert run(lib) == "done"
    b = Activity(lib, dict(VIDEO, at=46))
    record = data(b.prompt("Continue."))
    point = record["unresolved_learner_question"]
    assert point["question"] == QUESTION
    assert "distance" in point["topic_when_asked"]["summary"]
    assert "interest" not in str(point)
    assert "interest" in record["local_topic_summaries"][0]["summary"]
    b.stop()
