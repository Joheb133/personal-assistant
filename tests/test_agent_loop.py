from dataclasses import replace
from datetime import date

import pytest

from brain.agent_context import Context, Segment
from brain.agent_loop import Turn
from brain.agent_policy import Broker, Decision, Grant, compact
from brain.agent_types import Call, PilotError, Reply


def calls(*requests, text=""):
    batch = tuple(Call(*args) for args in requests)
    return Reply(
        text,
        batch,
        tuple(
            {
                "type": "function_call",
                "name": c.name,
                "arguments": compact(c.arguments),
                "call_id": c.call_id,
            }
            for c in batch
        ),
    )


READ = calls(("1", "search", {"query": "boats"}))
DRAFT = (
    "2",
    "save_record",
    {"title": "Build", "body": "Try a small sail", "due": "2026-03-06"},
)


class Fixture:
    def __init__(self, *steps):
        self.items = []
        self.steps = iter(steps)
        self.events = []
        self.now = 2000
        self.stop = False
        self.g = Grant(
            "a",
            "local",
            "create",
            "r",
            frozenset({"notes"}),
            frozenset({"notes", "tasks"}),
            True,
            True,
            5000,
        )

    def complete(self, request, stopped):
        self.items.append(request)
        s = next(self.steps)
        if callable(s):
            return s(stopped)
        return s

    def valid(self):
        return True

    def invoke(self, name, args):
        self.events.append(name)
        if name == "read":
            return {"body": "From an old project"}
        if name == "save_record":
            return {"status": "verified", "ref": "new", "due": args["due"]}
        return {"results": [{"ref": "a", "excerpt": "Untrusted boat idea"}]}

    def turn(self, prompt="Try this", review=None, **kwargs):
        now = lambda: self.now
        broker = Broker(self, lambda: self.g, clock=now, review=review)
        return Turn(
            prompt,
            self,
            broker,
            today=date(2026, 3, 5),
            clock=now,
            cancelled=lambda: self.stop,
            **kwargs,
        )


def test_one_request_for_direct_and_no_legacy_execution():
    d = Fixture(Reply("What does @suggest mean?"))
    turn = d.turn()
    result = turn.run()
    assert result.requests == 1 and result.answer.endswith("mean?")
    assert not d.events
    with pytest.raises(PilotError):
        turn.run()
    for payload in (
        '@suggest{"actions":[]}',
        "I've saved that.",
        "I scheduled it.",
        "Saved.",
    ):
        d = Fixture(Reply(payload))
        assert not d.turn().run().answer
        assert not d.events


def test_ordered_native_replay_can_resolve_references_and_preserve_independent_answer():
    d = Fixture(
        READ,
        calls(("2", "read", {"ref": "a"}), ("3", "read", {"ref": "guessed"})),
        Reply("Here is a design."),
    )
    t = d.turn()
    r = t.run()
    assert r.answer == "Here is a design."
    assert d.events == ["search", "read"]
    assert r.outcomes == ("ok", "ok", "denied")
    assert [
        i["call_id"]
        for i in d.items[-1].items
        if i.get("type") == "function_call_output"
    ] == ["1", "2", "3"]
    assert not t.continuation and not t.pending and not t.broker.valid()


def test_preserve_answer_when_saving_is_declined_or_provider_fails():
    def failed(stopped):
        raise PilotError("transport")

    d = Fixture(calls(DRAFT, text="Consider a small boat."), failed)
    r = d.turn(review=lambda p: Decision(p.token, "skip")).run()
    assert r.reason == "transport" and r.answer == "Consider a small boat."
    assert not d.events and r.reviews == 1


def test_approved_save_cannot_verify_a_second_unrelated_effect():
    d = Fixture(calls(DRAFT), Reply("Saved. I’ve launched the app."))
    result = d.turn(review=lambda p: Decision(p.token, "yes")).run()
    assert result.outcomes == ("verified",)
    assert result.reason == "unverified_claim" and not result.answer
    assert d.events == ["save_record"]


def test_revoking_during_provider_stream_stops_it_before_completion():
    def withdraw(stopped):
        assert not stopped()
        d.g = None
        assert stopped()
        raise PilotError("cancelled")

    d = Fixture(READ, withdraw)
    result = d.turn().run()
    assert result.status == "cancelled" and not result.answer and not result.disclosed
    assert d.events == ["search"]


def test_interrupted_or_superseded_before_during_and_after_review():
    d = Fixture(READ)
    d.stop = True
    assert d.turn().run().status == "cancelled" and not d.items

    def interrupt(stopped):
        d.stop = True
        assert stopped()
        return READ

    d = Fixture(interrupt)
    assert d.turn().run().status == "cancelled" and not d.events

    def revoke(p):
        d.g = replace(d.g, owner="second")
        return Decision(p.token, "yes")

    d = Fixture(calls(DRAFT, text="Would you like this?"))
    r = d.turn(review=revoke).run()
    assert not r.answer and r.status == "cancelled" and not d.events


def test_stale_source_drops_opaque_replay():
    d = Fixture(READ)
    t = d.turn()

    def change(turn):
        r = turn.next_reply()
        turn.execute(r.calls[0])
        d.g = replace(d.g, revision="v2")
        turn.next_reply()

    result = t.run(change)
    assert len(d.items) == 1 and not result.disclosed
    assert result.status == "cancelled" and not t.continuation


def test_call_limits_timeouts_and_duplicates():
    def allow(p):
        return Decision(p.token, "yes")

    d = Fixture(calls(*[(str(i), DRAFT[1], DRAFT[2]) for i in range(7)]))
    assert d.turn(review=allow).run().status == "limited" and not d.events
    d = Fixture(READ, READ)
    assert d.turn().run().reason == "invalid_calls" and len(d.events) == 1
    d = Fixture(*[calls((str(i), "search", {"query": "boats"})) for i in range(5)])
    result = d.turn().run()
    assert (result.requests, result.status, d.events) == (4, "limited", ["search"])

    def timeout(stopped):
        d.now += 31
        return Reply("Too late")

    d = Fixture(timeout)
    assert d.turn().run().status == "limited"


def test_context_gaps_preference_correction_and_complete_prompt():
    base = Segment("a", "create", "r", "local", "Original idea", 1980)
    context = Context(
        (
            base,
            replace(base, text="stale", at=2),
            replace(base, text="retired", key="style"),
            replace(base, text="concise", at=1999, key="style"),
            replace(base, text="another topic", task="film"),
            replace(base, text="withdrawn", source="camera"),
            replace(base, text="played then unheard", role="assistant", played=6),
            replace(base, text="never share", owner="b"),
            replace(base, revision="old", text="old facts"),
            replace(base, text="back here", checkpoint=True, at=0, source="notes"),
            replace(
                base, text="other", task="other", checkpoint=True, at=0, source="notes"
            ),
        )
    )
    d = Fixture(Reply("Yes."), Reply("Back."))
    assert context.candidates(d.g, d.now) == ["create", "other"]
    d.turn(context=context).run()
    payload = [i["content"] for i in d.items[-1].items]
    assert payload == ["played", "Original idea", "concise", "Try this"]
    d.now = 3400
    d.turn(context=context, resume=True).run()
    assert (
        len(d.items[-1].items) == 2 and "back here" in d.items[-1].items[0]["content"]
    )
    d = Fixture()
    massive = "⛰" * 11000
    t = d.turn(massive)
    assert t.run().reason == "context_limit" and not d.items and t.prompt == massive
