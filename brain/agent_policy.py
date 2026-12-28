"""Application authority for the opt-in v4 trial. No provider or device imports."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from time import monotonic
from typing import Annotated
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .agent_types import Call, PilotError
from .capabilities import CAPABILITIES, MEMORY, TEACHING


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Search(Arguments):
    query: Annotated[str, Field(min_length=1, max_length=180)]


class Read(Arguments):
    ref: Annotated[str, Field(min_length=1, max_length=128)]


class Recent(Arguments):
    limit: Annotated[int, Field(ge=1, le=5)]


class Processes(Arguments):
    limit: Annotated[int, Field(ge=1, le=8)]


class Record(Arguments):
    title: Annotated[str, Field(min_length=1, max_length=120)]
    body: Annotated[str, Field(min_length=1, max_length=1000)]
    due: Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$")]


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    inputs: type[Arguments]
    source: str
    operation: str | None = None
    review: bool = False
    version: int = 1

    def schema(self):
        parameters = self.inputs.model_json_schema()
        parameters.setdefault("required", [])
        return {
            "type": "function",
            "name": self.name,
            "description": self.description,
            "parameters": parameters,
            "strict": True,
        }


# Only explicitly reviewed projections are visible. Never auto-export a service.
TOOLS = {
    tool.name: tool
    for tool in (
        Tool(
            "search",
            "Search shared notes and project ideas by a short keyword or phrase.",
            Search,
            "notes",
            "recall",
        ),
        Tool(
            "read",
            "Open one note using a reference returned by search or recent.",
            Read,
            "notes",
            "read_memory",
        ),
        Tool(
            "recent",
            "Find recent shared learning and personal notes, with dates and excerpts.",
            Recent,
            "notes",
            "recent_activities",
        ),
        Tool(
            "processes",
            "Inspect current system memory and largest process working sets in bytes.",
            Processes,
            "system",
        ),
        Tool(
            "installed",
            "List installed game titles. Installation alone cannot establish session length.",
            Arguments,
            "library",
        ),
        Tool(
            "save_record",
            "Propose a new assistant-authored task with full content and a YYYY-MM-DD due date, only on an explicit request to save or schedule. Requires separate approval.",
            Record,
            "tasks",
            "capture_memory",
            True,
        ),
    )
}

# No authority can be inferred from being in this inventory.
MCP_SCOPE = {
    "evidence": {
        "recall",
        "read_memory",
        "recent_activities",
        "read_note",
        "search_vault",
    },
    "view requiring review": {
        "get_learner_context",
        "get_study_agenda",
        "get_briefing",
        "suggest_experiment",
        "suggest_connections",
    },
    "change": {
        "capture_memory",
        "revise_memory",
        "weekly_action",
        "update_question",
        "start_learning",
        "record_feedback",
        "upsert_concept",
        "upsert_source",
        "record_review",
        "log_session",
    },
    "maintenance": {"reindex_vault", "reindex_memories"},
    "handoff only": {"return_study_answer"},
}


def inventory():
    """Join the existing registry to reviewed standalone projections by service ID."""
    names = set(CAPABILITIES) | set(MEMORY) | set(TEACHING) | {"return_study_answer"}
    for name in sorted(names):
        yield {
            "id": name,
            "application": CAPABILITIES.get(name),
            "mcp": next((k for k, v in MCP_SCOPE.items() if name in v), None),
            "projections": tuple(t for t in TOOLS.values() if t.operation == name),
        }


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
        return tuple(t.schema() for t in TOOLS.values() if self.allows(t))

    def help(self, full=False):
        return [
            (t.name, t.description if self.allows(t) else "Unavailable for this turn")
            for t in TOOLS.values()
            if full or self.allows(t)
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
