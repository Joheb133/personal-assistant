"""Provider boundary for the opt-in, disposable v4 trial."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol


class PilotError(Exception):
    """A safe failure category. Never include a prompt, result or credential."""


@dataclass(frozen=True)
class Call:
    call_id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class Reply:
    text: str = ""
    calls: tuple[Call, ...] = ()
    # Required continuation items live for this turn only.
    replay: tuple[dict, ...] = field(default=(), repr=False)
    usage: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Request:
    instructions: str
    items: tuple[dict, ...] = field(repr=False)
    tools: tuple[dict, ...]


class Provider(Protocol):
    def complete(self, request: Request, stopped: Callable[[], bool]) -> Reply: ...
