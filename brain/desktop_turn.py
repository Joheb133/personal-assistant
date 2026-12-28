"""One explicitly composed desktop discussion. No default provider or tool access."""

from collections.abc import Callable
from dataclasses import dataclass, field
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
from .provider_budget import MAX_STREAM_BYTES, BudgetError, ProviderBudget, encode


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
        # Even a verified write doesn't authorise model-generated status for
        # this client. Only the application reports the observed outcomes.
        _discussion(reply.text, False)
        return reply


def _status(result, error):
    messages = []
    for status, explanation in (
        ("verified", "Task save verified."),
        ("unknown", "Save unconfirmed. Check the target before trying again."),
        ("denied", "Operation declined or outside this turn’s permissions."),
        ("duplicate", "Repeated operation skipped."),
        ("invalid", "Invalid operation skipped."),
        ("unavailable", "A source was unavailable."),
    ):
        if status in result.outcomes:
            messages.append(explanation)
    if error:
        messages.append(error)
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
    """One worker. Tk owns delivery, playback, cancellation and review decisions."""

    def __init__(self, turn, budget):
        self.turn = turn
        self.budget = budget
        self.started = monotonic()
        self.progress = Event()
        self.review = None
        self.answer = None
        self.delivered = False
        self._broker = None
        self._current = None

    def start(self, note, prepare):
        Thread(target=self._run, args=(note, prepare), daemon=True).start()

    def cancel(self):
        self.turn.stopped.set()
        if broker := self._broker:
            broker.revoke()
        if review := self.review:
            review.ready.set()
        self._current = self.answer = None

    def invalid(self):
        """Check again while waiting, at delivery and throughout local replay."""
        if self.turn.stopped.is_set():
            return "Turn cancelled."
        if self._current:
            try:
                if not self._current():
                    return "Turn permission changed."
            except Exception:  # noqa: BLE001 - never display adapter diagnostics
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
        # Tk callbacks are bound to an individual preview. An earlier button,
        # transcript, nearby voice or another turn cannot approve this one.
        if review is self.review and not review.ready.is_set() and not self.invalid():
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
        if type(binding) is Clarification:
            return Answer(binding.question, "Choose an activity before continuing.")
        if type(binding) is not Binding or self.invalid():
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
        ):
            return Answer("", "No permission for this turn.")

        # Broker.revoke() runs on every exit. Keep only the live checks needed
        # for a queued answer, never the selected passages or provider replay.
        def authorised():
            return (
                current() is grant
                and adapter.active() == grant.scope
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
        return Answer(result.answer, _status(result, provider.error))
