"""Conversation and button requests share one validated application boundary.

Only the client passes user turns to prepare(). Model output uses propose()
instead and never has access to execute(), device handlers or IDs.
"""

import json
import re
from dataclasses import dataclass, replace
from datetime import timedelta
from time import monotonic
from uuid import uuid4

from . import guide, memory_controls
from .availability import Availability
from .intents import intent, review_reply, split_requests
from .inventory import CAPABILITIES, MEMORY, REVIEWABLE, TEACHING
from .lesson import task_concept
from .library import digest
from .models import now
from .operations import Capability, Kind, Result, Status
from .task_evidence import tomorrow as next_midnight

__all__ = [
    "CAPABILITIES",
    "MEMORY",
    "TEACHING",
    "Capability",
    "Dispatcher",
    "Kind",
    "PlayerChoice",
    "Result",
    "Status",
]


def _article(kind):
    return ("an " if kind[0] in "aeiou" else "a ") + kind


def _offer_text(item):
    if not item:
        return ""
    return " ".join(
        str(item.get(k, "")) for k in ("title", "why", "next_step", "experiment")
    ).strip()


@dataclass(frozen=True, eq=False)
class PlayerChoice:
    """The command and player names offered in one displayed prompt."""

    expires: float
    command: str
    options: tuple[str, ...]

    def match(self, text):
        key = text.strip(" .?!").casefold()
        return next((name for name in self.options if name.casefold() == key), None)


class Dispatcher:
    def __init__(self, service, *, client="desktop", handlers=None, available=None):
        self.service = service
        self.private = False
        self.client = client
        self.handlers = handlers or {}
        self.available = available or {}
        self.clear()

    def clear(self):
        self.focus = self.offer = self.weekly = None
        self.cancel_pending()
        self.speed = 1.0
        self.read_aloud = False
        self.outcome = None

    def discussion(self, question, answer, locator):
        """Keep only an attributed, bounded outcome. No input evidence is copied."""
        if self.private:
            self.drop_discussion()
            return
        if question.strip() and answer.strip():
            self.outcome = (question.strip()[:500], answer.strip()[:1400], locator)

    def drop_discussion(self):
        self.outcome = None
        if self.pending and self.pending[2].get("shared"):
            self.pending = None

    def unavailable_reason(self, name):
        return Availability(self).reason(CAPABILITIES[name])

    def catalogue(self, *, turn=None):
        """Suggestions that fit this text turn, or the example shown in help."""
        return tuple(
            spec
            for spec, _, _ in Availability(self).project(proposals_only=True, turn=turn)
        )

    def inventory(self):
        items = []
        for spec, reason, eligible in Availability(self).project():
            example = spec.example
            if spec.name == "read_aloud" and self.read_aloud:
                example = "Turn off read aloud"
            if self.client == "study" and spec.study_example:
                example = spec.study_example
            items.append(
                {
                    "id": spec.id,
                    "version": spec.version,
                    "name": spec.name,
                    "owner": spec.owner,
                    "purpose": spec.purpose,
                    "example": example,
                    "manual": spec.manual,
                    "brief": spec.brief
                    or (self.read_aloud and spec.name == "speech_speed"),
                    "clients": spec.clients,
                    "inputs": tuple(spec.inputs.model_fields),
                    "result_fields": spec.result_fields,
                    "scope": spec.scope,
                    "effect": spec.effect,
                    "disclose_effect": spec.disclose_effect,
                    "approval": spec.approval,
                    "cancel": spec.cancel,
                    "verify": spec.verify,
                    "available": not reason,
                    "reason": reason,
                    "model_eligible": eligible,
                }
            )
        return items

    def describe(self, full=False):
        items = self.inventory()
        ready = [i for i in items if i["available"]]
        if not ready:
            step = items[0]["reason"] if items else "use a supported client"
            return step[0].upper() + step[1:] + "."
        if not full and all(item["manual"] for item in ready):
            return f"Choose {ready[0]['example']} to {ready[0]['purpose'].lower()}."
        if full:
            lines = ["Available here"]
            for item in ready:
                example = item["example"]
                if not item["manual"]:
                    example = f"“{example}”"
                if item["disclose_effect"]:
                    example += f" ({item['effect']})"
                lines.append(f"{item['purpose']} — {example}")
            steps = {}
            for item in items:
                if item["reason"]:
                    steps.setdefault(item["reason"], []).append(item["purpose"])
            if steps:
                lines.append("\nNeeds a step")
                lines.extend(
                    ", ".join(names) + " — " + step + "."
                    for step, names in steps.items()
                )
            return "\n".join(lines)
        examples = [f"“{i['example']}”" for i in ready if i["brief"]]
        details = "Ask “List capabilities” for details or “How do you work?” for my local guide."
        if not examples:
            return details
        prompt = "Type"
        if any(i["name"] == "listen" for i in ready):
            prompt = "Type or say"
            if not Availability(self).check("wake"):
                phrase = self.available.get("wake_phrase", lambda: "Hey Jarvis")()
                prompt = f"Type, or say “{phrase}” first. Try"
        last = examples.pop()
        options = ", ".join(examples) + " or " + last if examples else last
        end = "" if last.endswith("?”") else "."
        return f"{prompt} {options}{end} {details}"

    def cancel_pending(self):
        # A desktop worker holds a shallow snapshot. Retiring a review also
        # invalidates any prompt that worker has yet to display.
        self.review_scope = object()
        self.pending = self.players = self._grant = None

    def _confirm(self, name, args, prompt, remaining=()):
        self._review_service = self.service
        self.pending = (monotonic() + 60, name, args, remaining)
        if remaining:
            prompt += f" ({len(remaining)} more. Say yes, skip, or cancel all.)"
        return Result(name, "pending", prompt)

    def prepare(self, text, *, previous="", reviewed_voice=False):
        """Resolve the current user's turn before sending any text to a model."""
        self._grant = None
        players, self.players = self.players, None
        if players:
            if review_reply(text) in ("cancel", "decline"):
                return Result("media_control", "cancelled", "Playback left alone.")
            if target := players.match(text):
                if monotonic() > players.expires:
                    return Result(
                        "media_control",
                        "cancelled",
                        "That player choice expired. Ask again.",
                    )
                return (
                    "media_control",
                    {"command": players.command, "target": target},
                    False,
                )
        pending, self.pending = self.pending, None
        if pending:
            until, name, args, remaining = pending
            decision = review_reply(text)
            if decision == "approve":
                if monotonic() > until:
                    return Result(
                        name, "cancelled", "That request expired. Please ask again."
                    )
                self._grant = (until, name, json.dumps(args, sort_keys=True), remaining)
                return name, args, self._grant
            if decision in ("skip", "decline"):
                if remaining and monotonic() <= until:
                    return self._confirm(*remaining[0], remaining[1:])
                return Result(
                    name,
                    "cancelled",
                    "Skipped." if decision == "skip" else "Cancelled.",
                )
            if decision == "cancel":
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
            if name == "revise_memory" and args["action"] == "correct_explanation":
                args["reviewed_voice"] = reviewed_voice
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
        if (
            self.client != "desktop"
            or name not in REVIEWABLE
            or self.unavailable_reason(name)
        ):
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
                until = next_midnight(now())
                date = until.astimezone().date()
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
            if CAPABILITIES[name].disclose_effect:
                prompt += " This " + CAPABILITIES[name].effect + "."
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
        grant = self._grant
        if confirmed:
            # An interrupted or unavailable attempt also spends its approval.
            self._grant = None
        if isinstance(name, str) and name in CAPABILITIES:
            reason = self.unavailable_reason(name)
            muting = (
                name == "read_aloud"
                and isinstance(args, dict)
                and args.get("enabled") is False
            )
            if reason and not (muting and self.client in CAPABILITIES[name].clients):
                return Result(name, "unavailable", reason[0].upper() + reason[1:] + ".")
        else:
            return Result("help", "unavailable", "That operation isn't available.")
        if stopped and stopped.is_set():
            return Result(name, "cancelled", "Cancelled.")
        try:
            spec = CAPABILITIES[name]
            if confirmed and (
                confirmed is not grant
                or monotonic() > grant[0]
                or (name, json.dumps(args, sort_keys=True)) != grant[1:3]
            ):
                return Result(name, "cancelled", "That approval is no longer valid.")
            if confirmed and name in ("link_project", "revise_memory"):
                # Only a one-shot confirmation produced by prepare can bind IDs.
                return self._revise(name, args, stopped)
            if confirmed and name == "start_learning":
                if args != {k: self.focus[k] for k in ("ref", "revision")}:
                    return Result(name, "cancelled", "Choose the note to study again.")
                args = {}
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
                    self.players = PlayerChoice(
                        monotonic() + 30,
                        args["command"],
                        tuple(result.data["choices"]),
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
        if name == "memory_control":
            return memory_controls.control(self, **a)
        if name == "help":
            if topic := a["topic"]:
                return done(guide.answer(topic, self.client), {"topic": topic})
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
                target = {k: record[k] for k in ("ref", "revision")}
                return self._confirm(
                    name, target, f"Add “{title}” to your study agenda?"
                )
            concept = (
                task_concept(record)
                if record["kind"] == "task" or record.get("lesson")
                else "study-" + digest(title.casefold())[:16]
            )
            data = service.start_learning(
                record["ref"], concept, title, revision=record["revision"]
            )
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
            elif a["action"] in memory_controls.LESSON_EDITS:
                if self.client != "desktop":
                    return Result(
                        name,
                        "unavailable",
                        "Review the selected subject in desktop Lessons.",
                    )
                prompt = memory_controls.lesson_preview(
                    target,
                    updates,
                    a,
                    event_id,
                    self.private,
                    service.memory_state()[0],
                )
                if not prompt:
                    return Result(
                        name,
                        "unavailable",
                        "Select a subject with that saved excerpt. Corrections require active discussion memory.",
                    )
            elif a["action"] == "defer":
                updates.update(
                    action="defer", until=(now() + timedelta(days=1)).isoformat()
                )
                prompt = f"Bring “{target['title']}” back in briefings in 24 hours? This won't set a Windows alarm."
            elif a["action"] == "resume":
                updates.update(action="resume")
                prompt = f"Clear the deferral on “{target['title']}”?"
            elif a["action"] == "correct":
                if not target["ref"].startswith("personal:") or target["kind"] in (
                    "activity",
                    "transcript",
                ):
                    return Result(
                        name,
                        "unavailable",
                        "Only ordinary personal notes can be corrected here.",
                    )
                updates.update(action="correct", body=a["body"])
                prompt = f"Replace “{target['title']}” with “{a['body']}”? This removes attached lesson evidence and dependent summaries. Formal reviews stay."
            else:
                personal = target["ref"].startswith("personal:")
                updates.update(action="forget" if personal else "exclude")
                prompt = (
                    "Delete the saved note"
                    if personal
                    else "Exclude this read-only note from search"
                ) + f" “{target['title']}” ({target['ref'][-6:]})?"
                if not personal:
                    prompt += " The read-only original stays in place."
                elif target["kind"] == "task":
                    prompt += (
                        " The reminder and all attached lesson evidence will go too."
                    )
                elif target.get("lesson"):
                    prompt += " Its entire lesson history will go too."
                elif target["kind"] == "activity":
                    prompt += " Its saved transcript will go too."
                prompt += " This removes dependent summaries, links and queued work. Independent notes and formal reviews stay."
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
        if self._review_service is not self.service or any(
            self.focus[k] != updates[k] for k in ("ref", "revision")
        ):
            raise ValueError("The selection changed.")
        if updates["action"] == "link":
            project = self.service.read_memory(updates["links"][0])
            if project["revision"] != updates.pop("project_revision"):
                raise ValueError("Project changed")
        if stopped and stopped.is_set():
            return Result(name, "cancelled", "Cancelled.")
        action = updates["action"]
        if action in memory_controls.LESSON_EDITS:
            if self.private and action == "correct_explanation":
                raise ValueError("Private session")
            data = memory_controls.apply_lesson_edit(self.service, updates)
        else:
            data = self.service.revise_memory(**updates)
        if action in memory_controls.LESSON_EDITS or action == "correct":
            self.drop_discussion()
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
                "correct_explanation": "Updated your explanation.",
                "remove": "Removed the saved lesson context.",
                "forget_question": "Removed the question and its feedback.",
                "forget_feedback": "Removed the tutor feedback.",
                "forget": "Deleted the note.",
                "exclude": "Excluded the note. The original is unchanged.",
            }[action],
            data,
        )
