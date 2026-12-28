"""Conversation and button requests share one validated application boundary.

Only the client passes user turns to prepare(). Model output uses propose()
instead and never has access to execute(), device handlers or IDs.
"""

import json
import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Literal
from uuid import uuid4

from pydantic import ConfigDict, create_model

from .intents import REVIEWABLE, intent, split_requests
from .library import digest
from .models import now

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


@dataclass(frozen=True)
class Capability:
    example: str
    inputs: type
    effect: str
    verify: str
    clients: tuple = ("desktop", "study")
    approval: str = "direct request"
    cancel: str = "before execution"
    result: type = Result


def operation(name, example, effect, verify, **fields):
    schema = create_model(
        name, __config__=ConfigDict(extra="forbid", strict=True), **fields
    )
    if name in ("Link", "Revise", "Study"):
        return Capability(
            example, schema, effect, verify, approval="confirm selected record"
        )
    if name in ("Screen", "Media"):
        return Capability(
            example,
            schema,
            effect,
            verify,
            clients=("desktop",),
            approval="per source and per shared excerpt"
            if name == "Screen"
            else "unambiguous playback request",
            cancel="stop capture and clear evidence"
            if name == "Screen"
            else "before playback submission",
        )
    return Capability(example, schema, effect, verify)


CAPABILITIES = {
    "help": operation(
        "Help",
        "What can you do right now?",
        "session",
        "active adapters",
        all=(bool, False),
    ),
    "capture_memory": operation(
        "Capture",
        "Save that as a video idea",
        "write note",
        "read saved revision",
        body=(str, ...),
        kind=(Kind, "note"),
        offer=(bool, False),
        locator=(str | None, None),
        shared=(bool, False),
    ),
    "recall": operation(
        "Recall",
        "Find my notes about growth",
        "read vault",
        "ranked excerpts",
        query=(str, ...),
        kind=(Kind | None, None),
    ),
    "get_briefing": operation(
        "Briefing",
        "Give me a briefing",
        "read vault and mark offers shown",
        "current agenda",
    ),
    "read_memory": operation("Read", "Read that note", "read vault", "current record"),
    "recent_activities": operation(
        "Activities",
        "Where did we leave off?",
        "read shared activities",
        "source and position",
    ),
    "revise_memory": operation(
        "Revise",
        "Correct that note to … or forget that note",
        "change last record after confirmation",
        "revision or removal",
        action=(Literal["forget", "correct", "defer", "resume"], ...),
        body=(str | None, None),
    ),
    "start_learning": operation(
        "Study",
        "Add that to my study agenda",
        "activate saved topic after confirmation",
        "linked concept without review",
    ),
    "link_project": operation(
        "Link",
        "Link that idea to my puzzle project",
        "link records after confirmation",
        "read link",
        query=(str, ...),
    ),
    "suggest_experiment": operation(
        "Experiment",
        "Suggest an experiment",
        "read vault and mark offer shown",
        "evidence",
        context=(str, ""),
    ),
    "record_feedback": operation(
        "Feedback",
        "Dismiss that experiment",
        "update offer",
        "recorded action",
        action=(Literal["accepted", "dismissed"], ...),
    ),
    "weekly_action": operation(
        "Weekly",
        "Remind me next week",
        "update weekly suggestion",
        "recorded choice",
        choice=(Literal["continue", "later", "drop"], ...),
    ),
    "read_aloud": operation(
        "ReadAloud",
        "Read your answers aloud",
        "session playback",
        "enabled setting",
        enabled=(bool, ...),
    ),
    "speech_speed": operation(
        "Speed",
        "Speak a little slower",
        "session speech rate",
        "rate multiplier",
        delta=(float, 0.0),
        speed=(float | None, None),
    ),
    "media_control": operation(
        "Media",
        "Skip this song",
        "Windows playback",
        "player state",
        command=(
            Literal[
                "status", "skip", "play", "pause", "resume", "previous", "catalogue"
            ],
            ...,
        ),
        target=(str, ""),
    ),
    "screen": operation(
        "Screen",
        "Watch this window",
        "selected window, separate sharing approval",
        "source identity and timestamp",
        command=(
            Literal[
                "identify", "snapshot", "watch", "stop", "inspect", "replay", "listen"
            ],
            ...,
        ),
        question=(str, ""),
        ago=(int, 0),
        audio=(bool, False),
        transcript=(bool, False),
        frames=(bool, True),
    ),
}

# Native MCP clients use schemas generated from the service methods. Keep the
# legacy contract unchanged while exposing the same inventory to integrations.
TEACHING = (
    "get_learner_context",
    "get_study_agenda",
    "search_vault",
    "read_note",
    "upsert_concept",
    "upsert_source",
    "record_review",
    "log_session",
    "reindex_vault",
)
MEMORY = (
    "capture_memory",
    "get_briefing",
    "weekly_action",
    "recent_activities",
    "update_question",
    "read_memory",
    "recall",
    "revise_memory",
    "start_learning",
    "record_feedback",
    "suggest_connections",
    "suggest_experiment",
    "reindex_memories",
)

HELP_EXTRAS = {
    "speech": "Repeat the last sentence, resume your answer or read the rest",
    "tasks": "Ask a side question, think in the background or read the results",
    "research": "Look up a topic on Wikipedia after reviewing the search",
    "study": "Bookmark this part or ask a question about the shared lesson",
}


def _article(kind):
    return ("an " if kind[0] in "aeiou" else "a ") + kind


def _offer_text(item):
    if not item:
        return ""
    return " ".join(
        str(item.get(k, "")) for k in ("title", "why", "next_step", "experiment")
    ).strip()


class Dispatcher:
    def __init__(self, service, *, client="desktop", handlers=None, available=None):
        self.service = service
        self.client = client
        self.handlers = handlers or {}
        self.available = available or {}
        self.clear()

    def clear(self):
        self.pending = self.focus = self.offer = self.weekly = self.players = None
        self._grant = None
        self.speed = 1.0
        self.read_aloud = False
        self.outcome = None

    def discussion(self, question, answer, locator):
        """Keep only an attributed, bounded outcome. No input evidence is copied."""
        if question.strip() and answer.strip():
            self.outcome = (question.strip()[:500], answer.strip()[:1400], locator)

    def drop_discussion(self):
        self.outcome = None
        if self.pending and self.pending[2].get("shared"):
            self.pending = None

    def _reason(self, name):
        if name in ("screen", "media_control") and (
            self.client != "desktop" or name not in self.handlers
        ):
            return "requires the Windows desktop adapter"
        if name in self.available and not self.available[name]():
            return "not enabled in this session"
        if name == "start_learning" and (
            not self.focus
            or not self.focus["ref"].startswith("personal:")
            or self.focus["kind"] not in ("question", "interest", "resource")
        ):
            return "find or save a personal interest, question or resource first"
        if name == "record_feedback" and not self.offer:
            return "no current experiment"
        if name == "weekly_action" and not self.weekly:
            return "no weekly suggestion"
        if name in ("read_memory", "link_project", "revise_memory") and not self.focus:
            return "find or save a note first"
        return ""

    def inventory(self):
        items = []
        for name, spec in CAPABILITIES.items():
            reason = self._reason(name)
            items.append(
                {
                    "name": name,
                    "example": spec.example,
                    "clients": spec.clients,
                    "effect": spec.effect,
                    "approval": spec.approval,
                    "cancel": spec.cancel,
                    "verify": spec.verify,
                    "available": not reason,
                    "reason": reason,
                }
            )
        for name, example in HELP_EXTRAS.items():
            if name in self.available:
                reason = self._reason(name)
                items.append(
                    {
                        "name": name,
                        "example": example,
                        "available": not reason,
                        "reason": reason,
                    }
                )
        return items

    def describe(self, full=False):
        items = self.inventory()
        if full:
            return "\n".join(
                i["example"] + ("." if i["available"] else " — " + i["reason"] + ".")
                for i in items
            )
        examples = [
            i["example"]
            for i in items
            if i["available"]
            and i["name"]
            in (
                "capture_memory",
                "recall",
                "get_briefing",
                "screen",
                "media_control",
                "study",
                "speech_speed",
            )
        ]
        return (
            "Try saying “"
            + "”, “".join(examples)
            + "”. Say “list capabilities” for details."
        )

    def _confirm(self, name, args, prompt, remaining=()):
        self.pending = (monotonic() + 60, name, args, remaining)
        if remaining:
            prompt += f" ({len(remaining)} more. Say yes, skip, or cancel all.)"
        return Result(name, "pending", prompt)

    def prepare(self, text, *, previous=""):
        """Resolve the current user's turn before sending any text to a model."""
        self._grant = None
        players, self.players = self.players, None
        if players:
            until, command, options = players
            key = text.strip(" .?!").casefold()
            if key in ("cancel", "nevermind", "never mind", "no"):
                return Result("media_control", "cancelled", "Playback left alone.")
            for target in options:
                if key == target.casefold() and monotonic() <= until:
                    return (
                        "media_control",
                        {"command": command, "target": target},
                        False,
                    )
        pending, self.pending = self.pending, None
        if pending:
            until, name, args, remaining = pending
            key = text.casefold().strip(" !.,?")
            if key in (
                "yes",
                "yes please",
                "do it",
                "go ahead",
                "confirm",
                "yes do it",
                "yes, please",
                "yes, do it",
                "save it",
                "sure",
            ):
                if monotonic() > until:
                    return Result(
                        name, "cancelled", "That request expired. Please ask again."
                    )
                self._grant = (until, name, json.dumps(args, sort_keys=True), remaining)
                return name, args, self._grant
            if key in (
                "skip",
                "skip this",
                "no",
                "no thanks",
                "no, thanks",
                "no thank you",
            ):
                if remaining and monotonic() <= until:
                    return self._confirm(*remaining[0], remaining[1:])
                return Result(
                    name,
                    "cancelled",
                    "Skipped." if key.startswith("skip") else "Cancelled.",
                )
            if key in (
                "cancel all",
                "cancel",
                "cancel that",
                "never mind",
                "nevermind",
                "don't",
                "stop",
            ):
                return Result(name, "cancelled", "Cancelled.")
        if self.client == "desktop":
            requests, discussion = split_requests(text)
            if requests:
                if discussion:
                    return None
                return self.review(requests, text)
        action = intent(text, previous)
        if action:
            name, args = action
            if name == "capture_memory" and args.get("shared"):
                if not self.outcome:
                    return Result(
                        name,
                        "unavailable",
                        "There isn't a completed discussion to save.",
                    )
                question, answer, locator = self.outcome
                args.update(
                    body=f"User question — {question}\n\nAssistant interpretation — {answer}",
                    locator=locator,
                )
            return name, args, False

    def dispatch(self, text, *, event_id=None, previous="", stopped=None):
        request = self.prepare(text, previous=previous)
        if request is None or isinstance(request, Result):
            return request
        return self.execute(*request, event_id=event_id, stopped=stopped)

    def propose(self, payload, previous):
        """Legacy single proposal. No model output can approve an action."""
        try:
            proposal = json.loads(payload)
        except (ValueError, TypeError, RecursionError):
            proposal = None
        return self.review([proposal], previous)

    def review(self, proposals, original):
        """Validate independently and retain only inert previews until a user reply."""
        self.pending = None
        previews = []
        rejected = 0
        seen = set()
        for proposal in proposals:
            try:
                preview = self._preview(proposal, original)
            except (ValueError, KeyError, TypeError):
                rejected += 1
                continue
            name, args, _ = preview
            key = (
                (name, args["kind"], args["body"].strip().rstrip(".!?"))
                if name == "capture_memory"
                else (name, json.dumps(args, sort_keys=True))
            )
            if key not in seen:
                seen.add(key)
                previews.append(preview)
                if len(previews) > 6:
                    break
        if not previews or len(previews) > 6:
            return Result(
                "help",
                "failed",
                "I couldn't verify the requested actions. Nothing changed."
                if not previews
                else "Please review up to six actions at a time. Nothing changed.",
            )
        result = self._confirm(*previews[0], tuple(previews[1:]))
        if rejected:
            return replace(
                result, text="I skipped actions I couldn't verify. " + result.text
            )
        return result

    def _preview(self, proposal, original):
        if not isinstance(proposal, dict) or set(proposal) != {"name", "args"}:
            raise ValueError
        name = proposal["name"]
        if name not in REVIEWABLE:
            raise ValueError
        raw = proposal["args"]
        if not isinstance(raw, dict):
            raise TypeError
        raw = raw.copy()
        tomorrow = name == "capture_memory" and raw.pop("when", None)
        args = CAPABILITIES[name].inputs.model_validate(raw).model_dump()
        if name == "capture_memory":
            body = args["body"].strip()
            if not body or len(body) > 500:
                raise ValueError
            if body not in original:
                # Restore the user's spelling and spacing, never save a paraphrase.
                pattern = r"\s+".join(map(re.escape, body.split()))
                match = re.search(pattern, original, re.IGNORECASE)
                if not match:
                    raise ValueError
                body = match[0]
            args["body"] = body
            if args["locator"] or args["shared"] or len(body) > 500:
                raise ValueError
            args["offer"] = False
            if tomorrow is not None:
                if (
                    tomorrow != "tomorrow"
                    or args["kind"] != "task"
                    or "tomorrow" not in original.casefold()
                ):
                    raise ValueError
                date = now().astimezone().date() + timedelta(days=1)
                until = datetime.combine(date, datetime.min.time()).astimezone(UTC)
                args = {
                    "body": body.strip(),
                    "kind": "task",
                    "until": until.isoformat(),
                }
                prompt = (
                    f"Save “{body}” as a task for tomorrow’s briefing ({date:%d %b})?"
                )
            else:
                prompt = f"Save this as {_article(args['kind'])}? “{body}”"
        elif name == "recall":
            prompt = f"Search your notes for “{args['query'][:180]}”?"
        elif name == "speech_speed":
            args = {"speed": self._rate(args)}
            prompt = f"Change my speech speed to {args['speed']:.1f} times normal?"
        else:
            prompt = {
                "get_briefing": "Prepare your briefing?",
                "recent_activities": "Check our recent activities?",
                "suggest_experiment": "Look for an experiment in your notes?",
            }[name]
        return name, args, prompt

    def _rate(self, args):
        rate = (
            args["speed"]
            if args["speed"] is not None
            else round(self.speed + args["delta"], 2)
        )
        if not 0.6 <= rate <= 1.6:
            raise ValueError("Speech speed must be from 0.6 to 1.6.")
        return rate

    def execute(self, name, args, confirmed=False, *, event_id=None, stopped=None):
        remaining = confirmed[3] if confirmed and confirmed is self._grant else ()
        result = self._execute_request(name, args, confirmed, event_id, stopped)
        if (
            remaining
            and result.status in ("done", "failed", "unavailable")
            and not (stopped and stopped.is_set())
        ):
            following = self._confirm(*remaining[0], remaining[1:])
            result = replace(result, text=result.text + "\n\n" + following.text)
        return result

    def _execute_request(self, name, args, confirmed, event_id, stopped):
        if isinstance(name, str) and name in CAPABILITIES:
            reason = self._reason(name)
            if reason:
                return Result(name, "unavailable", reason.capitalize() + ".")
        else:
            return Result("help", "unavailable", "That operation isn't available.")
        if stopped and stopped.is_set():
            return Result(name, "cancelled", "Cancelled.")
        try:
            spec = CAPABILITIES[name]
            if confirmed:
                grant, self._grant = self._grant, None
                if (
                    confirmed is not grant
                    or monotonic() > grant[0]
                    or (name, json.dumps(args, sort_keys=True)) != grant[1:3]
                ):
                    return Result(
                        name, "cancelled", "That approval is no longer valid."
                    )
            if confirmed and name in ("link_project", "revise_memory"):
                # Only a one-shot confirmation produced by prepare can bind IDs.
                return self._revise(name, args, stopped)
            if confirmed and name == "capture_memory" and "until" in args:
                record = self.service.capture_deferred_task(
                    args["body"], args["until"], event_id or uuid4().hex, self.client
                )
                saved = self.service.read_memory(record["ref"])
                if (
                    saved["body"].strip() != args["body"]
                    or saved["kind"] != "task"
                    or saved["status"] != "deferred"
                    or saved["until"] != args["until"]
                ):
                    raise ValueError("Conflicting reminder")
                self.focus = record
                return Result(
                    name, "done", "Saved your task for tomorrow’s briefing.", record
                )
            args = spec.inputs.model_validate(args).model_dump()
            if name in self.handlers:
                result = self.handlers[name](args)
                if (
                    name == "media_control"
                    and result.status == "pending"
                    and result.data.get("choices")
                ):
                    self.players = (
                        monotonic() + 30,
                        args["command"],
                        result.data["choices"],
                    )
                return result
            return self._execute(name, args, confirmed, event_id, stopped)
        except Exception:  # noqa: BLE001 - contain adapter errors at the UI boundary
            # Never include paths, raw provider exceptions or untrusted vault data.
            return Result(
                name,
                "failed",
                "I couldn't verify that operation. Check the current state before retrying.",
            )

    def _execute(self, name, a, confirmed, event_id, stopped):
        def done(text, data=None):
            return Result(name, "done", text, data or {})

        service = self.service
        if name == "help":
            return done(self.describe(a["all"]))
        if name == "read_aloud":
            self.read_aloud = a["enabled"]
            return done(
                "Read aloud is on." if self.read_aloud else "Read aloud is off.",
                {"enabled": self.read_aloud},
            )
        if name == "speech_speed":
            self.speed = self._rate(a)
            return done(
                f"Speech speed is now {self.speed:g} times normal for this session.",
                {"speed": self.speed},
            )
        if name == "capture_memory":
            body = a["body"].strip()
            if not body:
                return Result(
                    name, "unavailable", "Tell me the words you want me to remember."
                )
            if a["offer"] and not confirmed:
                return self._confirm(
                    name, a, f"Save that as {_article(a['kind'])}? “{body[:200]}”"
                )
            record = service.capture_memory(
                body,
                kind=a["kind"],
                retry_key=event_id or uuid4().hex,
                locator=a["locator"] or self.client,
                origin="shared discussion" if a["shared"] else "user",
            )
            saved = service.read_memory(record["ref"])
            if saved["body"].strip() != body or saved["kind"] != a["kind"]:
                raise ValueError("Conflicting retry")
            self.focus = record
            return done(f"Saved your {record['kind']}.", record)
        if name == "recall":
            if a["query"] == "this":
                return Result(
                    name, "unavailable", "I need a topic to search your notes."
                )
            result = service.recall(limit=4, **a)
            hits = result["results"]
            self.focus = service.read_memory(hits[0]["ref"]) if hits else None
            if not hits:
                return done("I didn't find any matching notes.", result)
            lines = [
                h["title"]
                + (
                    ". " + h["excerpt"][:260]
                    if h["excerpt"].strip() != h["title"]
                    else ""
                )
                for h in hits[:3]
            ]
            return done("Closest matches.\n" + "\n".join(lines), result)
        if name == "read_memory":
            record = service.read_memory(self.focus["ref"])
            self.focus = record
            links = ", ".join(item["title"] for item in record["links"][:4])
            details = [record["body"][:2000]]
            if record["origin"] == "shared discussion" and record.get("locator"):
                details.append("Source · " + record["locator"])
            if links:
                details.append("Connected to " + links + ".")
            return done("\n".join(details), record)
        if name == "start_learning":
            record = service.read_memory(self.focus["ref"])
            title = record["title"][:120]
            if record["revision"] != self.focus["revision"]:
                raise ValueError("The chosen source changed")
            if not confirmed:
                return self._confirm(name, a, f"Add “{title}” to your study agenda?")
            concept = "study-" + digest(title.casefold())[:16]
            data = service.start_learning(record["ref"], concept, title)
            self.focus = service.read_memory(record["ref"])
            if "concept:" + concept not in self.focus["teaching"]:
                raise ValueError("Missing linked concept")
            return done(f"Added “{title}” to your study agenda.", data)
        if name in ("revise_memory", "link_project"):
            target = service.read_memory(self.focus["ref"])
            if target["revision"] != self.focus["revision"]:
                raise ValueError("Stale target")
            updates = {"ref": target["ref"], "revision": target["revision"]}
            if name == "link_project":
                matches = service.recall(a["query"], kind="project", limit=4)["results"]
                exact = [
                    h for h in matches if h["title"].casefold() == a["query"].casefold()
                ]
                matches = exact or matches
                if len(matches) != 1 or matches[0]["ref"] == target["ref"]:
                    return Result(
                        name,
                        "unavailable",
                        "I need a unique project title to make that link.",
                    )
                updates.update(
                    action="link",
                    links=[matches[0]["ref"]],
                    project_revision=service.read_memory(matches[0]["ref"])["revision"],
                )
                prompt = f"Link “{target['title']}” to “{matches[0]['title']}”?"
            elif a["action"] == "defer":
                updates.update(
                    action="defer", until=(now() + timedelta(days=1)).isoformat()
                )
                prompt = f"Bring “{target['title']}” back in briefings in 24 hours? This won't set a Windows alarm."
            elif a["action"] == "resume":
                updates.update(action="resume")
                prompt = f"Clear the deferral on “{target['title']}”?"
            elif a["action"] == "correct":
                updates.update(a)
                prompt = f"Replace “{target['title']}” with “{a['body']}”?"
            else:
                personal = target["ref"].startswith("personal:")
                updates.update(action="forget" if personal else "exclude")
                prompt = (
                    "Delete the saved note"
                    if personal
                    else "Exclude this read-only note from search"
                ) + f" “{target['title']}”?"
            return self._confirm(name, updates, prompt)
        if name == "recent_activities":
            items = service.recent_activities(3)
            return done(
                "\n".join(
                    f"{r['title']} · "
                    + (r["heading"] or f"{int(r['position'])} seconds")
                    for r in items
                )
                or "No shared activities yet.",
                {"activities": items},
            )
        if name == "get_briefing":
            data = service.get_briefing()
            self.weekly = (data.get("weekly") or {}).get("suggestion_id")
            self.offer = (data.get("experiment") or {}).get("suggestion_id")
            lines = [_offer_text(data.get(key)) for key in ("weekly", "experiment")]
            for key, label in (
                ("due", "Due reminders"),
                ("work", "Open work"),
                ("decisions", "Decisions"),
                ("curiosities", "Explore"),
                ("study", "Study"),
                ("suggestions", "Suggestions"),
            ):
                if data.get(key):
                    lines.append(
                        label
                        + " — "
                        + ", ".join(
                            x.get("experiment") or x.get("title", "") for x in data[key]
                        )
                    )
            return done("\n".join(filter(None, lines)) or "No open items yet.", data)
        if name == "suggest_experiment":
            data = service.suggest_experiment(**a)
            self.offer = (data or {}).get("suggestion_id")
            return done(
                _offer_text(data) or "I didn't find two matching sources.", data
            )
        if name == "record_feedback":
            data = service.record_feedback(self.offer, **a)
            self.offer = None
            return done("Experiment " + data["action"] + ".", data)
        if name == "weekly_action":
            data = service.weekly_action(self.weekly, a["choice"])
            self.weekly = None
            return done(
                data.get("next_step")
                or (
                    "Set aside for seven days."
                    if a["choice"] == "later"
                    else "Weekly reminder dropped."
                ),
                data,
            )
        return Result(name, "unavailable", "This integration is unavailable.")

    def _revise(self, name, args, stopped):
        updates = dict(args)
        if updates["action"] == "link":
            project = self.service.read_memory(updates["links"][0])
            if project["revision"] != updates.pop("project_revision"):
                raise ValueError("Project changed")
        if stopped and stopped.is_set():
            return Result(name, "cancelled", "Cancelled.")
        data = self.service.revise_memory(**updates)
        action = updates["action"]
        if action in ("forget", "exclude"):
            if not data["removed"]:
                raise ValueError("Still present")
            self.focus = None
            self.drop_discussion()
        else:
            self.focus = self.service.read_memory(updates["ref"])
            if action == "link" and not any(
                link["ref"] == project["ref"] for link in self.focus["links"]
            ):
                raise ValueError("Link not found")
        return Result(
            name,
            "done",
            {
                "defer": "I’ll include it in briefings after 24 hours.",
                "resume": "Deferral cleared.",
                "link": "Linked to your project.",
                "correct": "Updated the note.",
                "forget": "Deleted the note.",
                "exclude": "Excluded the note. The original is unchanged.",
            }[action],
            data,
        )
