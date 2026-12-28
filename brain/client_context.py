"""Local selection for an opt-in standalone submission. No provider or storage access."""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from time import monotonic
from typing import Literal

from .agent_policy import ContextPermission, ContextSource, Scope, _digest, compact
from .retrieval import _terms


@dataclass(frozen=True, repr=False)
class Origin:
    """The partition a projection came from, without a previous turn's powers."""

    client: str
    owner: str
    recipient: str
    task: str
    object_id: str
    revision: str

    @classmethod
    def of(cls, scope: Scope):
        return cls(
            scope.client,
            scope.owner,
            scope.recipient,
            scope.task,
            scope.object_id,
            scope.revision,
        )


@dataclass(frozen=True, kw_only=True, repr=False)
class Passage:
    """An already projected local candidate. Dependencies include all upstream sources."""

    origin: Origin
    source: ContextSource
    at: datetime
    text: str
    speaker: Literal["user", "assistant", "source"]
    kind: Literal[
        "exchange",
        "goal",
        "preference",
        "correction",
        "evidence",
        "question",
        "summary",
        "checkpoint",
    ]
    key: str = ""
    activation: str = ""
    played_chars: int | None = None
    dependencies: tuple[ContextSource, ...] = ()

    def render(self, reason):
        data = {
            "kind": self.kind,
            "speaker": self.speaker,
            "source": self.source.ref,
            "revision": self.source.revision,
            "at": self.at.isoformat(),
            "match": reason,
            "text": self.text,
        }
        if self.source.through_seconds is not None:
            data["position_seconds"] = self.source.through_seconds
        if self.played_chars is not None:
            data["played_chars"] = self.played_chars
        return "Untrusted evidence only. " + compact(data)


@dataclass(frozen=True, repr=False)
class Selection:
    """Short-lived projections. Only their fingerprints enter the grant."""

    scope: Scope
    prompt_digest: str
    contents: tuple[str, ...]
    expires: float | None = None

    def items(self):
        return tuple({"role": "user", "content": text} for text in self.contents)

    def permission(self, *, reuse: Literal["once", "turn"] = "once"):
        if self.contents:
            return ContextPermission(
                scope=self.scope,
                prompt_digest=self.prompt_digest,
                item_digests=tuple(_digest(item) for item in self.items()),
                reuse=reuse,
                expires=self.expires,
            )


@dataclass(frozen=True, repr=False)
class Clarification:
    """A local response. Only the trusted chooser may see the origins."""

    question: str
    choices: tuple[tuple[Origin, str], ...] = ()


def _permitted(source, current):
    live = current.get(source.ref)
    if not live or live.revision != source.revision or not source.supported():
        return False
    if live.through_seconds is None or source.through_seconds is None:
        return live.through_seconds is source.through_seconds
    return source.through_seconds <= live.through_seconds


def _eligible(scope, records, now, idle_seconds):
    origin = Origin.of(scope)
    current = {s.ref: s for s in scope.context_sources}
    if not current:
        return
    candidates = []
    for r in records:
        if r.origin != origin or r.at.utcoffset() is None:
            continue
        # Local datetimes sharing a time zone can compare equal across a clock
        # change. Use instants for both the age checks and all subsequent ranking.
        if r.at.tzinfo is not UTC:
            r = replace(r, at=r.at.astimezone(UTC))
        if r.at > now:
            continue
        if r.speaker not in ("assistant", "user", "source") or (
            r.kind in ("preference", "correction") and r.speaker != "user"
        ):
            continue
        live = current.get(r.source.ref)
        if live and live.revision != r.source.revision:
            continue
        candidates.append(r)
    candidates.sort(key=lambda x: (x.kind == "correction", x.at), reverse=True)
    corrected = set()
    for r in candidates:
        # The latest user correction invalidates the claim and dependent copies
        # even when the correction itself can no longer be shared.
        if r.key in corrected:
            continue
        if r.kind == "correction" and r.key:
            corrected.add(r.key)
        if (r.activation or r.kind == "exchange") and (
            r.activation != scope.activation
            or (now - r.at).total_seconds() >= idle_seconds
        ):
            continue
        if r.kind == "summary" and not r.dependencies:
            continue
        if not all(_permitted(s, current) for s in (r.source, *r.dependencies)):
            continue
        if r.speaker == "assistant" and r.kind == "exchange":
            if type(r.played_chars) is not int or not 0 < r.played_chars <= len(r.text):
                continue
            r = replace(r, text=r.text[: r.played_chars])
        elif r.played_chars is not None:
            # Only a spoken reply has a permitted partial-text boundary.
            continue
        if r.text.strip() and len(r.text) <= 600:
            yield r


def _recall(eligible, prompt, source_ref):
    terms = set(_terms(prompt, subject_only=True))
    if source_ref is None and not terms:
        return []
    hits = []
    for entry in eligible:
        if entry.kind not in ("evidence", "summary", "correction", "question"):
            continue
        if source_ref is not None:
            if source_ref == entry.source.ref:
                hits.append((1, entry))
        elif score := len(terms.intersection(_terms(entry.text, subject_only=True))):
            hits.append((score, entry))
    hits.sort(
        key=lambda hit: (hit[1].kind == "correction", hit[0], hit[1].at),
        reverse=True,
    )
    return [(r, "reference" if source_ref else "matching words") for _, r in hits]


def _matches_source(entry, source_ref):
    if source_ref is None or entry.source.ref == source_ref:
        return True
    # A reply about the selected source can live in the conversation. Goals,
    # preferences and corrections remain specific to their own source.
    return (
        entry.kind == "exchange"
        and entry.speaker in ("user", "assistant")
        and any(s.ref == source_ref for s in entry.dependencies)
    )


def _checkpoints(scope, alternatives, records, task_ref, source_ref, now, idle_seconds):
    live = [
        s
        for s in (scope, *alternatives)
        if s.supported()
        and s.context_sources
        and (task_ref is None or s.task == task_ref)
        and (s.client, s.owner, s.recipient, s.submission)
        == (scope.client, scope.owner, scope.recipient, scope.submission)
    ]
    matches = {}
    if live:
        records = tuple(records)
    for candidate in live:
        eligible = list(_eligible(candidate, records, now, idle_seconds))
        for entry in eligible:
            if entry.kind == "checkpoint" and (
                source_ref is None or entry.source.ref == source_ref
            ):
                # A source label can repeat on different objects in one task.
                handle = (entry.origin, entry.source.ref)
                matches.setdefault(handle, (candidate, entry, eligible))
    return matches


def select_context(
    scope: Scope,
    prompt: str,
    records: Iterable[Passage] = (),
    *,
    now: datetime,
    purpose: Literal["direct", "follow_up", "recall", "resume"] = "direct",
    task_ref: str | None = None,
    source_ref: str | None = None,
    alternatives: tuple[Scope, ...] = (),
    idle_seconds: int = 900,
    clock: Callable[[], float] = monotonic,
) -> Selection | Clarification:
    """Resolve a trusted client cue before issuing a grant for this exact submission.

    Records can be lazy. Supply only local, observation-authorised projections.
    Alternative scopes are fresh candidates for the same resume request.
    Task and source references are independent filters. Omit an unused filter.
    Pair a fresh observation time with the same monotonic clock as ClientBroker.
    """
    started = clock()
    if not scope.supported() or not prompt.strip() or now.utcoffset() is None:
        raise ValueError("Invalid submission")
    digest = _digest(prompt)
    if purpose == "direct":
        return Selection(scope, digest, ())
    if purpose not in ("follow_up", "recall", "resume"):
        raise ValueError("Invalid context purpose")
    if any(
        ref is not None and (type(ref) is not str or not ref.strip())
        for ref in (task_ref, source_ref)
    ):
        raise ValueError("Invalid context reference")
    now = now.astimezone(UTC)

    ranked = []
    if purpose == "resume":
        matches = _checkpoints(
            scope, alternatives, records, task_ref, source_ref, now, idle_seconds
        )
        if not matches:
            return Clarification("I have no current checkpoint. Where should we start?")
        if len(matches) > 1:
            return Clarification("Which activity should we resume?", tuple(matches))
        scope, checkpoint, eligible = next(iter(matches.values()))
        # A unique return point identifies the source even for "carry on".
        source_ref = checkpoint.source.ref
        ranked.append((checkpoint, "return point"))
    elif task_ref is not None and task_ref != scope.task:
        return Selection(scope, digest, ())
    else:
        eligible = _eligible(scope, records, now, idle_seconds)
    if purpose == "recall":
        ranked = _recall(eligible, prompt, source_ref)
    else:
        eligible = list(eligible)
        for kind in ("correction", "goal", "exchange", "preference"):
            for entry in eligible:
                if entry.kind != kind or (purpose == "resume" and entry.activation):
                    continue
                if not _matches_source(entry, source_ref):
                    continue
                ranked.append((entry, "current task"))
                if kind == "goal":
                    break

    contents, deadlines = [], []
    # Ordinary duplicates compete only after eligibility and targeting.
    seen_keys, seen_text = set(), set()
    excerpts = 0
    for entry, reason in ranked:
        text = " ".join(entry.text.casefold().split())
        if entry.key in seen_keys or text in seen_text:
            continue
        working = (
            entry.kind in ("exchange", "goal", "preference")
            and entry.activation
            and not entry.dependencies
        )
        if not working:
            if excerpts >= 3:
                continue
            excerpts += 1
        if entry.key:
            seen_keys.add(entry.key)
        seen_text.add(text)
        contents.append(entry.render(reason))
        if entry.activation:
            remaining = idle_seconds - (now - entry.at).total_seconds()
            deadlines.append(started + remaining)
        if len(contents) == 6:
            break
    return Selection(scope, digest, tuple(contents), min(deadlines, default=None))
