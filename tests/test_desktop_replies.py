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
        "**Created a task.**",
        "**Done**, the **task** is on your list.",
        "`Created a task.`",
        "### **Created** a task.",
        "I [created](https://example.invalid/tasks) a task.",
        "[It](https://example.invalid/task)'s on your list.",
        "The **task** is\non your list.",
        "The task is\r\nnow on your list.",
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
        f'`{name}`({{"query":"boat"}})',
        f'**{name}**({{"query":"boat"}})',
        f'{{"name":"`{name}`"}}',
        f'[{name}](https://example.invalid/tool)({{"query":"boat"}})',
        f'**[{name}](https://example.invalid/tool_(v(2)))**({{"query":"boat"}})',
        rf'[{name}](https://example.invalid/a\)b)({{"query":"boat"}})',
        f'[{name}](<https://example.invalid/a)b>)({{"query":"boat"}})',
        f'{name}\nTask saved.\n({{"query":"boat"}})',
    ):
        with pytest.raises(PilotError, match="protocol_text"):
            _discussion_only(Reply(text))


def test_removing_a_claim_cannot_join_a_formatted_tool_name_to_arguments():
    text = '[se](https://example.invalid/tool)arch\nTask saved.\n({"query":"boat"})'
    with pytest.raises(PilotError, match="protocol_text"):
        _discussion_only(Reply(text))


def test_protocol_visible_only_after_speech_cleanup_is_still_rejected():
    with pytest.raises(PilotError, match="protocol_text"):
        _discussion_only(Reply('search🔔({"query":"boat"})'))


@pytest.mark.parametrize(
    "text",
    [
        "A search (such as binary search) can use a sorted list.",
        "The crew read the tide table.",
        "Set the sail at an angle.",
        "The mast is 1.5 metres tall.",
        "Which task should we discuss?",
        "A **keel** improves stability. Use `boat` as a variable.",
        "[Keels](https://example.invalid/boats) help a boat stay upright.",
        "A [search](https://example.invalid/tool) (such as binary search) can help.",
    ],
)
def test_ordinary_discussion_remains_available(text):
    assert _discussion_only(Reply(text)).text == text


@pytest.mark.parametrize(
    "prefix", ["[" * 32_000, "[x](https://a/" * 2_000], ids=["labels", "destinations"]
)
def test_unterminated_markup_does_not_hide_a_later_link_or_call(prefix):
    with pytest.raises(PilotError, match="protocol_text"):
        _discussion_only(
            Reply(prefix + ' [search](https://example.invalid/tool)({"query":"boat"})')
        )
    assert _discussion_only(Reply(prefix + " A keel.")).text == prefix + " A keel."
