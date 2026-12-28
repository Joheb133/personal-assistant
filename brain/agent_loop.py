"""Opt-in, single-turn orchestration. No automatic provider, capture or fallback."""

import re
from asyncio import CancelledError as AsyncCancelledError
from collections import deque
from concurrent.futures import CancelledError as FutureCancelledError
from dataclasses import dataclass, field, replace
from time import monotonic

from .agent_context import Context, build_request
from .agent_policy import (
    FINAL_INSTRUCTION,
    INSTRUCTIONS,
    TOOLS,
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


_RECEIPT = re.compile(
    r"\b(?:saved|scheduled|verified|confirmed|approved)(?=$|[.,:;!?])|"
    r"(?:^|[.,:;!?]\s*|\b(?:I|we)(?:'ve| have)? |"
    r"\b(?:it|tasks?|notes?|records?|reminders?|saves?|is|are|was|were|been) )"
    r"(?:(?:now|just|already|successfully|also) ){0,3}"
    r"(?:saved|scheduled|verified|approved|confirmed|created|"
    r"added|sent|launched|deleted|emailed|updated|recorded|logged)\b",
    re.IGNORECASE,
)
_WRITE_REPORT = re.compile(
    r"\b(?:saved|scheduled)\b|"
    r"\b(?:I|we|tasks?|notes?|records?|reminders?)\b[^.!?]{0,80}"
    r"\b(?:verified|confirmed|approved|denied|skipped|declined|stored|recorded|"
    r"logged|created|added|updated|submitted|completed|sent|emailed|deleted)\b|"
    r"\b(?:did|didn't|did not|couldn't|could not|failed to) (?:save|schedule|add)\b|"
    r"\b(?:put|placed|added|moved|is|are|now)\b[^.!?]{0,80}"
    r"\b(?:on|in|to) (?:your|the) (?:task |to[- ]?do )?"
    r"(?:list|calendar|agenda|schedule|vault|notes)\b|"
    r"^all (?:done|set|complete)\b",
    re.IGNORECASE,
)
_EXISTING_RECORD = re.compile(
    r"\b(?:a|the|my|your|some|these|those) (?:saved|scheduled) "
    r"(?=(?:notes?|records?|tasks?|activities|reminders?|events?)\b)",
    re.IGNORECASE,
)


def _discussion(text, verified, *, standalone=False):
    # This route never interprets text as instructions. Keep synthetic protocol
    # snippets and unverified first-person completion language out of playback.
    if re.search(r'@suggest\s*\{|"(?:function_call|call_id)"\s*[:,]', text):
        raise PilotError("protocol_text")
    claims = text
    if standalone:
        # A draft can survive into a later round. Check every response, even
        # before the first proposal. A reference to an existing note is fine.
        claims = " ".join(re.sub(r"[*_~`]", "", claims).split()).replace("’", "'")
        if _RECEIPT.search(claims) or _WRITE_REPORT.search(
            _EXISTING_RECORD.sub("", claims)
        ):
            raise PilotError("unverified_claim")
    else:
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


def _check_client_reply(reply):
    # Keep a malformed continuation from losing already verified outcomes.
    if (
        type(reply) is not Reply
        or type(reply.text) is not str
        or type(reply.calls) is not tuple
        or type(reply.replay) is not tuple
        or any(
            type(c) is not Call
            or type(c.call_id) is not str
            or type(c.name) is not str
            or type(c.arguments) is not dict
            for c in reply.calls
        )
        or any(type(item) is not dict for item in reply.replay)
    ):
        raise PilotError("invalid_response")
    # With calls, validate the exact pairs after preserving independent text.
    # An opaque continuation still stops the batch before the first lookup.
    if not reply.calls and reply.replay:
        raise PilotError("replay")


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
            broker.attach(self._clear, today=today, active_deadline=self.start + 30)

    def _clear(self):
        self.continuation.clear()
        self.pending.clear()
        self.ids.clear()
        self.partial = ""
        if not self.broker.pilot:
            self.prompt = self.answer = self.instructions = ""
            self.tools = ()
            self.context = None

    def _stop_reason(self):
        if self.cancelled():
            self.broker.revoke()
            return "cancelled"
        now = self.clock()
        # Checking the cancellation flag and clock can itself yield. Finish
        # with a local latch read, without entering any client code again.
        if self.broker.pilot:
            if now - self.start - self.broker.review_seconds >= 30:
                return "timeout"
        elif self.broker.revoked_at(now):
            return "revoked"
        elif self.broker.timed_out_at(now):
            return "timeout"

    def stopped(self):
        return self._stop_reason() is not None

    def _provider_stopped(self):
        try:
            self.check()
        except PilotError:
            return True
        return False

    def check(self):
        if reason := self._stop_reason():
            raise PilotError(reason)
        provider = self.provider
        if not self.broker.valid_for(provider) or self.provider is not provider:
            self.broker.revoke()
            raise PilotError("revoked")
        # Time can run out or a stop can arrive during an account or scope
        # lookup. Include it in this poll, even at the last possible write.
        if not self.broker.pilot and (reason := self._stop_reason()):
            raise PilotError(reason)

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
        try:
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
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            if self.broker.pilot:
                raise
            # A damaged replay or schema must not erase a previous receipt.
            raise PilotError("invalid_request") from None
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
        except (AsyncCancelledError, FutureCancelledError):
            if self.broker.pilot:
                raise
            raise PilotError("cancelled") from None
        except Exception as error:
            if self.broker.pilot or (
                isinstance(error, PilotError)
                and str(error) in ("cancelled", "revoked", "timeout")
            ):
                raise
            raise PilotError("provider_failure") from None
        self.check()
        standalone = not self.broker.pilot
        if standalone:
            _check_client_reply(reply)
        try:
            if len(reply.text.encode()) > 32768:
                raise PilotError("response_limit")
        except UnicodeEncodeError:
            raise PilotError("invalid_response") from None
        # Only the frozen pilot accepts save narration after a verified write.
        # Standalone clients report each outcome from its own local receipt.
        verified = self.broker.pilot and self.broker.writes
        proposing = standalone and any(
            c.name in TOOLS and TOOLS[c.name].review for c in reply.calls
        )
        if not reply.calls:
            if not reply.text.strip():
                raise PilotError("empty_response")
            self.answer = _discussion(reply.text, verified, standalone=standalone)
            self.finished = True
            return reply
        if reply.text.strip():
            try:
                draft = _discussion(reply.text, verified, standalone=standalone)
                # Another proposed write cannot replace an independent draft
                # before its review. A substantive final reply still can.
                if proposing and self.partial:
                    reply = replace(reply, text="")
                else:
                    self.partial = draft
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
        authorised = self.broker.valid_for(self.provider) and not self.cancelled()
        now = self.clock()
        elapsed = now - self.start
        if not authorised or (not self.broker.pilot and self.broker.revoked_at(now)):
            self.disclosed.clear()
            self.answer = ""
            status = "cancelled"
        elif (
            not self.broker.pilot
            and status == "answered"
            and self.broker.timed_out_at(now)
        ):
            status, reason = "limited", "timeout"
            self.answer = self.partial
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
            round(1000 * elapsed),
            self.input_bytes,
            tuple(self.outcomes),
            tuple(self.disclosed),
        )
