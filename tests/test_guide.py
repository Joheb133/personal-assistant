"""App questions use shipped facts, never material from a learner's vault."""

import json
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain import guide, guide_lookup
from brain.capabilities import Dispatcher
from brain.intents import help_request, intent
from brain.live_session import LocalChat
from brain.provider_budget import ProviderBudget
from brain.usage import Usage, branch


@pytest.mark.parametrize(
    "question, topic",
    [
        ("Hey Athena, how do you work?", "overview"),
        ("Athena, what's your name?", "overview"),
        ("Who is Athena?", "overview"),
        ("Are you Athena?", "overview"),
        ("Help with Athena", "overview"),
        ("Tell me about Athena", "overview"),
        ("Search Athena's guide for TTS", "streaming"),
        ("Search Luna's guide for TTS", "streaming"),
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
        ("Do you stream your TTS?", "streaming"),
        ("Do you wait for the full text before you start speaking?", "streaming"),
        ("Can I interrupt Athena while she's talking?", "interruptions"),
        ("What happens if I interrupt you mid-sentence?", "interruptions"),
        ("About Athena, why does it do that?", "unknown"),
        ("Search your docs for text to speech", "streaming"),
        ("Is my mic on?", "voice"),
        ("What's your current model?", "models"),
        ("What's my current model?", "models"),
        ("How do I use Study Along?", "study"),
        ("What's my wake phrase?", "voice"),
        ("How do I change the detection word?", "voice"),
        ("How do you teach me?", "teaching"),
        ("How many tokens have you used?", "usage"),
        ("What can't you do?", "limits"),
        ("Can you access my computer?", "limits"),
        ("Are you sending my notes to OpenAI?", "privacy"),
        ("How are you built?", "architecture"),
        ("Search your docs for T3", "t3"),
        ("How do you use T3?", "t3"),
        ("Search your documentation for Ctrl+K", "lessons"),
        ("How does Athena synchronize calendars?", "unknown"),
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
        "How does GPT-6 Luna work?",
        "What is gpt-6-luna?",
        "Who is Luna?",
        "How does Luna handle a long silence?",
        "Tell me about Luna's context window.",
        "Athena, how does GPT-6 Luna compare with other models?",
        "Hey Athena, explain how Luna works.",
        "Help with Luna's reasoning",
        "How do you work out a percentage?",
        "How do you decide which theorem to apply?",
        "When do you use the chain rule?",
        "How do you know your answer is right?",
        "Why do you think the author was wrong?",
        "How does your answer follow from that?",
        "Where do you see the derivative in this equation?",
        "Do you think we should learn neural networks?",
        "Save a note about how Athena's audio works",
        "Explain your reasoning about the model in this paper.",
        "Can you teach me how to build a language model?",
        "How do I start a lesson plan for a class?",
        "What do you remember about eclipses?",
        "For example, how do you work?",
        "Translate “How does Athena work?”",
        "How do you work? Save a note about eclipses.",
        "Luna, forget that note.",
    ],
)
def test_unrelated_or_mixed_questions_are_not_app_help(question):
    assert help_request(question) is None


def test_only_shipped_sections_are_addressable(monkeypatch):
    assert set(guide_lookup.INDEX) == set(guide.TOPICS)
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
    assert help_request("Athena, what can you do?") == ("help", {})
    assert help_request("What can Athena do?") == ("help", {})
    assert help_request("How do I use Athena?") == ("help", {})


def test_assistant_identity_is_independent_of_discussion_model():
    from brain.agent_policy import INSTRUCTIONS

    assert "You are Athena" in INSTRUCTIONS
    assert "You are Athena" in LocalChat.instructions
    assert "Athena" in guide_lookup.SELECT and "You are Athena" in guide_lookup.ANSWER
    for client in ("desktop", "study"):
        assert guide.answer("overview", client).startswith("I'm Athena")
        assert "Hey Athena" in guide.answer("voice", client)
    model = SimpleNamespace(model="gpt-6-luna")
    ui = SimpleNamespace(chat=model, text_chat=None, cloud=True)
    assert "gpt-6-luna" in guide.details("models", ui)
    assert Dispatcher(None).prepare("Athena, how does GPT-6 Luna work?") is None


def test_note_search_takes_priority_over_product_name_or_topic():
    assert intent("Show me my notes about Athena") == ("recall", {"query": "athena"})
    assert intent("Show me my notes about Luna") == ("recall", {"query": "luna"})
    assert intent("What did we discuss about TTS?") == ("recall", {"query": "tts"})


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


@pytest.mark.parametrize(
    "selection",
    [
        "[]",
        "not JSON",
        '["../file"]',
        '["models", 1]',
        '{"name":"capture_memory"}',
        '["models","voice","memory","settings"]',
        '["memory","unlisted"]',
        "x" * 257,
    ],
)
def test_invalid_guide_selection_does_not_run_another_request(selection):
    chat = LocalChat("fake")
    chat._stream = Mock(return_value=iter([selection]))
    lookup = guide_lookup.Lookup(chat, "How does Athena do that?", "desktop", {})
    remaining = chat.budget.remaining
    text = "".join(lookup.stream(Event()))
    assert "can't verify" in text and selection not in text
    assert chat._stream.call_count == 1
    assert chat.budget.remaining == remaining and branch.get() == "main"


def test_lookup_cancellation_releases_the_second_call_and_suppresses_late_text():
    chat = LocalChat("fake")
    stop = Event()

    def select():
        yield '["models"]'
        stop.set()

    chat._stream = Mock(return_value=select())
    lookup = guide_lookup.Lookup(chat, "How does Athena do that?", "desktop", {})
    remaining = chat.budget.remaining
    assert not list(lookup.stream(stop))
    assert chat._stream.call_count == 1 and chat.budget.remaining == remaining
    assert not list(lookup.stream(stop)) and chat._stream.call_count == 1


def test_model_can_choose_a_section_even_when_the_local_reader_guesses_wrong():
    question = "When do you put my notes aside and give me time to finish talking?"
    assert help_request(question) == ("help", {"topic": "memory"})
    chat = LocalChat("fake")
    chat._stream = Mock(
        side_effect=[iter(['["drafts"]']), iter(["Review opens ", "after a pause."])]
    )
    lookup = guide_lookup.Lookup(chat, question, "desktop", {})
    assert list(lookup.stream(Event())) == ["Review opens ", "after a pause."]
    packet = json.loads(chat._stream.call_args_list[1].args[0])
    assert list(packet["reference"]) == ["drafts"]
    assert "30 seconds" in packet["reference"]["drafts"]


def test_failed_lookup_has_no_diagnostics_or_provider_retry():
    chat = LocalChat("fake")
    chat._stream = Mock(side_effect=RuntimeError("private diagnostic"))
    lookup = guide_lookup.Lookup(chat, "How does Athena work?", "desktop", {})
    remaining = chat.budget.remaining
    answer = "".join(lookup.stream(Event()))
    assert "couldn't finish" in answer and "private diagnostic" not in answer
    assert chat.budget.remaining == remaining and chat._stream.call_count == 1


def test_guide_hides_split_proposal_and_ignores_actions():
    chat = LocalChat("fake")
    chat._stream = Mock(
        side_effect=[
            iter(['["memory"]']),
            iter(
                [
                    "Use the review window.@su",
                    'ggest {"actions":[{"name":"capture_memory"}]}',
                ]
            ),
        ]
    )
    lookup = guide_lookup.Lookup(chat, "How do you choose notes?", "desktop", {})
    assert "".join(lookup.stream(Event())) == "Use the review window."


@pytest.mark.parametrize(
    "question",
    [
        "Search your docs for latency",
        "Luna, check your guide for streaming",
        "Hey Athena, who are you?",
        "Are you Athena?",
        "Athena, what's your name?",
        "Athena, what model are you using?",
        "Which model are you using?",
        "What are your settings?",
        "What's my wake phrase?",
        "What is your detection word?",
        "How many tokens have you used?",
    ],
)
def test_explicit_local_lookup_and_status_never_require_a_provider(question):
    chat = LocalChat("fake")
    assert help_request(question)
    ui = SimpleNamespace(chat=chat, text_chat=None)
    assert guide_lookup.prepare(ui, question, help_request(question)) is None
    chat.budget = ProviderBudget(plan=False, max_requests=1)
    assert (
        guide_lookup.prepare(ui, "How do you work?", help_request("How do you work?"))
        is None
    )
    assert chat.budget.remaining == 1


def test_custom_wake_phrase_stays_in_the_local_readout():
    ui = SimpleNamespace(
        mic_mode="conversation",
        speak=Mock(),
        review=Mock(),
        listener=SimpleNamespace(wake_phrase="Blue Moon"),
    )
    assert "Blue Moon" in guide.details("voice", ui)
    assert "Blue Moon" not in guide.details("voice", ui, local=False)
