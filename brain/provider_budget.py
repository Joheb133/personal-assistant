"""Local limits for one client session or explicitly bounded inference trial."""

import json
import os
from threading import Event, Lock

from .usage import Usage

DEFAULT_MAX_REQUESTS = 100
MAX_INPUT_BYTES = 32 * 1024
MAX_EVIDENCE_CHARS = 6000
MAX_FRAME_BYTES = 1_500_000
MAX_STREAM_BYTES = 512 * 1024


class BudgetError(ValueError):
    """Only these fixed explanations may cross the client boundary."""

    def __init__(self, code):
        self.code = code
        super().__init__(
            {
                "request_limit": "Model request limit reached. Local save and recall are still available.",
                "pair_limit": "Two model requests would exceed the request limit. Neither was sent.",
                "context_limit": "Model context limit reached. Try a shorter question or less evidence.",
                "image_limit": "Frame too large. Choose a smaller frame or detach it.",
                "spend_limit": "ChatGPT plan charges cannot be capped here. No model request sent.",
                "invalid_limit": "Invalid model limits. Check the launch settings.",
                "invalid_history": "Only text from recent discussion can be reused.",
                "stream_limit": "Model response limit reached. Try a narrower question.",
            }[code]
        )


def encode(body):
    return json.dumps(
        body, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode()


def _limit(name, ceiling):
    raw = os.getenv(name)
    if raw is None:
        return ceiling
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 10:
        raise BudgetError("invalid_limit")
    return min(ceiling, int(raw))


def local_limit_environment():
    """Forward only bounded local limits into a disposable child process."""
    limits = {}
    for name, ceiling in (
        ("AI_TEACHER_MAX_REQUESTS", DEFAULT_MAX_REQUESTS),
        ("AI_TEACHER_MAX_INPUT_BYTES", MAX_INPUT_BYTES),
    ):
        if name in os.environ:
            try:
                limits[name] = str(_limit(name, ceiling))
            except BudgetError:
                # Preserve the refusal without copying arbitrary parent data.
                limits[name] = "invalid"
    return limits


class Reservation:
    """A single use. Leaving before dispatch returns the slot to its owner."""

    def __init__(self, budget, stopped: Event | None):
        self._budget = budget
        self._stopped = stopped

    @property
    def cancelled(self):
        return self._stopped is not None and self._stopped.is_set()

    def release(self):
        with self._budget._lock:
            self._budget._pending.discard(self)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.release()


class ProviderBudget:
    """One allowance across all branches, including outstanding reservations.

    Counts are independent of provider usage reports. Never hold a lock over
    credentials, model checks, a public lookup, or the inference stream.
    """

    def __init__(
        self, *, plan, max_requests=DEFAULT_MAX_REQUESTS, max_spend_cents=None
    ):
        if type(plan) is not bool or type(max_requests) is not int or max_requests < 0:
            raise BudgetError("invalid_limit")
        # A local generation incurs no provider charge. Plan credits and any
        # charges are managed by the provider, even when it reports token use.
        self.plan = plan
        self._lock = Lock()
        self._pending = set()
        self._requests = 0
        self._input_bytes = 0
        self._error = None
        try:
            self._limit = _limit("AI_TEACHER_MAX_REQUESTS", max_requests)
            self._context = _limit("AI_TEACHER_MAX_INPUT_BYTES", MAX_INPUT_BYTES)
            if plan and (
                max_spend_cents is not None
                or "AI_TEACHER_MAX_SPEND_CENTS" in os.environ
            ):
                self._error = "spend_limit"
        except BudgetError as exc:
            # Keep launching the client for local actions, even with bad limits.
            self._limit = self._context = 0
            self._error = exc.code
        self.usage = Usage(self._limit)

    @property
    def known_charge_cents(self):
        return None if self.plan else 0

    @property
    def requests(self):
        with self._lock:
            return self._requests

    @property
    def remaining(self):
        with self._lock:
            return self._remaining()

    def _remaining(self):
        if self._error or not self._context:
            return 0
        # A cancelled turn may still be blocked in a token or local model
        # check. Reclaim its unsent slot before admitting its replacement.
        for slot in tuple(self._pending):
            if slot.cancelled:
                self._pending.remove(slot)
        return self._limit - self._requests - len(self._pending)

    @property
    def input_bytes(self):
        with self._lock:
            return self._input_bytes

    def _check(self, count):
        if type(count) is not int or count < 1:
            raise BudgetError("invalid_limit")
        if self._error:
            raise BudgetError(self._error)
        if not self._context:
            raise BudgetError("context_limit")
        if count > self._remaining():
            raise BudgetError("pair_limit" if count == 2 else "request_limit")

    def check_available(self, count=1):
        with self._lock:
            self._check(count)

    def reserve(self, *, stopped=None):
        return self.reserve_many(1, stopped=stopped)[0]

    def reserve_preload(self, *, stopped=None):
        """Speculative local loads must leave room for a foreground answer."""
        with self._lock:
            if self.plan or self._remaining() < 2:
                return None
            slot = Reservation(self, stopped)
            self._pending.add(slot)
            return slot

    def reserve_many(self, count, *, stopped=None):
        with self._lock:
            self._check(count)
            slots = tuple(Reservation(self, stopped) for _ in range(count))
            self._pending.update(slots)
            return slots

    def check_context(self, wire, image=None):
        # Count the complete UTF-8 envelope, excluding only the base64 data
        # of the one explicitly supplied frame. Its metadata still counts.
        size = len(image) if image else 0
        if size > MAX_FRAME_BYTES:
            raise BudgetError("image_limit")
        remaining = self._context - (len(wire) - 4 * ((size + 2) // 3))
        if remaining < 0:
            raise BudgetError("context_limit")
        return remaining

    def history(self, turns, body, image):
        """Fit optional text into the remaining envelope, newest first."""
        remaining = self.check_context(encode(body), image)
        selected = []
        for item in reversed(tuple(turns)[-6:]):
            if item["role"] not in ("user", "assistant"):
                continue
            if not isinstance(item["content"], str):
                raise BudgetError("invalid_history")
            turn = {"role": item["role"], "content": item["content"]}
            remaining -= len(encode(turn)) + 1  # comma in the nonempty list
            if remaining < 0:
                break
            selected.append(turn)
        return list(reversed(selected))

    def dispatch(self, slot, wire, image=None):
        """Commit just before sending. Failures after this point still count."""
        self.check_context(wire, image)
        with self._lock:
            if slot not in self._pending or slot.cancelled:
                raise BudgetError("request_limit")
            self._pending.remove(slot)
            self._requests += 1
            self._input_bytes += len(wire)
