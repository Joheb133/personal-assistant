from threading import Event
from unittest.mock import patch

import pytest

from brain.conversation import Conversation
from brain.intents import intent
from brain.live_session import LocalChat
from brain.memory import MemoryService


@pytest.mark.parametrize(
    "question, paced",
    [
        ("Why does rain smell good?", True),
        ("How does compound interest work?", True),
        ("I'm tired. No questions. Explain recursion.", True),
        ("Explain Searle's Chinese Room.", True),
        ("What is photosynthesis?", True),
        ("Explain the plot of the film.", False),
        ("What is Attack on Titan about?", False),
        ("What is the capital of Portugal?", False),
        ("Conversation mode. Explain gravity.", False),
        ("Explain gravity without pausing.", False),
        ("Quiz me on languages.", False),
    ],
)
def test_speech_pacing_follows_intent(question, paced):
    plan = Conversation().plan(question, adaptive=True)
    assert plan.paced == paced
    if paced:
        assert plan.override and "a new paragraph" in plan.style


def test_local_courtesies_require_a_standalone_turn():
    c = Conversation()
    assert c.plan("Hello.").instant and c.plan("Thanks.").instant
    assert not c.plan("Hello, what is the capital of Spain?").instant
    assert not c.plan("Thanks", image=True).instant


def test_short_spoken_guidance_carries_to_example_without_overriding_depth():
    c = Conversation()
    initial = c.plan(
        "No questions. Just explain why the air smells different right after rain."
    )
    follow = c.plan("Can you give me a specific example of that process?")
    for plan in (initial, follow):
        assert plan.paced and plan.quiet
        assert "under 55 words" in plan.style
    assert "under 55 words" not in c.plan("Explain the chemistry in detail").style
    assert "under 55 words" not in c.plan("Conversation mode. Discuss the plot.").style


def test_opening_reuses_the_original_question_once():
    c = Conversation()
    first = c.plan("What is a KV cache?")
    assert "quick" in first.reply and not first.request
    answer = c.plan(
        "I'm trying to understand how inference works, but I'm quite tired. Don't ask me questions tonight."
    )
    assert not answer.reply and answer.request == "What is a KV cache?"
    assert answer.goal == "how inference works"
    assert answer.quiet and not answer.checks and "three short" in answer.style
    assert "technical depth" in c.plan("Go deeper.").style
    practice = c.plan("Quiz me.")
    assert practice.checks and not practice.quiet
    later = c.plan("What is backpropagation?")
    assert later.quiet and "three short" in later.style
    assert c.plan("Ask me questions again").reply
    assert not c.plan("One more example").quiet
    c.plan("I'm feeling better.")
    assert c.plan("What is attention?").checks


@pytest.mark.parametrize(
    "reply",
    [
        "Just curious.",
        "The quick idea.",
        "We're learning.",
        "I'm tired and don't want to answer questions",
        "I already know about attention.",
    ],
)
def test_opening_handles_natural_replies(reply):
    c = Conversation()
    c.plan("What's backpropagation?")
    plan = c.plan(reply)
    assert plan.request.startswith("What's backpropagation?") and not plan.reply
    if "tired" in reply:
        assert plan.quiet
    if "attention" in reply:
        assert reply in plan.request
    if "curious" in reply:
        assert "three short" in plan.style and not plan.checks
    assert not c.plan("What is a KV cache?").reply


def test_clear_requests_and_media_skip_preflight():
    for q in [
        "What is the capital of Ireland?",
        "What is Attack on Titan about?",
        "What is KV cache in detail?",
        "Explain attention.",
        "Explain the ending.",
        "What is the ending?",
    ]:
        assert Conversation().plan(q).request == q
    q = "What is a KV cache?"
    assert Conversation().plan(q, image=True).request == q
    assert Conversation().plan(q, mode="study").request == q
    c = Conversation()
    assert c.plan(q).reply
    assert (
        c.plan("What is the capital of Ireland?").request
        == "What is the capital of Ireland?"
    )


def test_explicit_defaults_and_reset_in_disposable_vault(tmp_path):
    lib = MemoryService(tmp_path / "vault", tmp_path / "db", {})
    try:
        c = Conversation(lib)
        before = lib.preferences()
        c.plan("I'm tired. No questions tonight.")
        c.plan("I'm studying calculus")
        assert lib.preferences() == before
        assert (
            "Saved"
            in c.plan(
                "Remember that I prefer intuitive explanations before technical detail."
            ).reply
        )
        c.plan("Always keep it short")
        addressed = "Athena, remember that I don't want you to ask me any questions."
        assert intent(addressed) is None
        c.plan(addressed)
        assert lib.preferences() == {
            **before,
            "conversation": {"depth": "brief", "questions": False},
        }
        new = Conversation(lib)
        assert not new.session and not new.goal and "Light" not in new.label()
        assert new.plan("Explain trees").quiet
        new.plan("Ask me questions again.")
        assert not new.plan("Explain trees").quiet
        new.plan("Reset conversation settings")
        assert new.plan("Explain trees").quiet
        new.plan("Hey Athena, forget my conversation preferences")
        assert lib.preferences() == before
    finally:
        lib.close()


def test_preferences_only_from_a_direct_request(tmp_path):
    lib = MemoryService(tmp_path / "vault", tmp_path / "db", {})
    try:
        c = Conversation(lib)
        for q in [
            'The text says "always keep it short".',
            "Why am I tired?",
            'What does "no questions" mean?',
            "Remember that I am tired.",
            "Don't quiz me about this book's ending.",
        ]:
            assert not c.plan(q).reply
        assert not c.session and "conversation" not in lib.preferences()
    finally:
        lib.close()


def test_quiet_stream_filters_before_output_and_preserves_paragraphs():
    c = Conversation()
    plan = c.plan("Don't ask me questions. What is a KV cache?")
    assert plan.request == "What is a KV cache?"
    pieces = [
        "Reuse prior work.",
        "\n\nA cache stores it. W",
        "ant an example",
        "? ",
        "Let me know if you want more.",
    ]
    model = LocalChat("fake")
    with patch.object(model, "_stream", return_value=iter(pieces)) as stream:
        result = "".join(model.stream(plan.request, [], None, Event(), plan=plan))
        assert result == "Reuse prior work.\n\nA cache stores it."
        style = stream.call_args.args[-1]
        assert "Finish with one invitation" not in style and "no questions" in style
    assert "?" not in "".join(plan.filter(["Want to try?"]))
    assert list(plan.filter([])) == []
    assert list(c.plan("Quiz me").filter(pieces)) == pieces
    assert (
        "".join(plan.filter(["See example.org/?page=1."])) == "See example.org/?page=1."
    )


def test_learning_goal_does_not_replace_the_topic_of_a_followup():
    c = Conversation()
    model = LocalChat("fake")
    c.plan("What is a KV cache?")
    first = c.plan("I'm trying to understand how inference works.")
    with patch.object(model, "_stream", return_value=["Answer."]) as stream:
        list(model.stream(first.request, [], None, Event(), plan=first))
        assert "how inference works" in stream.call_args.args[0]
        history = [
            {"role": "user", "content": first.request},
            {"role": "assistant", "content": "Answer."},
        ]
        later = c.plan("Go deeper.")
        list(model.stream(later.request, history, None, Event(), plan=later))
        assert stream.call_args.args[:2] == ("Go deeper.", history)


def test_speech_punctuation_and_one_turn_depth_override():
    c = Conversation()
    assert "No questions" in c.plan("I’m tired don’t ask me any questions").reply
    assert c.plan("How does this work?").quiet
    assert "technical depth" in c.plan("Go deeper").style
    assert "three short" in c.plan("Why?").style
    c.plan("Reset conversation settings")
    assert "No questions" in c.plan("Can you please not ask me any questions?").reply
    assert (
        c.plan("Explain the author’s argument.").request
        == "Explain the author’s argument."
    )
