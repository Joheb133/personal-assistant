"""App questions use shipped facts, never material from a learner's vault."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain import guide
from brain.capabilities import Dispatcher
from brain.intents import help_request
from brain.usage import Usage


@pytest.mark.parametrize(
    "question, topic",
    [
        ("Hey Luna, how do you work?", "overview"),
        ("Is the app aware of how it works?", "guide"),
        ("Can I ask you questions about yourself?", "guide"),
        ("Could you explain how you work please?", "overview"),
        ("How do I learn to use you?", "overview"),
        ("How do you decide what to remember?", "memory"),
        ("How does your memory work?", "memory"),
        ("How do I resume a saved lesson?", "lessons"),
        ("How can I manage lesson evidence?", "evidence"),
        ("Which model are you using?", "models"),
        ("What are you running on?", "models"),
        ("How do you search my vault?", "vault"),
        ("How do I save a note?", "memory"),
        ("How do I find my notes?", "vault"),
        ("Can I use you offline?", "models"),
        ("Luna, what are your settings?", "settings"),
        ("How do I turn on hands-free?", "voice"),
        ("Is my mic on?", "voice"),
        ("What's your current model?", "models"),
        ("What's my current model?", "models"),
        ("How do I use Study Along?", "study"),
        ("How do you teach me?", "teaching"),
        ("How many tokens have you used?", "usage"),
        ("What can't you do?", "limits"),
        ("Can you access my computer?", "limits"),
        ("Are you sending my notes to OpenAI?", "privacy"),
        ("How are you built?", "architecture"),
        ("Search your docs for T3", "t3"),
        ("How do you use T3?", "t3"),
        ("Search your documentation for Ctrl+K", "lessons"),
        ("How does Luna synchronize calendars?", "unknown"),
        ("Search your guide for my secret password", "unknown"),
    ],
)
def test_scoped_question_only_passes_a_topic_to_local_help(question, topic):
    service = Mock(spec=[])
    dispatcher = Dispatcher(service)
    request = dispatcher.prepare(question)
    assert request == ("help", {"topic": topic}, False)
    result = dispatcher.execute(*request)
    assert result.status == "done" and result.data == {"topic": topic}
    assert ("can't verify" in result.text) == (topic == "unknown")
    assert "secret password" not in result.text
    assert not service.mock_calls and dispatcher.pending is None


@pytest.mark.parametrize(
    "question",
    [
        "How does human memory work?",
        "How do language models work?",
        "How do you work out a percentage?",
        "How do you decide which theorem to apply?",
        "Explain your reasoning about the model in this paper.",
        "Can you teach me how to build a language model?",
        "How do I start a lesson plan for a class?",
        "What do you remember about eclipses?",
        "For example, how do you work?",
        "Translate “How does Luna work?”",
        "How do you work? Save a note about eclipses.",
        "Luna, forget that note.",
    ],
)
def test_unrelated_or_mixed_questions_are_not_app_help(question):
    assert help_request(question) is None


def test_only_shipped_sections_are_addressable(monkeypatch):
    assert set(guide._sections()) == {*guide.TOPICS, "unknown"}
    for topic in guide._sections():
        for client in ("desktop", "study"):
            text = guide.answer(topic, client)
            assert text and "couldn't open" not in text and "\n" not in text
    assert Dispatcher(None).execute("help", {"topic": "../file"}).status == "failed"
    monkeypatch.setattr(guide, "files", Mock(side_effect=OSError("private path")))
    guide._sections.cache_clear()
    try:
        result = Dispatcher(None).execute("help", {"topic": "models"})
        assert "couldn't open" in result.text and "private path" not in result.text
        assert help_request("Search your docs for Ctrl+K") == (
            "help",
            {"topic": "unknown"},
        )
    finally:
        guide._sections.cache_clear()


def test_tool_questions_use_the_live_registry():
    assert help_request("What tools can you use?") == ("help", {"all": True})
    assert help_request("How do your tools work?") == ("help", {"all": True})
    assert help_request("Hey Luna, what can you do?") == ("help", {})


def test_configured_routes_and_meter_are_live_without_provider_or_history_access():
    plan = SimpleNamespace(model="main-test", quick="fast-test")
    meter = Usage(20)
    ui = SimpleNamespace(cloud=plan, budget=SimpleNamespace(usage=meter))
    d = Dispatcher(None, client="study")
    models = d.execute("help", {"topic": "models"})
    text = guide.display(models, ui, study=True)
    assert "main-test" in text and "fast-test" in text
    usage = d.execute("help", {"topic": "usage"})
    assert "0/20" in guide.display(usage, ui, study=True)
    meter.update(meter.start("private-call"), input_tokens=25, cached_tokens=10)
    text = guide.display(usage, ui, study=True)
    assert "1/20" in text and "25 in" in text and "10 cached" in text
    assert "private-call" not in text and "quota unavailable" in text
    local = SimpleNamespace(cloud=False, text_chat=None, chat=None)
    assert "no discussion model" in guide.display(models, local)
