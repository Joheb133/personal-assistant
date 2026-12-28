"""Application authority for the opt-in v4 trial. No provider or device imports."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from time import monotonic
from uuid import uuid4

from pydantic import ValidationError

from .agent_types import Call, PilotError
from .inventory import MCP_SCOPE, TOOLS, choices, inventory

__all__ = [
    "MCP_SCOPE",
    "TOOLS",
    "Broker",
    "Decision",
    "Grant",
    "Outcome",
    "Preview",
    "compact",
    "inventory",
]


def compact(data):
    return json.dumps(
        data, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
    )


@dataclass(frozen=True)
class Grant:
    owner: str
    recipient: str
    task: str
    revision: str
    observe: frozenset[str] = frozenset()
    disclose: frozenset[str] = frozenset()
    retain: bool = False
    act: bool = False
    expires: float = 0.0
    client: str = "pilot"


@dataclass(frozen=True)
class Preview:
    tool: str
    title: str
    body: str
    due: str
    recipient: str
    revision: str
    token: str
    expires: float


@dataclass(frozen=True)
class Decision:
    token: str
    choice: str


@dataclass(frozen=True)
class Outcome:
    status: str
    result: dict


class Broker:
    """One submitted turn, bound to an immutable scope and a trusted source handle."""

    def __init__(
        self,
        sources,
        current: Callable[[], Grant | None],
        *,
        review=None,
        clock=monotonic,
        turn_id=None,
    ):
        self._sources = sources
        self.current = current
        self.grant = current()
        self.review = review
        self.clock = clock
        self.turn_id = turn_id or uuid4().hex
        self._seen = set()
        self._refs = set()
        self._revoked = False
        self.reads = []
        self.decisions = 0
        self.writes = 0
        self.review_seconds = 0.0

    def valid(self):
        g = self.grant
        if self._revoked or not g or g.client != "pilot":
            return False
        if (
            self.current() != g
            or self.clock() >= g.expires
            or not self._sources.valid()
        ):
            self.revoke()
            return False
        return True

    def revoke(self):
        self._revoked = True
        self._refs.clear()

    def allows(self, tool, *, local=False):
        g = self.grant
        if not self.valid():
            return False
        if tool.review:
            return (
                not local
                and g.retain
                and g.act
                and self.review is not None
                and tool.source in g.disclose
            )
        return tool.source in g.observe and (local or tool.source in g.disclose)

    def catalogue(self):
        return tuple(t.schema() for t, _ in choices("pilot", self._reason))

    def _reason(self, tool):
        return "" if self.allows(tool) else "Unavailable for this turn"

    def help(self, full=False):
        return [
            (t.name, reason or t.description)
            for t, reason in choices("pilot", self._reason, full=full)
        ]

    def _approve(self, args, stopped):
        start = self.clock()
        preview = Preview(
            "save_record",
            **args,
            recipient=self.grant.recipient,
            revision=self.grant.revision,
            token=uuid4().hex,
            expires=min(start + 60, self.grant.expires),
        )
        self.decisions += 1
        try:
            decision = self.review(preview)
        finally:
            self.review_seconds += min(60, self.clock() - start)
        if stopped() or not self.valid() or self.clock() >= preview.expires:
            raise PilotError("cancelled")
        if not isinstance(decision, Decision) or decision.token != preview.token:
            return False
        if decision.choice == "cancel":
            self.revoke()
            raise PilotError("cancelled")
        return decision.choice == "yes"

    def dispatch(self, call: Call, stopped, *, local=False):
        tool = TOOLS.get(call.name)
        if stopped():
            raise PilotError("cancelled")
        if not tool or not self.allows(tool, local=local):
            return Outcome("denied", {})
        try:
            args = tool.inputs.model_validate(call.arguments).model_dump()
            if tool.review:
                date.fromisoformat(args["due"])
        except (ValidationError, ValueError):
            return Outcome("invalid", {})
        if tool.name == "read" and args["ref"] not in self._refs:
            return Outcome("denied", {})
        # Include the target revision and original turn, never a provider-chosen retry ID.
        key = sha256(
            compact(
                [
                    self.turn_id,
                    self.grant.owner,
                    self.grant.task,
                    self.grant.revision,
                    tool.name,
                    tool.version,
                    args,
                ]
            ).encode()
        ).hexdigest()
        if key in self._seen:
            return Outcome("duplicate", {})
        self._seen.add(key)
        if tool.review:
            if not self._approve(args, stopped):
                return Outcome("denied", {})
            args["operation_id"] = key
        if stopped() or not self.allows(tool, local=local):
            raise PilotError("cancelled")
        if not tool.review:
            self.reads.append(tool.name)
        try:
            data = self._sources.invoke(tool.name, args)
        except (OSError, ValueError, RuntimeError):
            return Outcome("unknown" if tool.review else "unavailable", {})
        if stopped() or not self.allows(tool, local=local):
            raise PilotError("cancelled")
        if tool.review:
            if (
                data.get("status") != "verified"
                or not data.get("ref")
                or data.get("due") != args["due"]
            ):
                return Outcome("unknown", {})
            self.writes += 1
        if not local and tool.name in ("recent", "search"):
            self._refs.update(
                row["ref"] for row in data.get("results", ()) if "ref" in row
            )
        return Outcome("verified" if tool.review else "ok", data)
