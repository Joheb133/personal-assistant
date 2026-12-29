"""Model routing and simultaneous speech turns without network access."""

import asyncio
import json
from threading import Event, Thread
from unittest.mock import Mock, call

import pytest

from brain.plan_auth import PlanError
from brain.plan_chat import PlanChat


@pytest.mark.parametrize(
    "question",
    [
        "Hello!",
        "Hey Jarvis, how are you?",
        "Thank you very much.",
        "What do you mean by that?",
        "Could you say that more simply?",
        "What does KV stand for?",
        "What does attention mean?",
        "How do you spell favourite?",
        "How many minutes are in an hour?",
        "Jarvis. Quick question. What is an embedding?",
        "Athena. Quick question. What is an embedding?",
        "Quick answer, what's an embedding?",
    ],
)
def test_brief_turns_only_use_configured_quick_model(question):
    chat = PlanChat(Mock(), "account", "main")
    assert chat.for_turn(question) is chat
    assert chat.for_turn(question, side=True) is chat
    chat.quick = "quick"
    chosen = chat.for_turn(question)
    assert chosen.model == "quick" and chosen.primary == "main"
    assert chosen.client == chat.client and chosen.store is chat.store
    assert chat.model == "main"
    chat.store.token.assert_not_called()


@pytest.mark.parametrize(
    "question", ["What’s a key?", "Who was John Searle?", "Define self-attention."]
)
def test_new_topics_stay_on_main_except_for_brief_asides(question):
    chat = PlanChat(Mock(), "account", "main", quick="quick")
    assert chat.for_turn(question) is chat
    assert chat.for_turn(question, side=True).model == "quick"


@pytest.mark.parametrize(
    "question",
    [
        "Think it through.",
        "Quick question, research this.",
        "Quick question. Explain why this works.",
        "Quickly, look up the latest price.",
        "Quick answer, can you compare these approaches?",
        "Quick question, why? What happens next?",
        "Quick question, derive the formula step-by-step.",
        "What does entropy mean in detail?",
        "What is attention and why is it important?",
        "Explain how gradient descent works.",
        "Quick answer, " + "more context " * 30,
        "Background text\nQuick answer, what does KV stand for?",
    ],
)
def test_depth_and_ambiguous_intent_keep_main_model(question):
    chat = PlanChat(Mock(), "account", "main", quick="quick")
    assert chat.for_turn(question) is chat
    assert chat.for_turn(question, side=True) is chat


def test_side_request_rechecks_selection_and_never_falls_back(monkeypatch):
    chat = PlanChat(Mock(), "account", "main", quick="quick")
    quick = chat.for_turn("What is a key?", side=True)
    chat.store.token.side_effect = PlanError("Provider changed")
    events = Mock(side_effect=AssertionError)
    monkeypatch.setattr(PlanChat, "events", events)
    with pytest.raises(PlanError, match="Provider changed"):
        list(quick.stream("question", (), None, Event()))
    chat.store.token.assert_called_once_with(
        "account", active_model="main", quick_model="quick"
    )
    events.assert_not_called()


def test_aside_can_finish_while_main_is_running(monkeypatch):
    started, release = Event(), Event()
    chat = PlanChat(Mock(), "account", "main", quick="quick")
    output = []

    async def events(self, token, wire, before_send):
        await before_send(None)
        if json.loads(wire)["model"] == "main":
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.01)
            yield "Main explanation."
        else:
            yield "Short definition."

    monkeypatch.setattr(PlanChat, "events", events)
    worker = Thread(
        target=lambda: output.extend(chat.stream("Explain.", (), None, Event()))
    )
    worker.start()
    try:
        assert started.wait(3)
        side = chat.for_turn("What is a key?", side=True)
        assert list(side.stream("Define key.", (), None, Event())) == [
            "Short definition."
        ]
        assert worker.is_alive() and not output
    finally:
        release.set()
        worker.join(3)
    assert not worker.is_alive() and output == ["Main explanation."]
    assert chat.store.token.call_args_list == [
        call("account", active_model="main"),
        call("account", active_model="main", quick_model="quick"),
    ]
