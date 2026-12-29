"""One explicitly composed desktop discussion. No default provider or tool access."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from threading import Event, Thread
from time import monotonic

from .agent_loop import Turn, _discussion
from .agent_policy import (
    Adapter,
    ClientBroker,
    ClientGrant,
    ClientProvider,
    Decision,
    Preview,
)
from .agent_types import Call, PilotError, Reply
from .client_context import Clarification, Selection
from .inventory import TOOLS
from .provider_budget import MAX_STREAM_BYTES, BudgetError, ProviderBudget, encode
from .voice import spoken_text


@dataclass(frozen=True, repr=False)
class Binding:
    """Issued outside the model for one accepted Observation.turn_id.

    The three live checks (current, active, recipient) must be local, nonblocking
    and thread safe. The disposable provider accepts canonical Request objects.
    """

    provider: ClientProvider
    adapter: Adapter
    current: Callable[[], ClientGrant | None]
    context: Selection


@dataclass(repr=False)
class Review:
    preview: Preview
    ready: Event = field(default_factory=Event)
    choice: str = "cancel"


@dataclass(frozen=True, repr=False)
class Answer:
    text: str
    status: str


_TOOL = "(?:" + "|".join(map(re.escape, TOOLS)) + ")"
_PROTOCOL = re.compile(
    r"@suggest\b|\b(?:encrypted_content|function_calls?(?:_output)?|call_id|"
    r"tool_calls?(?:_id)?|save_record)\b|"
    r"""["'](?:arguments|args|actions|status|evidence|output|type)["']\s*:"""
    rf"""|["'](?:name|tool|function)["']\s*:\s*["']{_TOOL}["']"""
    # A rejected claim may also remove the tool name (e.g. "installed").
    r"""|^\s*\(\s*\{\s*["']\w+["']\s*:"""
    # Distinguish a call from an ordinary aside such as "search (for example …)".
    rf"""|\b{_TOOL}(?:\(|\s+\(\s*(?:["'{{\[\)]|\w+\s*=))""",
    re.IGNORECASE,
)
_EFFECT = re.compile(
    r"^\s*(?:all )?(?:done|set|complete)\s*(?:$|[.,!:;—–-])|"
    r"\b(?:tasks?|notes?|records?|reminders?|it|that|this)"
    r"(?:['’]s| (?:is|are|was|were))(?: (?:now|already))? (?:on|in) "
    r"(?:your|the) (?:(?:task|to[- ]?do) )?(?:list|calendar|agenda|schedule|vault|notes)\b|"
    r"\b(?:verified|unconfirmed|confirmed|approved|executed|saved|scheduled|"
    r"deleted|installed|purchased|emailed|succeeded|successfully)\b|"
    r"\b(?:tasks?|notes?|records?|saves?|writes?|operations?|actions?|requests?|"
    r"reminders?|it|I|we)\b.{0,48}\b(?:created|added|sent|launched|updated|"
    r"recorded|logged|successful|done|completed?|failed|denied|skipped|declined|pending)\b",
    re.IGNORECASE,
)


def _link_label(match):
    """Keep the label and everything after the matching close, including arguments."""
    label, tail = match.groups()
    depth = 1
    # Escapes and angle-bracketed destinations can contain literal parentheses.
    for token in re.finditer(r"\\.|<[^<>]*>|[()]", tail):
        if token[0] == "(":
            depth += 1
        elif token[0] == ")":
            depth -= 1
            if not depth:
                return label + tail[token.end() :]
    return match[0]


def _discussion_forms(text):
    """Validate original, formatted and spoken prose without changing delivery."""
    yield text
    # Speech deliberately hides URLs through whitespace, even past a link's
    # closing parenthesis. Check visible text independently of that redaction.
    # Stop at the next '[' so malformed links cannot hide later ones or force rescans.
    visible = re.sub(r"\[([^\[\]]+)\]\(([^\[]*)", _link_label, text)
    visible = visible.replace("**", "").replace("`", "")
    visible = " ".join(visible.lstrip(" #*").split())
    if visible != text:
        yield visible
    spoken = spoken_text(text.strip())
    if spoken != text and spoken != visible:
        yield spoken


def _reject_protocol(text):
    if any(_PROTOCOL.search(form) for form in _discussion_forms(text)):
        raise PilotError("protocol_text")


def _claims_effect(text):
    if _EFFECT.search(text):
        return True
    try:
        _discussion(text, False)
    except PilotError as error:
        if str(error) != "unverified_claim":
            raise
        return True
    return False


def _discussion_only(reply):
    """Keep protocol out of prose and reserve effect reports for local receipts."""
    _reject_protocol(reply.text)
    # A speculative completion alongside a typed call must never become Turn's
    # partial answer on Skip, denial, or a failed continuation. Keep independent
    # sentences and the original typed calls, still subject to full review.
    parts = re.split(r"(?:(?<=[.!?])|(?<=[.!?]\*\*)|(?<=[.!?]`))(?=\s)", reply.text)
    kept = []
    for part in parts:
        lines = []
        for line in part.splitlines(keepends=True):
            if any(_claims_effect(form) for form in _discussion_forms(line)):
                continue
            lines.append(line)
        # A soft line break can split a single claim across two phrases.
        sentence = "".join(lines)
        if len(lines) > 1 and any(
            _claims_effect(form) for form in _discussion_forms(sentence)
        ):
            continue
        kept.append(sentence)
    text = "".join(kept).strip()
    if text != reply.text:
        # Removing a claim may have brought a tool name next to its arguments.
        _reject_protocol(text)
    if not text and not reply.calls:
        raise PilotError("invalid_response")
    return replace(reply, text=text)


class _Provider:
    """Charge the session for each handoff, including a failed continuation."""

    def __init__(self, provider, budget, stop, progress):
        self.provider = provider
        self.budget = budget
        self.stop = stop
        self.progress = progress
        self.error = ""

    @property
    def recipient(self):
        return self.provider.recipient

    def complete(self, request, stopped):
        # This is the entire synthetic envelope. A network adapter would have
        # to account at its own wire boundary and enforce stream limits there.
        wire = encode(
            {
                "instructions": request.instructions,
                "input": request.items,
                "tools": request.tools,
            }
        )
        try:
            with self.budget.reserve(stopped=self.stop) as slot:
                if stopped():
                    raise PilotError("cancelled")
                self.budget.dispatch(slot, wire)
        except BudgetError as exc:
            self.error = str(exc)
            raise
        if any(item.get("type") == "function_call_output" for item in request.items):
            self.progress.set()
        reply = self.provider.complete(request, stopped)
        if stopped():
            # Turn.check distinguishes expiry of the active timer from withdrawal.
            return Reply()
        # Only complete, typed events can reach Turn. Leave the exact call,
        # identity, order and canonical replay checks to Turn and ClientBroker.
        if (
            type(reply) is not Reply
            or type(reply.text) is not str
            or len(reply.text.encode()) > 32768
            or type(reply.calls) is not tuple
            or type(reply.replay) is not tuple
            or len(reply.replay) != len(reply.calls)
            or len(reply.calls) > 6
            or any(
                type(c) is not Call
                or type(c.call_id) is not str
                or type(c.name) is not str
                or type(c.arguments) is not dict
                or len(encode(c.arguments)) > 8192
                for c in reply.calls
            )
            or any(type(item) is not dict for item in reply.replay)
            or len(encode([reply.text, reply.replay, reply.usage])) > MAX_STREAM_BYTES
        ):
            raise PilotError("invalid_calls")
        return _discussion_only(reply)


def save_status(verified, unknown):
    messages = []
    if verified:
        messages.append(
            "Task save verified."
            if verified == 1
            else f"{verified} task saves verified."
        )
    if unknown:
        messages.append("Save unconfirmed. Check the target before trying again.")
    return " ".join(messages)


def _status(result, error):
    messages = []
    if saves := save_status(
        result.outcomes.count("verified"), "unknown" in result.outcomes
    ):
        messages.append(saves)
    for status, explanation in (
        ("denied", "Operation declined or outside this turn’s permissions."),
        ("duplicate", "Repeated operation skipped."),
        ("invalid", "Invalid operation skipped."),
        ("unavailable", "A source was unavailable."),
    ):
        if status in result.outcomes:
            messages.append(explanation)
    if error:
        messages.append(error)
    elif result.reason == "denied":
        if not {"denied", "duplicate", "invalid"}.intersection(result.outcomes):
            messages.append("This operation isn’t available for this turn.")
    elif result.reason == "disclosure_limit":
        messages.append("Sharing permission ended before the next step.")
    elif result.reason == "provider_failure":
        messages.append("The provider response was missing or unusable.")
    elif result.reason in ("context_limit", "evidence_limit"):
        messages.append("Input limit reached. Try a narrower request.")
    elif result.reason == "timeout":
        messages.append("Time limit reached.")
    elif result.status == "limited":
        messages.append("Turn limit reached.")
    elif result.status == "cancelled":
        messages.append("Turn cancelled.")
    elif result.status == "failed" and "unknown" not in result.outcomes:
        messages.append("Couldn’t complete this turn.")
    return " ".join(messages) or "Ready"


class DesktopTurn:
    """One worker. The controller owns delivery, playback, cancellation and review decisions."""

    def __init__(self, turn, budget):
        self.turn = turn
        self.budget = budget
        self.started = monotonic()
        self.progress = Event()
        self.review = None
        self.answer = None
        self.delivered = False
        self.outcomes = ()
        self._approved = 0
        self._broker = None
        self._current = None
        self._withdrawn = Event()

    def start(self, note, prepare):
        Thread(target=self._run, args=(note, prepare), daemon=True).start()

    def cancel(self):
        self.turn.stopped.set()
        broker = self._broker
        if broker:
            broker.revoke()
        if review := self.review:
            review.ready.set()
        self._current = self.answer = None
        # A stopped client cannot wait for an outstanding receipt. Report any
        # unresolved approval conservatively and never replay the write.
        verified = broker.writes if broker else self.outcomes.count("verified")
        return verified, self._approved > verified

    def can_play(self):
        """A speech worker can retire the answer but never interact with the renderer."""
        return not self.invalid() and not self.turn.stopped.is_set()

    def invalid(self):
        """Check again while waiting, at delivery and throughout local replay."""
        if self.turn.stopped.is_set():
            return "Turn cancelled."
        if self._withdrawn.is_set():
            return "Turn permission changed."
        if current := self._current:
            try:
                valid = current()
            except Exception:  # noqa: BLE001 - never display adapter diagnostics
                valid = False
            if not valid or self._withdrawn.is_set():
                # A transient withdrawal observed between UI ticks is final.
                self._withdrawn.set()
                return "Turn permission changed."
        if review := self.review:
            if monotonic() >= review.preview.expires:
                return "Review expired."
        elif not self.delivered and self.answer is None:
            broker = self._broker
            paused = broker.review_seconds if broker else 0
            if monotonic() - self.started - paused >= 30:
                return "Time limit reached."
        return ""

    def choose(self, review, choice):
        # Controller choices are bound to an individual preview. An earlier button,
        # transcript, nearby voice or another turn cannot approve this one.
        if review is self.review and not review.ready.is_set() and not self.invalid():
            if choice == "yes":
                self._approved += 1
            review.choice = choice
            review.ready.set()

    def _approve(self, preview):
        review = self.review = Review(preview)
        try:
            while not review.ready.wait(0.05):
                if self.invalid():
                    return Decision(preview.token, "cancel")
            return Decision(preview.token, review.choice)
        finally:
            self.review = None

    def _run(self, note, prepare):
        try:
            answer = self._execute(note, prepare)
        except Exception:  # noqa: BLE001 - contain even a malformed adapter or issuer
            answer = Answer("", "Couldn’t start or complete this turn.")
        finally:
            if broker := self._broker:
                broker.revoke()
            self._broker = None
        if not self.turn.stopped.is_set():
            self.answer = answer

    def _execute(self, note, prepare):
        if not isinstance(self.budget, ProviderBudget) or self.invalid():
            return Answer("", "No session allowance available.")
        binding = prepare(note, self.turn.stopped)
        if self.invalid():
            return Answer("", "Time limit reached.")
        if type(binding) is Clarification:
            return Answer(binding.question, "Choose an activity before continuing.")
        if type(binding) is not Binding:
            return Answer("", "No permission for this turn.")
        current, adapter, destination = (
            binding.current,
            binding.adapter,
            binding.provider,
        )
        grant = current()
        if (
            type(grant) is not ClientGrant
            or grant.scope.client != "desktop"
            or grant.scope.submission != self.turn.id
            or type(binding.context) is not Selection
            or binding.context.scope != grant.scope
            or binding.context.prompt_digest != grant.prompt_digest
            or binding.context.permission(
                reuse=grant.context.reuse if grant.context else "once"
            )
            != grant.context
        ):
            return Answer("", "No permission for this turn.")

        # Broker.revoke() runs on every exit. Keep only the live checks needed
        # for a queued answer, never the selected passages or provider replay.
        def authorised():
            return (
                current() is grant
                and adapter.active() == grant.scope
                and destination.recipient == grant.scope.recipient
                # A scope check can overlap withdrawal on the playback thread.
                and current() is grant
                and destination.recipient == grant.scope.recipient
                and monotonic() < grant.expires
            )

        self._current = authorised
        provider = _Provider(destination, self.budget, self.turn.stopped, self.progress)

        def pinned():
            if not self.turn.stopped.is_set() and current() is grant:
                return grant

        self._broker = ClientBroker(
            adapter, pinned, provider=provider, review=self._approve, clock=monotonic
        )
        turn = Turn(
            note.text,
            provider,
            self._broker,
            today=date.today(),
            context=binding.context,
            cancelled=self.turn.stopped.is_set,
            clock=monotonic,
        )
        # Include setup time, even when the issuer blocked before the first send.
        turn.start = self.started
        result = turn.run()
        self.outcomes = result.outcomes
        return Answer(result.answer, _status(result, provider.error))
