"""Concurrent turns without real credentials, voice devices or network calls."""

import json
from queue import Queue
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock

import pytest

from brain import research
from brain.conversation import Conversation
from brain.coordinator import Coordinator, Result, command
from brain.course_host import Host
from brain.memory import MemoryService
from brain.plan_auth import PlanError
from brain.plan_chat import PlanChat
from brain.provider_budget import BudgetError, ProviderBudget


class ControlledChat:
    """Hold only primary generation so order of completion is deterministic."""

    cloud = True
    model = "main"
    quick = "fast"

    def __init__(self):
        self.open = Event()
        self.release = Event()
        self.stopped = None
        self.calls = []
        self.fast = Mock(cloud=False, model="fast")
        self.fast.stream.return_value = ["A short answer."]

    def for_turn(self, query, *, side=False):
        return self.fast if side else self

    def overview(self):
        return self.fast

    def stream(self, question, history, image, stopped, *, plan):
        self.calls.append((question, history, image, plan))
        self.stopped = stopped
        yield "First. "
        self.open.set()
        assert self.release.wait(5)
        yield "Second."


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        (
            "While you're thinking about that, what does attention mean?",
            ("side", "what does attention mean?"),
        ),
        (
            "Actually, while you’re working on that, define a key.",
            ("side", "define a key."),
        ),
        (
            "Jarvis, quick question. Who was Searle?",
            ("side", "quick question. Who was Searle?"),
        ),
        ("Hold on.", ("hold", "")),
        ("Hey Athena, hold on.", ("hold", "")),
        ("Go on!", ("continue", "")),
        ("Please think about the cache in the background.", ("think", "the cache")),
        ("Research backpropagation in the background.", ("review", "backpropagation")),
        ("Look up neural networks on Wikipedia", ("review", "neural networks")),
        ("Brief and detail, explain inference", ("pair", "explain inference")),
        ("I'm reading a book about research in the background", None),
        ("Go on a trip", None),
        ("Hang on, explain that again.", None),
    ],
)
def test_command(phrase, expected):
    assert command(phrase, discussing=True) == expected


def test_paired_model_answers_are_independent():
    chat = ControlledChat()
    results = Queue()
    coord = Coordinator(results.put)
    conv = Conversation()
    job = coord.begin(
        "pair",
        "How do batteries work?",
        conv,
        None,
        pair_model=chat,
        context="PRIVATE",
        history=({"role": "user", "content": "SECRET"},),
    )
    try:
        assert chat.open.wait(2)
        aside = results.get(timeout=2)
        assert not job.finished and coord.accept(aside) and coord.side.finished
        assert not coord.accept(aside)
        assert coord.side.answer == "A short answer."
        assert coord.interpret("Go deeper.", Mock(), True) == ("read_work", "")
        assert chat.calls[0][:3] == ("How do batteries work?", (), None)
        assert chat.fast.stream.call_args.args[:3] == (
            "How do batteries work?",
            (),
            None,
        )
        assert not chat.stopped.is_set()
        assert "working" in coord.status()
        with pytest.raises(ValueError, match="running"):
            coord.begin("think", "another question", conv, lambda: chat)
        coord.start_turn()  # A new question can replace the overview but not the invited task.
        chat.release.set()
        assert coord.accept(results.get(timeout=2))
        assert coord.read_work() == "First. Second."
        speaker = Mock()
        speaker.playback_context.return_value = ""
        assert "First." in coord.context(speaker)
        coord.cancel_work()
        assert not coord.context(speaker)
    finally:
        chat.release.set()


def test_research_scope_sources_and_late_result(monkeypatch):
    chat = ControlledChat()
    chat.release.set()
    results = Queue()
    coord = Coordinator(results.put)
    source = research.Source(
        "Test", "https://en.wikipedia.org/?curid=12", "Untrusted introduction."
    )
    monkeypatch.setattr(research, "available", lambda: True)
    collect = Mock(return_value=[source])
    monkeypatch.setattr(research, "collect", collect)
    job = coord.begin(
        "research",
        "Public topic",
        Conversation(),
        lambda: chat,
        history=({"role": "user", "content": "SECRET"},),
        context="PRIVATE",
    )
    assert coord.accept(results.get(timeout=2))
    collect.assert_called_once_with("Public topic", job.stop)
    question, history, image, plan = chat.calls[0]
    assert not history and image is None
    assert "PRIVATE" not in question and "Untrusted introduction." in question
    assert plan.quiet and source.url in job.display()
    assert coord.recent == coord.presented == ""
    coord.clear()
    assert job.stop.is_set()
    assert not coord.accept(Result(job, "stale"))
    assert coord.work is None


def test_cancel_research_during_fetch_never_starts_model(monkeypatch):
    started, ended = Event(), Event()

    def blocked(query, stop):
        started.set()
        stop.wait(3)
        ended.set()
        return [research.Source("Test", "url", "Untrusted")]

    monkeypatch.setattr(research, "available", lambda: True)
    monkeypatch.setattr(research, "collect", blocked)
    provider, deliver = Mock(), Mock()
    coord = Coordinator(deliver)
    coord.begin("research", "topic", Conversation(), provider)
    assert started.wait(2)
    coord.cancel_work()
    assert ended.wait(2)
    provider.assert_not_called()
    deliver.assert_not_called()


def test_no_side_effects_and_no_stale_side_replies():
    results = Queue()
    coord = Coordinator(results.put)
    conv = Conversation(
        pending="Original question", goal="My goal", session={"questions": False}
    )
    chat = ControlledChat()
    coord.begin(
        "side", "Who was John Searle?", conv, lambda: chat, context="playback state"
    )
    late = results.get(timeout=2)
    assert chat.fast.stream.call_args.kwargs["plan"].quiet
    assert "playback state" in chat.fast.stream.call_args.args[0]
    assert conv.pending == "Original question" and conv.goal == "My goal"
    coord.begin("side", "Can you hear me?", conv, None)
    assert coord.side.answer == "Yes, I'm here."
    assert not coord.accept(late)
    assert not coord.recent
    with pytest.raises(ValueError, match="second model"):
        coord.begin("pair", "topic", conv, None)


def test_ready_detail_never_speaks_over_the_overview_or_revives_cancelled_work():
    chat = ControlledChat()
    chat.release.set()
    results = Queue()
    coord = Coordinator(results.put)
    coord.begin("pair", "What are caches?", Conversation(), None, pair_model=chat)
    first, second = results.get(timeout=2), results.get(timeout=2)
    detail, overview = (first, second) if first.job.kind == "think" else (second, first)
    assert coord.accept(detail)
    assert not coord.presented and not coord.side.finished
    coord.cancel_work()
    assert not coord.accept(overview)
    assert coord.side is None and coord.work is None


def test_paired_cloud_requests_are_distinct_and_failure_is_isolated(monkeypatch):
    bodies = {}
    chat = PlanChat(Mock(), "account", "primary", quick="fast")

    async def events(self, token, wire, before_send):
        await before_send(None)
        bodies[self.model] = json.loads(wire)
        if self.model == "primary":
            raise PlanError("Private provider diagnostic")
        yield "A concise explanation."

    monkeypatch.setattr(PlanChat, "events", events)
    results = Queue()
    coord = Coordinator(results.put)
    coord.begin("pair", "What is caching?", Conversation(), None, pair_model=chat)
    for _ in range(2):
        assert coord.accept(results.get(timeout=3))
    assert chat.store.token.call_count == 2
    assert set(bodies) == {"primary", "fast"}
    assert all(not b["store"] and b["stream"] for b in bodies.values())
    assert "two sentences" in bodies["fast"]["input"][0]["content"]
    assert "concrete example" in bodies["primary"]["input"][0]["content"]
    assert coord.work.error and "Private" not in coord.work.display()
    assert coord.side.answer == "A concise explanation."
    assert chat.budget.requests == 2


def test_pair_admission_is_all_or_nothing_and_a_failed_branch_counts(monkeypatch):
    results = Queue()
    budget = ProviderBudget(plan=True, max_requests=2)
    chat = PlanChat(Mock(), "account", "primary", quick="fast", budget=budget)
    coord = Coordinator(results.put, budget=budget)
    conv = Conversation()
    calls = []

    async def events(self, token, wire, before_send):
        await before_send(None)
        calls.append(self.model)
        if self.primary:
            raise RuntimeError("private diagnostic")
        yield "Main."

    monkeypatch.setattr(PlanChat, "events", events)
    with budget.reserve():
        with pytest.raises(BudgetError, match="request limit"):
            coord.begin("pair", "Question", conv, None, pair_model=chat)
        assert not coord.work and not coord.side and not chat.store.token.called
    coord.begin("pair", "Question", conv, None, pair_model=chat)
    for _ in range(2):
        assert coord.accept(results.get(timeout=3))
    assert sorted(calls) == ["fast", "primary"] and budget.requests == 2
    rows = budget.usage.snapshot()["calls"]
    assert len(rows) == 2 and not any(r["running"] for r in rows)
    assert {r["model"]: r["branch"] for r in rows} == {
        "fast": "side",
        "primary": "think",
    }
    assert coord.work.answer == "Main." and "private" not in coord.side.error
    coord.begin("think", "Another question", conv, lambda: chat)
    assert coord.accept(results.get(timeout=3))
    assert "request limit" in coord.status() and chat.store.token.call_count == 2
    # Instant local controls remain available during exhaustion.
    assert coord.begin("side", "Can you hear me?", conv, None).answer


def test_research_holds_its_summary_slot_until_cancelled(monkeypatch):
    started, release, ended = Event(), Event(), Event()
    budget = ProviderBudget(plan=True, max_requests=1)
    chat = PlanChat(Mock(), "account", "main", quick="fast", budget=budget)
    results = Queue()
    coord = Coordinator(results.put, budget=budget)
    conv = Conversation()

    def collect(query, stop):
        started.set()
        release.wait(3)
        ended.set()
        return [research.Source("T", "url", "Evidence")]

    monkeypatch.setattr(research, "available", lambda: True)
    monkeypatch.setattr(research, "collect", collect)
    with budget.reserve():
        with pytest.raises(BudgetError, match="request limit"):
            coord.begin("research", "Topic", conv, lambda: chat)
        assert not started.is_set()
    coord.begin("research", "Topic", conv, lambda: chat)
    try:
        assert started.wait(2)
        coord.begin("side", "What is a key?", conv, lambda: chat)
        assert coord.accept(results.get(timeout=2))
        assert "request limit" in coord.side.error
        coord.cancel_work()
        assert budget.remaining == 1
    finally:
        release.set()
        assert ended.wait(2)
    assert not budget.requests and not chat.store.token.called


def test_research_rejects_an_impossible_summary_before_disclosing_the_topic(
    monkeypatch,
):
    # The topic and source instructions alone fit. The full model envelope does not.
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", "1000")
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "1")
    chat = PlanChat(Mock(), "account", "main")
    results = Queue()
    coord = Coordinator(results.put, budget=chat.budget)
    monkeypatch.setattr(research, "available", lambda: True)
    lookup = Mock(side_effect=AssertionError)
    monkeypatch.setattr(research, "collect", lookup)
    coord.begin("research", "Topic", Conversation(), lambda: chat)
    assert coord.accept(results.get(timeout=2))
    assert "context limit" in coord.status()
    assert not chat.budget.requests and chat.budget.remaining == 1
    lookup.assert_not_called()
    chat.store.token.assert_not_called()


def test_research_and_pair_include_their_full_context_before_sending(monkeypatch):
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", "2000")
    chat = PlanChat(Mock(), "account", "main", quick="fast")
    results = Queue()
    coord = Coordinator(results.put, budget=chat.budget)
    conv = Conversation()
    monkeypatch.setattr(research, "available", lambda: True)
    source = research.Source("T", "url", "🙂" * 1000)
    lookup = Mock(return_value=[source])
    monkeypatch.setattr(research, "collect", lookup)
    coord.begin("research", "Topic", conv, lambda: chat)
    assert coord.accept(results.get(timeout=2))
    assert "context limit" in coord.status()
    assert not coord.work.sources and not chat.budget.requests
    lookup.assert_called_once()
    with pytest.raises(BudgetError, match="context limit"):
        coord.begin("pair", "🙂" * 600, conv, None, pair_model=chat)
    assert not chat.store.token.called and chat.budget.remaining == 100


def test_failed_job_is_safe_and_does_not_replace_main():
    results = Queue()
    coord = Coordinator(results.put)
    coord.start_turn()
    coord.begin(
        "think", "topic", Conversation(), Mock(side_effect=RuntimeError("secret"))
    )
    assert coord.accept(results.get(timeout=2))
    assert "secret" not in coord.status() and coord.work.error and coord.discussing
    coord.clear()
    assert not coord.discussing and not coord.work


def test_host_keeps_primary_saves_only_main_and_discards_work_on_seek(tmp_path):
    service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    chat, messages = ControlledChat(), []
    host = Host(service, messages.append, cloud=chat)
    host.dispatch(
        {
            "op": "open",
            "planAware": True,
            "source": {
                "kind": "video",
                "title": "Test",
                "url": "https://www.youtube.com/watch?v=Example1234",
                "at": 27,
            },
        }
    )
    a = host.activity

    def send(op, **kwargs):
        host.dispatch(dict(op=op, session=a.session, **kwargs))

    def drain():
        host.dispatch(host.queue.get(timeout=3))

    try:
        send("sample", seq=1, epoch=0, at=27, caption="Neural networks.")
        send("ask", epoch=0, question="Teach the basics.")
        assert chat.open.wait(2)
        drain()
        old = host.turn
        tag = host.listener.stop = Event()
        host.mic_mode = "conversation"
        send("_mic", tag=tag, key="onset", text="follow")
        assert host.turn == old and not chat.stopped.is_set()
        send(
            "coordinate",
            action="interpret",
            epoch=0,
            id=1,
            query="While you're thinking about that, what's a key?",
        )
        drain()
        assert messages[-1]["op"] == "task" and messages[-1]["done"]
        assert not a.turns and not a.state["questions"]
        assert "Teach the basics." in chat.fast.stream.call_args.args[0]
        chat.release.set()
        host.inference.join(3)
        while not host.queue.empty():
            drain()
        assert len(a.state["questions"]) == 1
        assert a.turns[-1]["content"] == "First. Second."
        assert host.speaker.reply.pieces == ["First.", "Second."]
        send("coordinate", action="think", epoch=0, query="Another topic")
        result = host.queue.get(timeout=3)
        send("sample", seq=2, epoch=1, at=7)
        host.dispatch(result)
        assert host.coordinator.work is None and not host.coordinator.recent
        assert messages[-1]["op"] != "task"
        assert not host.speaker.reply
    finally:
        chat.release.set()
        send("stop")
        service.close()


def test_desktop_side_question_and_primary_playback():
    from brain.live import Client
    from brain.voice import Speaker

    chat = ControlledChat()
    ui = Client(None, chat, [])
    played = Queue()
    synth = Mock()
    synth.create.side_effect = lambda text, *args, **kw: (text, 24000)
    ui.speaker = Speaker(
        pytest.fail, lambda data, rate, stop: played.put(data), lambda: synth
    )
    ui.speak.set(True)
    ui.mode.current(3)
    tag = ui.listener.stop = Event()

    def pump(until):
        deadline = monotonic() + 3
        while not until():
            ui.tick()
            sleep(0.005)
            assert monotonic() < deadline, ui.status.get()

    try:
        ui.send("Discuss", spoken="Explain caching.")
        assert chat.open.wait(2)
        pump(lambda: ui.speaker.reply and ui.speaker.reply.cursor == 1)
        assert played.get(timeout=2) == "First."
        ui.voice_event(tag, "onset", "follow")
        assert not chat.stopped.is_set()
        ui.voice_event(tag, "voice", "While you're thinking about that, what is a key?")
        pump(lambda: ui.coordinator.side.finished)
        assert played.get(timeout=2) == "A short answer."
        chat.release.set()
        pump(lambda: ui.session.history)
        assert ui.reply == "First. Second." and played.empty()
        ui.voice_event(tag, "onset", "follow")
        ui.voice_event(tag, "empty", "")
        assert ui.speaker.paused
        ui.voice_event(tag, "onset", "follow")
        ui.voice_event(tag, "voice", "Go on.")
        assert played.get(timeout=2) == "Second."
        assert len(chat.calls) == 1 and len(ui.session.history) == 2
        ui.send("Discuss", spoken="How does that work?")
        pump(lambda: len(ui.session.history) == 4)
        assert "Recent side exchange" in chat.calls[1][0]
        assert "fully_played_phrases" in chat.calls[1][0]
        ui.pause()
        assert not ui.coordinator.recent and not ui.speaker.reply
    finally:
        chat.release.set()
        ui.close()


def test_reviewed_lookup_and_new_topics_while_thinking(monkeypatch):

    from brain.live import Client

    monkeypatch.setattr(research, "available", lambda: True)
    collect = Mock(
        return_value=[
            research.Source("Topic", "https://en.wikipedia.org/?curid=3", "An excerpt.")
        ]
    )
    monkeypatch.setattr(research, "collect", collect)
    chat = ControlledChat()
    ui = Client(None, chat, [])
    try:
        ui.send("Discuss", spoken="Research something private in the background.")
        collect.assert_not_called()
        assert ui.lookup_window == "something private"
        previous = ui.pending_display
        ui.edit_lookup("Topic")
        ui.acknowledge(previous)
        assert not ui.displayed_review[2]
        ui.acknowledge(ui.pending_display)
        ui.submit_lookup()
        assert chat.open.wait(2)
        job = ui.coordinator.work
        collect.assert_called_once_with("Topic", job.stop)
        assert "private" not in chat.calls[0][0]
        ui.send("Discuss", spoken="Can you hear me?")
        assert not job.stop.is_set()
        chat.release.set()
        result = ui.results.get(timeout=2)
        ui.task_result(result)
        ui.show_work()
        assert ui.work_window is job
        assert job.sources == tuple(collect.return_value)
        assert job.sources[0].url in job.display()
        ui.pause()
        ui.task_result(result)
        assert not ui.coordinator.work and ui.work_status.get() == ""
    finally:
        chat.release.set()
        ui.close()


@pytest.mark.parametrize(
    "stale", ["not shown", "edited", "expired", "provider", "offline"]
)
def test_lookup_requires_current_rendered_topic(monkeypatch, stale):
    from brain.live import Client

    monkeypatch.setattr(research, "available", lambda: True)
    ui = Client(None, ControlledChat(), [])
    try:
        ui.review_lookup("Topic")
        if stale != "not shown":
            ui.acknowledge(ui.pending_display)
        if stale == "edited":
            ui.edit_lookup("Something private")
        elif stale == "expired":
            ui.lookup_expires -= 61
        elif stale == "provider":
            ui.chat = ControlledChat()
        elif stale == "offline":
            monkeypatch.setattr(research, "available", lambda: False)
        monkeypatch.setattr(ui, "task", pytest.fail)
        ui.submit_lookup()
        assert ui.lookup_window is None and not ui.current_review()
        assert "Nothing sent" in ui.status.get()
    finally:
        ui.close()
