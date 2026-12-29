"""One explicitly composed desktop discussion. No default provider or tool access."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date
from itertools import chain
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


_LINK = re.compile(r"\[([^\[\]]*)\]\((\s*+)")
_ANGLE = re.compile(r"<(?:\\.|[^\\<>\r\n])*+>")
_CLOSE = re.compile(
    r"""(?:\s++(?:"(?:\\.|[^"\\])*+"|'(?:\\.|[^'\\])*+'|\((?:\\.|[^()\\])*+\)))?\s*+\)"""
)


def _destination_ends(text):
    """Index the first space or unmatched close after each bare destination."""
    # Work backwards so even thousands of unfinished links share one scan.
    # A balanced group jumps straight to the suffix after its closing bracket.
    size = len(text)
    ends = [size] * (size + 2)
    for i in reversed(range(size)):
        char = text[i]
        if char == ")" or char.isspace():
            ends[i] = i
        elif char == "\\":
            ends[i] = ends[i + 2]
        elif char == "(":
            close = ends[i + 1]
            if close < size and text[close] == ")":
                ends[i] = ends[close + 1]
        else:
            ends[i] = ends[i + 1]
    return ends


def _links(text):
    """Locate complete inline links without consuming adjacent arguments."""
    if "](" not in text:
        return
    ends = _destination_ends(text)
    pos = 0
    while link := _LINK.search(text, pos):
        dest = link.end()
        # A title can also follow an empty destination.
        close = _CLOSE.match(text, link.start(2)) if link[2] else None
        if not close:
            angle = _ANGLE.match(text, dest)
            close = _CLOSE.match(text, angle.end() if angle else ends[dest])
        if close:
            yield link.start(), close.end(), link[1]
        pos = close.end() if close else dest


def _link_labels(text):
    pieces = []
    attached = []
    start = 0
    for left, right, label in _links(text):
        if left and (text[left - 1].isalnum() or text[left - 1] == "_"):
            attached.append(len(pieces) + 1)
        pieces.extend((text[start:left], label))
        start = right
    pieces.append(text[start:])
    yield "".join(pieces)
    # Also check a label as a separate word. A malformed prefix can run
    # directly into "[search]" and hide its word boundary after formatting.
    if attached:
        for index in attached:
            pieces[index] = " " + pieces[index]
        yield "".join(pieces)


def _discussion_forms(text):
    """Validate original, formatted and spoken prose without changing delivery."""
    yield text
    # Speech deliberately hides URLs through whitespace, even past a link's
    # closing parenthesis. Check visible text independently of that redaction.
    for visible in _link_labels(text):
        visible = visible.replace("**", "").replace("`", "")
        visible = " ".join(visible.lstrip(" #*").split())
        if visible != text:
            yield visible
    spoken = spoken_text(text.strip())
    if spoken != text and spoken != visible:
        yield spoken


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


_SENTENCE = re.compile(r"(?:(?<=[.!?])|(?<=[.!?]\*\*)|(?<=[.!?]`))(?=\s)")


def _sentences(text, *, require_spoken_break=False):
    # Punctuation inside a destination or title isn't a break in the answer.
    start = pos = previous = 0
    for left, right, _ in chain(_links(text), [(len(text), len(text), "")]):
        for boundary in _SENTENCE.finditer(text, pos, left):
            # URL redaction can also swallow a break. Check each fragment
            # once, even when many consecutive breaks disappear in speech.
            end = boundary.start()
            if require_spoken_break:
                fragment = text[previous:end]
                previous = end
                if not spoken_text(fragment).endswith((".", "!", "?")):
                    continue
            yield text[start:end]
            start = end
        pos = right
    yield text[start:]


def _discussion_only(reply):
    """Keep protocol out of prose and reserve effect reports for local receipts."""
    if any(_PROTOCOL.search(form) for form in _discussion_forms(reply.text)):
        raise PilotError("protocol_text")
    # A speculative completion alongside a typed call must never become Turn's
    # partial answer on Skip, denial, or a failed continuation. Keep independent
    # sentences and the original typed calls, still subject to full review.
    lines = []
    for part in _sentences(reply.text):
        for line in part.splitlines(keepends=True):
            if any(_claims_effect(form) for form in _discussion_forms(line)):
                continue
            lines.append(line)
    # A removed line may have contained the sentence boundary. Repartition
    # once after all line removals so claims across new soft breaks stay out.
    text = "".join(
        sentence
        for sentence in _sentences("".join(lines), require_spoken_break=True)
        if not any(_claims_effect(form) for form in _discussion_forms(sentence))
    ).strip()
    # Check the final joins too. If formatting still forms a claim, keep
    # only the typed proposals rather than repeatedly rewriting the answer.
    for form in _discussion_forms(text):
        if _PROTOCOL.search(form):
            raise PilotError("protocol_text")
        if any(_claims_effect(part) for part in _SENTENCE.split(form)):
            text = ""
            break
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
