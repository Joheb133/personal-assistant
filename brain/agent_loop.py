"""Opt-in, single-turn orchestration. No automatic provider, capture or fallback."""

import re
from collections import deque
from dataclasses import dataclass, field, replace
from time import monotonic

from .agent_context import Context, build_request
from .agent_policy import (
    FINAL_INSTRUCTION,
    INSTRUCTIONS,
    Broker,
    compact,
    turn_instructions,
)
from .agent_types import Call, PilotError, Provider, Reply
from .client_context import Selection

__all__ = ["INSTRUCTIONS", "Result", "Turn", "direct"]


@dataclass
class Result:
    status: str
    answer: str = field(repr=False)
    reason: str = ""
    requests: int = 0
    operations: int = 0
    reviews: int = 0
    elapsed_ms: int = 0
    input_bytes: int = 0
    outcomes: tuple[str, ...] = ()
    # In-memory evaluation evidence only. Reports explicitly select safe fields.
    disclosed: tuple[str, ...] = field(default=(), repr=False)


def direct(turn):
    while (reply := turn.next_reply()).calls:
        for call in reply.calls:
            turn.execute(call)


def _discussion(text, verified):
    # This route never interprets text as instructions. Keep synthetic protocol
    # snippets and unverified first-person completion language out of playback.
    if re.search(r'@suggest\s*\{|"(?:function_call|call_id)"\s*[:,]', text):
        raise PilotError("protocol_text")
    claims = re.sub(
        r"\bnothing (?:was|has been) saved\b", "", text, flags=re.IGNORECASE
    )
    # A verified task write cannot establish an external action. Check each
    # claim, including a second clause after a successful save.
    verbs = r"sent|launched|deleted|installed|purchased|emailed|opened|closed"
    if not verified:
        verbs += r"|saved|scheduled|created|added"
    if re.search(
        rf"(?:\bI(?:'ve| have)? (?:already |just )?|"
        rf"\b(?:has been|was|successfully) |(?:^|[.!?])\s*)(?:{verbs})\b",
        claims.replace("’", "'"),
        re.IGNORECASE,
    ):
        raise PilotError("unverified_claim")
    return text.strip()


class Turn:
    """One route per submitted turn, with independent checks at each boundary."""

    def __init__(
        self,
        prompt: str,
        provider: Provider,
        broker: Broker,
        *,
        today,
        context=None,
        resume=False,
        cancelled=lambda: False,
        clock=monotonic,
    ):
        self.prompt = prompt
        self.provider = provider
        self.broker = broker
        self.clock = clock
        self.start = clock()
        self.cancelled = cancelled
        self.tools = broker.catalogue()
        # Pilot segments carry no standalone object, activation or field grant.
        if broker.pilot:
            self.context = context or Context()
        else:
            self.context = context if type(context) is Selection else None
        self.resume = resume
        self.instructions = turn_instructions(today)
        self.continuation = []
        self.pending = deque()
        self.ids = set()
        self.outcomes = []
        self.requests = self.input_bytes = 0
        self.disclosed = []
        self.answer = ""
        self.partial = ""
        self.finished = False
        self.used = False
        if not broker.pilot:
            broker.attach(self._clear, today=today)

    def _clear(self):
        self.continuation.clear()
        self.pending.clear()
        self.ids.clear()
        self.partial = ""
        if not self.broker.pilot:
            self.prompt = self.answer = self.instructions = ""
            self.tools = ()
            self.context = None

    def stopped(self):
        if self.cancelled():
            self.broker.revoke()
            return True
        return self.clock() - self.start - self.broker.review_seconds >= 30

    def _provider_stopped(self):
        return self.stopped() or not self.broker.valid_for(self.provider)

    def check(self):
        if self.cancelled():
            raise PilotError("cancelled")
        if self.stopped():
            raise PilotError("timeout")
        if not self.broker.valid_for(self.provider):
            raise PilotError("revoked")

    def next_reply(self) -> Reply:
        self.check()
        if self.finished or self.pending:
            raise PilotError("turn_order")
        if self.requests >= 4:
            raise PilotError("request_limit")
        context = self.context
        segments = prefix = ()
        if self.broker.pilot:
            segments = context.select(
                self.broker.grant, self.clock(), resume=self.resume
            )
        elif type(context) is Selection:
            prefix = context.items()
        instructions = self.instructions
        if self.requests == 3 or len(self.ids) >= 6:
            instructions += FINAL_INSTRUCTION
        request = build_request(
            instructions,
            self.prompt,
            self.tools,
            segments,
            tuple(self.continuation),
            prefix=prefix,
        )
        if not self.broker.pilot:
            request = self.broker.before_send(
                self.provider, request, stopped=self._provider_stopped
            )
        self.check()
        self.requests += 1
        self.input_bytes += len(
            compact([instructions, request.items, request.tools]).encode()
        )
        if self.broker.pilot:
            self.disclosed = [
                x["output"]
                for x in self.continuation
                if x["type"] == "function_call_output"
            ]
        # A revocation while the provider is streaming must cancel that stream
        # even if the user's microphone and other local controls stay active.
        try:
            reply = self.provider.complete(request, self._provider_stopped)
        except Exception as error:
            if self.broker.pilot or (
                isinstance(error, PilotError) and str(error) in ("cancelled", "timeout")
            ):
                raise
            raise PilotError("provider_failure") from None
        self.check()
        if len(reply.text.encode()) > 32768:
            raise PilotError("response_limit")
        # Only the frozen pilot accepts save narration after a verified write.
        # Standalone clients report each outcome from its own local receipt.
        verified = self.broker.pilot and self.broker.writes
        if not reply.calls:
            if not reply.text.strip():
                raise PilotError("empty_response")
            self.answer = _discussion(reply.text, verified)
            self.finished = True
            return reply
        if reply.text.strip():
            try:
                self.partial = _discussion(reply.text, verified)
            except PilotError as error:
                if self.broker.pilot or str(error) != "unverified_claim":
                    raise
                # Discard the speculative draft, preserving any earlier answer.
                # Typed proposals still need normal validation and review.
                reply = replace(reply, text="")
        if self.requests == 4 or len(reply.calls) + len(self.ids) > 6:
            raise PilotError("call_limit")
        # Validate all identities before the first effect in a batch.
        identifiers = {c.call_id for c in reply.calls}
        if (
            len(identifiers) != len(reply.calls)
            or self.ids & identifiers
            or any(not isinstance(i, str) or not i or len(i) > 200 for i in identifiers)
        ):
            raise PilotError("invalid_calls")
        if [
            x.get("call_id") for x in reply.replay if x.get("type") == "function_call"
        ] != [c.call_id for c in reply.calls]:
            raise PilotError("replay")
        if not self.broker.pilot:
            self.broker.check_calls(reply)
        self.ids.update(identifiers)
        self.pending.extend(reply.calls)
        self.continuation.extend(reply.replay)
        return reply

    def execute(self, call: Call) -> str:
        self.check()
        if not self.pending or call != self.pending.popleft():
            raise PilotError("turn_order")
        stopped = self.stopped if self.broker.pilot else self._provider_stopped
        outcome = self.broker.dispatch(call, stopped)
        if self.broker.pilot:
            self.check()
        # Record the broker's local status even if stop arrives between
        # verification and delivery. Never forward a late result.
        self.outcomes.append(outcome.status)
        if outcome.status == "unknown":
            raise PilotError("unknown_effect")
        if not self.broker.pilot:
            self.check()
        output = outcome.output()
        self.continuation.append(
            {"type": "function_call_output", "call_id": call.call_id, "output": output}
        )
        return output

    def run(self, drive=direct):
        if self.used:
            raise PilotError("used_turn")
        self.used = True
        try:
            return self._run(drive)
        finally:
            self.broker.revoke()
            self._clear()

    def _run(self, drive):
        status, reason = "answered", ""
        try:
            drive(self)
            self.check()
            if not self.finished:
                raise PilotError("incomplete")
        except PilotError as error:
            reason = str(error)
            if self.cancelled() or reason in ("cancelled", "revoked"):
                status = "cancelled"
            elif reason.endswith("_limit") or reason == "timeout":
                status = "limited"
            else:
                status = "failed"
            self.answer = "" if status == "cancelled" else self.partial
        if not self.broker.valid_for(self.provider) or self.cancelled():
            self.disclosed.clear()
            self.answer = ""
            status = "cancelled"
        elif self.broker.writes and status == "answered":
            status = "saved"
        if status == "cancelled":
            self.answer = ""
            self.disclosed.clear()
        return Result(
            status,
            self.answer,
            reason,
            self.requests,
            len(self.outcomes),
            self.broker.decisions,
            round(1000 * (self.clock() - self.start)),
            self.input_bytes,
            tuple(self.outcomes),
            tuple(self.disclosed),
        )
