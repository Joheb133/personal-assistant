"""Local lesson review. Each rendered view authorises only its own next action."""

from datetime import datetime
from uuid import uuid4

from . import reasoning
from .lesson import LIMITS, Lesson


def _local_date(stamp):
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%d %b %Y")
    except (ValueError, TypeError, OSError, OverflowError):
        return "Date unavailable"


def _confirmed(data):
    if data.get("confirmed") is not True:
        raise ValueError("Confirm the change before continuing.")


class LessonPanel:
    """Keep note references, revisions and the submitted exchange in Python."""

    def __init__(self, client):
        self.client = client
        self.service = client.service
        self.exchange = client.lesson_exchange
        self.reminder = None
        self.item = None
        self.view = self.token = None
        self.on_close = None

    def close(self):
        if self.client.lesson_panel is self:
            self.client.lesson_panel = None
            self.exchange = self.reminder = self.item = None
            self.view = self.token = None
            if self.on_close:
                self.on_close()

    def _show(self, view, **fields):
        self.view = view
        self.token = uuid4().hex
        return dict(view=view, id=self.token, **fields)

    def _check(self, token):
        if not token or token != self.token or self.client.lesson_panel is not self:
            raise ValueError("Review this lesson again first.")
        if (
            self.client.sync_memory()
            or self.client.lesson_exchange is not self.exchange
        ):
            self.close()
            raise ValueError("The discussion changed. Review it again.")

    def open(self, ref=None, message=""):
        client = self.client
        if client.lesson_panel is not self:
            raise ValueError("Reopen the lesson first.")
        self.reminder = None
        common = {
            "mode": client.lesson_mode,
            "paused": client.memory_paused,
            "message": message,
        }
        if not ref:
            self.item = None
            return self._show(
                "options",
                reminder=bool(self.exchange and self.exchange.reminder()),
                **common,
            )
        note = self.service.read_memory(ref)
        self.item = item = Lesson.from_note(note)
        client.actions.focus = note
        point = item.checkpoint
        caption = "Subject only"
        if point:
            caption = "Discussion on " + _local_date(point["submitted"])
            if point["turns"] > 1:
                caption += f" · {point['turns']} updates"
            if not point["prepared"]:
                caption += " · Using latest approved words"
        chat = client.text_chat or client.chat
        return self._show(
            "preview",
            **common,
            text=item.preview(),
            caption=caption,
            attach=bool(self.exchange),
            history=bool(point),
            question=bool(point and point["has_question"]),
            feedback=bool(point and point["has_feedback"]),
            available=item.kind != "note" or bool(point),
            questions=client.conversation.allow_prompts,
            model=chat.model if chat else "",
            cloud=getattr(chat, "cloud", False) is True,
        )

    def _mode(self, data):
        client = self.client
        mode = data.get("mode")
        if mode not in ("manual", "pilot", "private") or (
            mode == "pilot" and client.memory_paused
        ):
            raise ValueError("Choose an available discussion mode.")
        if mode == client.lesson_mode:
            return self.open()
        if "private" in (mode, client.lesson_mode):
            _confirmed(data)
            client.pause()
        client.lesson_mode = mode
        client.set_exchange(None)
        self.exchange = None
        if client.lesson_panel is self:
            return self.open(message="Updated for future discussions in this session.")

    def _history(self):
        self.item._current(self.service)
        timeline = self.service.learner_history(self.item.ref)
        lines = [reasoning.describe(r) for r in timeline["observations"]]
        if timeline.get("partial"):
            lines.append(
                "Long selection. Only the opening and closing passages were analysed."
            )
        lines.extend(reasoning.describe_selection(s) for s in timeline["selections"])
        return self._show(
            "history", title=self.item.task, status=timeline["status"], entries=lines
        )

    def _review(self):
        if (
            not self.exchange
            or self.client.memory_paused
            or self.client.actions.private
        ):
            raise ValueError("Submit a new discussion to attach excerpts.")
        if not self.item:
            self.reminder = self.exchange.reminder()
            if not self.reminder:
                raise ValueError("The reminder changed. Review it again.")
        return self._show(
            "excerpts",
            title=(
                f"Task · {_local_date(self.reminder.until)} · {self.reminder.body}"
                if self.reminder
                else self.item.kind.capitalize() + " · " + self.item.task
            ),
            reminder=bool(self.reminder),
            updating=bool(self.item and self.item.checkpoint),
            words=self.reminder.discussion if self.reminder else self.exchange.learner,
            tutor=self.exchange.tutor if self.exchange.completed else "",
            limits=LIMITS,
        )

    def _save(self, data):
        if self.client.memory_paused or self.client.actions.private:
            raise ValueError("Discussion excerpts are off.")
        action = data.get("update")
        if self.item and self.item.checkpoint:
            if action not in ("append", "reconsider", "save", "correct"):
                raise ValueError("Choose how to update the history.")
            if action in ("save", "correct"):
                _confirmed(data)
        elif action != "save":
            raise ValueError("Save the first selection before adding to history.")
        selection = data.get("selection")
        if (
            not isinstance(selection, dict)
            or not selection.keys() <= LIMITS.keys()
            or not all(isinstance(value, str) for value in selection.values())
        ):
            raise ValueError("Choose excerpts from this discussion.")
        if self.reminder:
            if self.reminder != self.exchange.reminder():
                raise ValueError("The reminder changed. Review it again.")
            task = self.service.save_lesson_task(self.exchange, **selection)
            self.client.actions.focus = task
            self.client.set_exchange(None)
            self.client.status.set(
                "Saved task and excerpts locally · " + _local_date(self.reminder.until)
            )
            self.close()
            return
        return self._edit(action, exchange=self.exchange, **selection)

    def _edit(self, action, **kwargs):
        item = self.item
        updated = self.service.edit_lesson(item.ref, item.revision, action, **kwargs)
        if self.client.sync_memory():
            self.client.actions.focus = updated
            self.client.status.set("Lesson updated. Cleared the old session context.")
            return
        return self.open(item.ref, "Saved locally. Your study agenda is unchanged.")

    def handle(self, data):
        self._check(data.get("id"))
        action = data.get("action")
        if action == "close":
            return self.close()
        if action == "mode" and self.view == "options":
            return self._mode(data)
        if action == "back" and self.view in ("excerpts", "history"):
            return self.open(self.item.ref if self.item else None)
        if action == "review" and self.view in ("preview", "options"):
            return self._review()
        if action == "save" and self.view == "excerpts":
            return self._save(data)
        if self.view == "preview" and self.item.checkpoint:
            if action == "history":
                return self._history()
            if action in ("resolve", "remove", "forget_question", "forget_feedback"):
                _confirmed(data)
                return self._edit(action)
        raise ValueError("Choose an action on the current lesson.")

    def begin(self, token, share, questions):
        self._check(token)
        item = self.item
        if self.view != "preview" or (item.kind == "note" and not item.checkpoint):
            raise ValueError("Review an available lesson first.")
        self.close()
        self.client.start_lesson(item, share, questions)
