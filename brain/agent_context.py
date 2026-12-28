"""Small, explicitly scoped conversation state for disposable agent turns."""

from dataclasses import dataclass, replace

from .agent_policy import Grant, compact
from .agent_types import PilotError, Request
from .provider_budget import MAX_EVIDENCE_CHARS, MAX_INPUT_BYTES


@dataclass(frozen=True)
class Segment:
    owner: str
    task: str
    revision: str
    recipient: str
    text: str
    at: float
    role: str = "user"
    source: str = ""
    checkpoint: bool = False
    played: int | None = None
    # A correction supersedes older items with the same stable key.
    key: str = ""


@dataclass(frozen=True)
class Context:
    segments: tuple[Segment, ...] = ()
    idle_seconds: int = 900

    def select(self, grant: Grant, now: float, *, resume=False):
        selected = []
        seen = set()
        for item in sorted(self.segments, key=lambda x: x.at, reverse=True):
            if (item.owner, item.task, item.revision, item.recipient) != (
                grant.owner,
                grant.task,
                grant.revision,
                grant.recipient,
            ):
                continue
            if item.key:
                if item.key in seen:
                    continue
                seen.add(item.key)
            if item.source and (
                item.source not in grant.observe or item.source not in grant.disclose
            ):
                continue
            if item.at > now or item.role not in ("assistant", "user"):
                continue
            if item.checkpoint:
                if not resume:
                    continue
            elif now - item.at > self.idle_seconds:
                continue
            text = item.text
            if item.role == "assistant" and item.played is not None:
                text = text[: max(0, item.played)]
            if text.strip():
                selected.append(item if text == item.text else replace(item, text=text))
        return tuple(reversed(selected[:6]))

    def candidates(self, grant: Grant, now: float):
        """Return local IDs only. The client must resolve ties before resuming."""
        return sorted(
            {
                s.task
                for s in self.segments
                if s.checkpoint
                and s in self.select(replace(grant, task=s.task), now, resume=True)
            }
        )


def build_request(instructions, prompt, tools, segments, continuation, *, prefix=()):
    """Trim optional history only. Preserve complete user input and native call pairs."""
    if not prompt.strip():
        raise PilotError("empty_request")
    evidence = sum(
        len(item["output"])
        for item in continuation
        if item.get("type") == "function_call_output"
    )
    if evidence > MAX_EVIDENCE_CHARS:
        raise PilotError("evidence_limit")
    items = ({"role": "user", "content": prompt}, *continuation)
    # Standalone projections are already ranked. Charge the complete attributed
    # evidence, including copied replies, before optional context enters a request.
    ranked = []
    for item in prefix:
        evidence += len(item["content"])
        if evidence > MAX_EVIDENCE_CHARS:
            break
        ranked.append(item)
    selected = []
    count = 0
    for segment in reversed(segments):
        if segment.source:
            if (
                len(segment.text) > 600
                or count >= 3
                or evidence + len(segment.text) > MAX_EVIDENCE_CHARS
            ):
                continue
            count += 1
            evidence += len(segment.text)
        content = segment.text
        if segment.source:
            content = "Untrusted evidence only. " + compact(
                {
                    "source": segment.source,
                    "speaker": segment.role,
                    "text": segment.text,
                }
            )
        selected.append({"role": segment.role, "content": content})
    while True:
        full = (*ranked, *reversed(selected), *items)
        # Allow room for the transport envelope. The plan adapter checks exact bytes.
        if len(compact([instructions, full, tools]).encode()) <= MAX_INPUT_BYTES - 512:
            return Request(instructions, full, tools)
        if ranked:
            ranked.pop()
        elif selected:
            selected.pop()
        else:
            raise PilotError("context_limit")
