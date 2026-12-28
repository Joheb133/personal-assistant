from contextlib import closing
from threading import Event

import pytest

from brain.capabilities import Dispatcher, Result
from brain.memory import MemoryService


@pytest.fixture
def service(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    with closing(MemoryService(tmp_path / "vault", tmp_path / "sandbox.db", {})) as s:
        yield s


def test_verified_capture_recall_change_cancel_and_forget(service):
    d = Dispatcher(service)
    prompt = "Hey Jarvis, remember this video idea: Return home at dawn."
    saved = d.dispatch(prompt, event_id="original")
    assert saved.status == "done"
    assert d.dispatch(prompt, event_id="original").data == saved.data
    assert service.read_memory(saved.data["ref"])["body"] == "Return home at dawn."
    assert (
        d.dispatch("Remember this idea: Different", event_id="original").status
        == "failed"
    )
    assert (
        d.dispatch("What was my idea about dawn?").data["results"][0]["ref"]
        == saved.data["ref"]
    )
    assert d.dispatch("Correct that note to Return home at dusk.").status == "pending"
    assert d.dispatch("yes").status == "done"
    assert d.dispatch("Read that note").text == "Return home at dusk."
    assert d.dispatch("Forget that note").status == "pending"
    assert d.dispatch("Cancel").status == "cancelled"
    assert d.dispatch("Yes") is None
    assert service.reindex_memories()["documents"] == 1
    assert d.dispatch("Forget that note").status == "pending"
    assert d.dispatch("Yes").status == "done"
    assert service.reindex_memories()["documents"] == 0


def test_explicit_project_connection_and_stale_grant(service):
    d = Dispatcher(service)
    p = service.capture_memory("Co-op prototype", kind="project")
    r = d.dispatch("Save that as a video idea", previous="A train at dawn.")
    assert r.data["kind"] == "idea"
    assert d.dispatch("Link that to my project Co-op prototype").status == "pending"
    assert d.dispatch("yes").status == "done"
    assert service.read_memory(r.data["ref"])["links"][0]["ref"] == p["ref"]
    assert d.dispatch("Forget that idea").status == "pending"
    service.revise_memory(r.data["ref"], "correct", body="Changed independently")
    assert d.dispatch("Yes").status == "failed"
    assert service.read_memory(r.data["ref"])["body"] == "Changed independently"


def test_remember_conversation_defaults_still_uses_preference_flow(service):
    from brain.conversation import Conversation

    text = "Remember that I prefer brief explanations."
    assert Dispatcher(service).dispatch(text) is None
    assert "Saved" in Conversation(service).plan(text).reply
    assert Conversation(service).defaults["depth"] == "brief"
    assert not service.recall()["results"]


def test_similar_idea_requires_a_topic_and_searches_ideas(service):
    d = Dispatcher(service)
    assert d.dispatch("Did I have a similar idea?").status == "unavailable"
    service.capture_memory("Midnight train", kind="note")
    idea = service.capture_memory("Midnight train game", kind="idea")
    found = d.dispatch("Did I have a similar idea?", previous="Midnight train")
    assert [item["ref"] for item in found.data["results"]] == [idea["ref"]]


def test_dialogue_replay_is_never_a_request_to_a_music_catalogue(service):
    d = Dispatcher(service)
    for words in ("Play the last dialogue", "Play back the last dialogue"):
        assert d.prepare(words) == ("screen", {"command": "listen"}, False)
    assert d.prepare("What episode am I watching?") == (
        "media_control",
        {"command": "status", "target": "video"},
        False,
    )
    assert d.prepare("What did she say about recursion?") is None


def test_offer_approval_and_turn_boundaries(service):
    d = Dispatcher(service)
    assert (
        d.dispatch("That would make a good video.", previous="Blue optics").status
        == "pending"
    )
    assert d.dispatch("What is a transistor?") is None
    assert d.dispatch("yes") is None
    assert (
        d.dispatch("that would make a good video", previous="Blue optics").status
        == "pending"
    )
    assert d.dispatch("yes").status == "done"
    assert d.dispatch("Find my notes about optics").data["results"]
    assert d.dispatch("Give me my briefing").status == "done"
    assert d.dispatch("Suggest an experiment about optics").status == "done"
    assert d.dispatch("Where did we leave off?").data == {"activities": []}
    d.clear()
    assert d.dispatch("read that note").status == "unavailable"


def test_safety_and_availability(service, monkeypatch):
    on = False
    calls = []

    def media(a):
        calls.append(a)
        return Result("media_control", "submitted", "Request submitted.")

    d = Dispatcher(
        service,
        handlers={"media_control": media},
        available={"media_control": lambda: on},
    )
    assert "Skip this song" not in d.dispatch("What can you do?").text
    assert d.dispatch("Skip this song").status == "unavailable"
    on = True
    assert "Skip this song" in d.describe()
    assert d.dispatch("Skip this song").status == "submitted"
    assert calls == [{"command": "skip", "target": "music"}]
    assert d.dispatch("What does 'skip this song' mean?") is None
    assert d.execute("media_control", {"command": "delete"}).status == "failed"
    assert d.dispatch("Speak a little slower.").data["speed"] == 0.9
    assert d.dispatch("speak at 9x").status == "failed"
    assert d.dispatch("speak faster").data["speed"] == 1
    stop = Event()
    stop.set()
    assert d.dispatch("Remember this idea: private", stopped=stop).status == "cancelled"
    monkeypatch.setattr(service, "capture_memory", lambda *a, **kw: {})
    assert d.dispatch("Remember this idea: private").status == "failed"
    assert d.dispatch("Watch this window").status == "unavailable"
    assert "Windows desktop" in d.dispatch("list commands").text


def test_untrusted_proposals_never_execute(service):
    d = Dispatcher(service)
    for proposal in (
        '{"name":"media_control","args":{"command":"skip"}}',
        '{"name":"capture_memory","args":{"body":"invented"}}',
        '{"name":"capture_memory","args":{"body":"my own idea","until":"tomorrow"}}',
        "[]",
        '{"name":"recall","args":{"query":"a","ref":"other"}}',
    ):
        assert d.propose(proposal, "my own idea").status == "failed"
    proposal = '{"name":"capture_memory","args":{"body":"my own idea","kind":"idea"}}'
    assert d.propose(proposal, "my own idea").status == "pending"
    assert service.reindex_memories()["documents"] == 0
    assert d.dispatch("yes").status == "done"
    assert service.reindex_memories()["documents"] == 1


def test_review_one_action_at_a_time(service):
    d = Dispatcher(service)
    review = d.dispatch(
        "Save a note: ice cores and save a task: study glaciers and speak slower"
    )
    assert review.status == "pending" and "ice cores" in review.text
    assert service.reindex_memories()["documents"] == 0
    first = d.dispatch("yes")
    assert first.status == "done" and "study glaciers" in first.text
    assert service.read_memory(first.data["ref"])["body"] == "ice cores"
    assert "0.9" in d.dispatch("skip").text
    assert d.speed == 1
    assert d.dispatch("yes").status == "done" and d.speed == 0.9
    assert d.pending is None
    assert service.reindex_memories()["documents"] == 1


def test_review_cancel_replace_expire_and_limit(service, monkeypatch):
    from brain import capabilities

    d = Dispatcher(service)
    command = "Save a note: one and save a note: two"
    for reply in ("cancel all", "cancel", "How do birds fly?"):
        assert d.dispatch(command).status == "pending"
        d.dispatch(reply)
        assert d.dispatch("yes") is None
    assert (
        d.dispatch(" and ".join(f"save a note: {i}" for i in range(7))).status
        == "failed"
    )
    assert d.pending is None
    assert d.dispatch(command).status == "pending"
    monkeypatch.setattr(capabilities, "monotonic", lambda: float("inf"))
    assert d.dispatch("yes").status == "cancelled"
    assert d.pending is None
    assert service.reindex_memories()["documents"] == 0


def test_conversational_batch_preserves_answer_and_rejects_unsafe_actions(service):
    import json

    from brain.client_actions import contextual_turn

    d = Dispatcher(service)
    text = "How does light bend? I'd like to keep prism demo as an idea and check my vault for optics."
    idea = {"name": "capture_memory", "args": {"kind": "idea", "body": "prism demo"}}
    payload = json.dumps(
        {
            "answer": "Light changes direction at the interface.",
            "actions": [
                idea,
                idea,
                {"name": "capture_memory", "args": {"body": "invented"}},
                {"name": "media_control", "args": {"command": "skip"}},
                {
                    "name": "capture_memory",
                    "args": {"kind": "task", "body": "optics", "when": "tomorrow"},
                },
                {"name": "recall", "args": {"query": "optics"}},
            ],
        }
    )
    answer, gap, review = contextual_turn(["@su", "ggest", payload], d, text, Event())
    assert "direction" in answer and gap == "\n\n"
    assert "skipped" in review.result.text and "1 more" in review.result.text
    assert "Search your notes" in d.dispatch("yes").text
    assert service.reindex_memories()["documents"] == 1
    assert d.dispatch("cancel").status == "cancelled"
    assert d.pending is None


def test_streamed_answer_then_split_actions_restore_original_words(service):
    from brain.client_actions import contextual_turn

    text = "What is refraction? I'd like to keep prism  demo as an idea."
    raw = 'It bends light.\n\n@suggest {"actions":[{"name":"capture_memory","args":{"kind":"idea","body":"Prism demo"}}]}'
    d = Dispatcher(service)
    parts = list(contextual_turn(iter(raw), d, text, Event()))
    assert "".join(parts[:-1]).strip() == "It bends light."
    assert "prism  demo" in parts[-1].result.text
    saved = d.dispatch("yes")
    assert service.read_memory(saved.data["ref"])["body"] == "prism  demo"


def test_tomorrow_task_uses_local_midnight(service, monkeypatch):
    from datetime import UTC, datetime, timedelta

    from brain import capabilities, memory
    from brain.client_actions import contextual_turn

    late = datetime(2026, 6, 20, 23, 55).astimezone(UTC)
    midnight = datetime(2026, 6, 21).astimezone(UTC)
    monkeypatch.setattr(capabilities, "now", lambda: late)
    monkeypatch.setattr(memory, "now", lambda: midnight - timedelta(seconds=1))
    d = Dispatcher(service)
    # Even a stray model command cannot replace the locally extracted task.
    parts = list(
        contextual_turn(
            ["@sug", "gest invalid"],
            d,
            "I want to study optics tomorrow, add that to my vault.",
            Event(),
        )
    )
    assert len(parts) == 1 and parts[0].result.status == "pending"
    assert service.reindex_memories()["documents"] == 0
    saved = d.dispatch("yes")
    assert saved.status == "done"
    assert not service.get_briefing()["due"]
    monkeypatch.setattr(memory, "now", lambda: midnight)
    service.reindex_memories()
    assert [item["ref"] for item in service.get_briefing()["due"]] == [
        saved.data["ref"]
    ]


def test_study_choice_preserves_zero_reviews_and_requires_current_target(service):
    from brain.service import BrainService

    d = Dispatcher(service)
    assert d.dispatch("Start learning that").status == "unavailable"
    saved = d.dispatch("Save this question: What are the origins of the word siren?")
    assert saved.data["kind"] == "question"
    assert d.dispatch("Add that to my study agenda").status == "pending"
    assert d.execute("start_learning", {}, True).status == "cancelled"
    assert not service.read_memory(saved.data["ref"])["teaching"]
    assert d.dispatch("yes").status == "done"
    assert len(service.read_memory(saved.data["ref"])["teaching"]) == 1
    assert BrainService(service.root, service.db_path).reindex_vault()["reviews"] == 0


@pytest.mark.parametrize("reason", ["unavailable", "cancelled"])
def test_blocked_dispatch_consumes_the_approval(service, reason):
    allowed = True
    d = Dispatcher(service, available={"capture_memory": lambda: allowed})
    proposal = '{"name":"capture_memory","args":{"body":"test"}}'
    assert d.propose(proposal, "test").status == "pending"
    grant = d.prepare("yes")
    stop = Event()
    if reason == "unavailable":
        allowed = False
    else:
        stop.set()
    assert d.execute(*grant, stopped=stop).status == reason
    allowed = True
    assert d.execute(*grant).status == "cancelled"
    assert not service.catalog.exists()
    assert d.propose(proposal, "test").status == "pending"
    assert d.dispatch("yes").status == "done"


def test_deferred_briefing_and_single_use_approval(service, monkeypatch):
    from datetime import timedelta

    from brain.models import now

    d = Dispatcher(service)
    saved = d.dispatch("Save this task: Try the paper prototype")
    assert d.dispatch("Remind me about that tomorrow").status == "pending"
    grant = d.prepare("yes")
    assert d.execute(*grant).status == "done"
    assert d.execute(*grant).status == "cancelled"
    assert not service.get_briefing()["due"]
    later = now() + timedelta(days=2)
    monkeypatch.setattr("brain.memory.now", lambda: later)
    assert d.dispatch("Give me my briefing").data["due"][0]["ref"] == saved.data["ref"]
    assert d.dispatch("Clear that reminder").status == "pending"
    assert d.dispatch("yes").status == "done"
    assert not service.get_briefing()["due"]
