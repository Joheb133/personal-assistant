"""Typed contracts for routes in the capability inventory. No runtime grants."""

from collections.abc import Callable
from dataclasses import dataclass, field
from inspect import Parameter, getdoc, signature
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, create_model

Status = Literal["done", "pending", "unavailable", "failed", "cancelled", "submitted"]
Kind = Literal[
    "note",
    "idea",
    "project",
    "interest",
    "resource",
    "problem",
    "quote",
    "media",
    "discussion",
    "question",
    "goal",
    "task",
    "decision",
    "preference",
    "progress",
    "next_action",
    "blocker",
]


@dataclass(frozen=True)
class Result:
    name: str
    status: Status
    text: str
    data: dict = field(default_factory=dict)


@dataclass(frozen=True, kw_only=True)
class Operation:
    name: str
    owner: str
    clients: tuple[str, ...]
    purpose: str
    inputs: type[BaseModel]
    result: object  # Return annotation, including list[dict] and optional results.
    result_fields: tuple[str, ...]
    scope: str
    effect: str
    approval: str
    cancel: str
    verify: str
    version: int = 1

    @property
    def id(self):
        # A service and a button can have the same name but different arguments,
        # outputs and authority. Version their contracts independently.
        return f"{self.owner}.{self.name}.v{self.version}"


@dataclass(frozen=True, kw_only=True)
class Observation(Operation):
    """Standalone read with its own field rules and broker-side validation."""

    accepts: Callable[[frozenset[str]], bool]
    project: Callable[[dict, dict, frozenset[str]], dict]


@dataclass(frozen=True, kw_only=True)
class Capability(Operation):
    example: str
    needs: tuple[str, ...]
    brief: bool = False
    manual: bool = False
    proposal: str = ""  # Only the existing desktop text review protocol.
    study_example: str = ""
    disclose_effect: bool = False


def action(
    name,
    purpose,
    example,
    scope,
    effect,
    verify,
    *,
    fields="",
    clients=("desktop", "study"),
    needs=(),
    brief=False,
    approval="direct request",
    cancel="before execution",
    proposal="",
    disclose_effect=False,
    **inputs,
):
    """Only these strict schemas can be called via Dispatcher.execute."""
    return Capability(
        owner="dispatcher",
        name=name,
        clients=clients,
        purpose=purpose,
        example=example,
        inputs=create_model(
            name, __config__=ConfigDict(extra="forbid", strict=True), **inputs
        ),
        result=Result,
        result_fields=(
            "name",
            "status",
            "text",
            "data",
            *("data." + k for k in fields.split()),
        ),
        scope=scope,
        effect=effect,
        verify=verify,
        approval=approval + (", confirm model proposals" if proposal else ""),
        cancel=cancel + (" or decline the preview" if proposal else ""),
        needs=needs,
        brief=brief,
        proposal=proposal,
        disclose_effect=disclose_effect,
    )


def control(
    name,
    purpose,
    example,
    scope,
    effect,
    verify,
    *,
    fields,
    clients=("desktop", "study"),
    needs=(),
    brief=False,
    manual=False,
    study_example="",
    disclose_effect=False,
    approval="direct request",
    cancel="before execution",
    **inputs,
):
    """Typed user inputs and observable results for controls owned by a client.

    These describe the operation, not transport envelopes or arbitrary UI events.
    Registering one cannot create a new command, proposal or model tool.
    """
    return Capability(
        owner="client",
        name=name,
        clients=clients,
        purpose=purpose,
        example=example,
        inputs=create_model(name, **{k: (v, ...) for k, v in inputs.items()}),
        result=create_model(
            name + "_result", **{k: (v, ...) for k, v in fields.items()}
        ),
        result_fields=tuple(fields),
        scope=scope,
        effect=effect,
        verify=verify,
        approval=approval,
        cancel=cancel,
        needs=needs,
        brief=brief,
        manual=manual,
        study_example=study_example,
        disclose_effect=disclose_effect,
    )


@dataclass(frozen=True, kw_only=True)
class Service(Operation):
    function: Callable
    category: Literal[
        "evidence", "view requiring review", "change", "maintenance", "handoff only"
    ]

    def bind(self, teaching, memory):
        if self.owner == "handoff":
            return self.function
        return getattr({"teaching": teaching, "memory": memory}[self.owner], self.name)


def service(
    owner: Literal["teaching", "memory", "handoff"],
    function,
    category,
    scope,
    effect,
    fields,
    verify,
    *,
    approval="MCP client request",
):
    """Read the real method signature. FastMCP still registers the method itself."""
    sig = signature(function)
    inputs = {
        key: (p.annotation, ... if p.default is Parameter.empty else p.default)
        for key, p in sig.parameters.items()
        if key != "self"
    }
    # Even evidence lookups can perform housekeeping in their service transaction.
    maintenance = {
        "teaching": " May recover reviews and sync the teaching index.",
        "memory": " May refresh the index and remove stale generated experiments.",
        "handoff": "",
    }
    return Service(
        owner=owner,
        name=function.__name__,
        clients=("mcp", "handoff") if owner == "handoff" else ("mcp",),
        function=function,
        category=category,
        purpose=getdoc(function),
        inputs=create_model(function.__name__, **inputs),
        result=sig.return_annotation,
        result_fields=tuple(fields.split()),
        scope=scope,
        effect=effect + maintenance[owner],
        approval=approval,
        verify=verify,
        cancel="before invocation, no rollback after submission",
    )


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


@dataclass(frozen=True, kw_only=True)
class Tool(Operation):
    """A pilot schema that can also have a narrower standalone description."""

    source: str
    operation: str | None = None
    review: bool = False
    standalone_purpose: str = ""

    @property
    def description(self):
        return self.purpose

    def describe(self, *, standalone=False):
        if standalone and self.standalone_purpose:
            return self.standalone_purpose
        return self.description

    def schema(self, *, standalone=False):
        parameters = self.inputs.model_json_schema()
        parameters.setdefault("required", [])
        return {
            "type": "function",
            "name": self.name,
            "description": self.describe(standalone=standalone),
            "parameters": parameters,
            "strict": True,
        }


def pilot(
    name,
    purpose,
    inputs,
    source,
    fields,
    verify,
    *,
    operation=None,
    review=False,
    standalone_purpose="",
):
    return Tool(
        owner="pilot",
        name=name,
        clients=("pilot",),
        purpose=purpose,
        inputs=inputs,
        source=source,
        operation=operation,
        review=review,
        standalone_purpose=standalone_purpose,
        result=dict,
        result_fields=tuple(fields.split()),
        scope=f"disposable {source} for this task and recipient",
        effect="write an attributed fixture task and receipt"
        if review
        else "read fixture evidence",
        approval="retain, act, disclose and confirm this preview"
        if review
        else "observe and disclose this source",
        cancel="revoke the turn, withhold late results",
        verify=verify,
    )
