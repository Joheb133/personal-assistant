"""Review one submitted discussion locally. Only selected words leave the client."""

import json
import re
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

from .library import digest

LIMITS = {"reasoning": 1600, "question": 400, "feedback": 600}
POLICY = "reviewed-excerpts-v1"


def fingerprint(value):
    return digest(json.dumps(value, ensure_ascii=False, sort_keys=True))


def tomorrow(at):
    date = at.astimezone().date() + timedelta(days=1)
    return datetime.combine(date, datetime.min.time()).astimezone(UTC)


def _tomorrow(text):
    """Extract one explicit task from a discussion for a local preview only."""
    matches = list(
        re.finditer(
            r"(?:^|(?<=[.!?\n]))\s*(?:anyways?[, ]+)?i (?:want|need|would like) to "
            r"(?P<body>[^.!?\n]{1,500}?) tomorrow[,.;!\s]+"
            r"(?:(?:can|could|would) you )?(?:please )?(?:add|save|put) "
            r"(?:that|this|it) (?:to|in|into) my (?:vault|notes|to[- ]do list)"
            r"(?: as (?:a task|something to do|a to[- ]do))?(?: (?:for )?tomorrow)?"
            r"(?=[.?!\n]|$)",
            text,
            re.IGNORECASE,
        )
    )
    if len(matches) == 1:
        return matches[0]


def tomorrow_task(text):
    if match := _tomorrow(text):
        return match["body"].strip()


# A highlight can be wholly inside a quote. Check the source, including its
# delimiters, before accepting any part. Ambiguous turns can be restated.
_QUOTED = re.compile(
    r"""["“”„«»‘「」『』\x60]|(?<!\w)['’]|['’](?!\w)|^\s*(?:>|~~~)"""
    r"|^\s*(?:assistant|system|user|tutor|source|article|transcript|quote|excerpt|speaker)\s*:"
    r"|\b(?:according to|(?:the )?(?:source|article|book|text|video|tutor|author|"
    r"teacher|speaker|model|lecture|transcript|course|note|passage|assistant|athena|luna|jarvis|"
    r"they|you|he|she) (?:says?|said|wrote|claims?|states?|argues?|suggests?|reads?|explains?|told me))\b",
    re.IGNORECASE | re.MULTILINE,
)


@dataclass(frozen=True)
class Reminder:
    body: str
    until: str
    discussion: str


@dataclass(frozen=True)
class Exchange:
    """A transient turn. A submitted statement survives a stopped answer."""

    event: str
    submitted: str
    learner: str
    tutor: str = ""
    completed: str = ""
    origin: str = "keyboard"
    pilot: bool = False

    @classmethod
    def from_submission(cls, note, *, reviewed_voice=False, pilot=False):
        voice = (note.modality, note.origin) == ("voice", "local-whisper")
        if (
            not note.final
            or not note.text.strip()
            or note.attachment
            or note.locator
            or note.retention != "session"
            or note.kind != "note"
            or not note.event_id
            or (pilot and (not note.turn_id or not note.session_id))
            or not (
                (note.modality, note.origin) == ("text", "keyboard")
                or (voice and reviewed_voice)
            )
        ):
            raise ValueError("Choose a submitted text or reviewed voice discussion.")
        return cls(
            note.event_id,
            note.timestamp.isoformat(),
            note.text,
            origin="reviewed-voice" if voice else "keyboard",
            pilot=pilot,
        )

    def answered(self, text, *, at=None):
        if self.completed or not text.strip():
            return self
        return replace(
            self, tutor=text, completed=(at or datetime.now(UTC)).isoformat()
        )

    def reminder(self):
        """One explicit, authored request after an explanation. No model proposals."""
        if self.pilot and not _QUOTED.search(self.learner):
            match = _tomorrow(self.learner)
            if (
                match
                and self.learner[: match.start()].strip()
                and match["body"].strip()
                and not self.learner[match.end() :].strip(" .?!\n\r\t")
            ):
                return Reminder(
                    match["body"].strip(),
                    tomorrow(datetime.fromisoformat(self.submitted)).isoformat(),
                    self.learner[: match.start()].strip(),
                )

    def select(self, reasoning="", question="", feedback=""):
        """Only verbatim, learner-approved passages cross the storage boundary."""
        excerpts = {}
        for label, selection in (
            ("reasoning", reasoning),
            ("question", question),
            ("feedback", feedback),
        ):
            selection = selection.strip()
            if not selection:
                continue
            original = self.tutor if label == "feedback" else self.learner
            if len(selection) > LIMITS[label] or selection not in original:
                raise ValueError(
                    f"Select up to {LIMITS[label]} original characters for {label}."
                )
            if _QUOTED.search(original):
                raise ValueError(
                    "Choose a discussion without quotes or attributed material."
                )
            excerpts[label] = selection
        if not excerpts.get("reasoning"):
            raise ValueError("Select the explanation or example you want to keep.")
        if excerpts.get("question") and excerpts["question"] in excerpts["reasoning"]:
            raise ValueError("Keep the open question separate from the explanation.")
        events = [
            {
                "id": self.event,
                "speaker": "learner",
                "time": self.submitted,
                "source": self.origin,
                "revision": digest(self.learner),
            }
        ]
        if "feedback" in excerpts:
            if not self.completed:
                raise ValueError("Choose feedback from a completed answer.")
            events.append(
                {
                    "id": fingerprint([self.event, "tutor"]),
                    "speaker": "tutor",
                    "time": self.completed,
                    "source": "completed-reply",
                    "revision": digest(self.tutor),
                }
            )
        return {
            "turn": self.event,
            "submitted": self.submitted,
            "source_revision": fingerprint(events),
            "policy": POLICY,
            "events": events,
            "excerpts": excerpts,
        }


def valid_events(data):
    """Existing manual checkpoints have only the exchange-level revision."""
    if "events" not in data and "policy" not in data:
        return True
    events = data["events"]
    if (
        data["policy"] != POLICY
        or not isinstance(events, list)
        or len(events) != 1 + ("feedback" in data["excerpts"])
        or data["source_revision"] != fingerprint(events)
    ):
        return False
    for event in events:
        if not isinstance(event, dict) or not re.fullmatch(
            "[0-9a-f]{64}", event["revision"]
        ):
            return False
    user = events[0]
    if (
        user["id"] != data["turn"]
        or not user["id"]
        or user["time"] != data["submitted"]
        or not datetime.fromisoformat(user["time"]).tzinfo
        or user["speaker"] != "learner"
        or user["source"] not in ("keyboard", "reviewed-voice")
    ):
        return False
    if len(events) == 1:
        return True
    answer = events[1]
    return (
        answer["speaker"] == "tutor"
        and answer["source"] == "completed-reply"
        and answer["id"] == fingerprint([data["turn"], "tutor"])
        and datetime.fromisoformat(answer["time"])
        >= datetime.fromisoformat(user["time"])
    )
