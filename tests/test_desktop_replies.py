"""Separate untrusted narration from typed proposals before desktop delivery."""

import pytest

from brain.agent_policy import compact
from brain.agent_types import Call, PilotError, Reply
from brain.desktop_turn import _discussion_only
from brain.inventory import TOOLS


@pytest.mark.parametrize(
    "claim",
    [
        "Done, the task is on your list.",
        "All set — check your calendar.",
        "The reminder is now on your calendar.",
        "It's in your task list.",
        "Created a task.",
        "I just added the task.",
        "Task save verified.",
    ],
)
def test_discard_claims_without_losing_typed_proposals_or_independent_answers(claim):
    call = Call(
        "one",
        "save_record",
        {"title": "Hull", "body": "Fold paper", "due": "2027-01-03"},
    )
    item = {
        "type": "function_call",
        "name": call.name,
        "call_id": call.call_id,
        "arguments": compact(call.arguments),
    }
    answer = "A keel offers added stability."
    for text, expected in (
        (claim, ""),
        (f"{answer} {claim}", answer),
        (f"{claim} {answer}", answer),
    ):
        proposal = Reply(text, (call,), (item,))
        filtered = _discussion_only(proposal)
        assert filtered.text == expected
        assert filtered.calls is proposal.calls and filtered.replay is proposal.replay
    with pytest.raises(PilotError):
        _discussion_only(Reply(claim))


@pytest.mark.parametrize("name", TOOLS)
def test_tool_syntax_cannot_become_display_or_playback_text(name):
    for text in (
        f'{name}({{"query":"boat"}})',
        f"Try {name} (ref='private').",
        f'{{"name":"{name}"}}',
        f"See {{'name': '{name}'}}.",
    ):
        with pytest.raises(PilotError, match="protocol_text"):
            _discussion_only(Reply(text))


@pytest.mark.parametrize(
    "text",
    [
        "A search (such as binary search) can use a sorted list.",
        "The crew read the tide table.",
        "Set the sail at an angle.",
        "The mast is 1.5 metres tall.",
        "Which task should we discuss?",
    ],
)
def test_ordinary_discussion_remains_available(text):
    assert _discussion_only(Reply(text)).text == text
