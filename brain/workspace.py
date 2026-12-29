"""Local study room view for the Windows client. Only the Tk thread owns the session."""

import json
import os
import sqlite3
import sys
import time
from functools import partial
from queue import Empty, Queue
from threading import Thread
from uuid import uuid4

from .capabilities import PlayerChoice
from .lesson import SUBJECTS
from .live import Client
from .spoken_draft import QUESTION_CHARS, RECOVERY_CHARS
from .voice import save_wake, wake_name

MODES = ("off", "wake", "chat", "conversation")


def read_commands(stream, inbox):
    try:
        # Never pass a prefix of a damaged or oversized message to the client.
        while line := stream.readline(400_001):
            if len(line) > 400_000 or not line.endswith(b"\n"):
                return
            packet = json.loads(line)
            if not isinstance(packet, dict) or not isinstance(packet.get("data"), dict):
                return
            inbox.put((packet.get("action"), packet["data"]))
    except (OSError, ValueError):
        pass
    finally:
        inbox.put(None)


def publish(event, **fields):
    data = json.dumps({"event": event, **fields}, allow_nan=False).encode()
    sys.stdout.buffer.write(data + b"\n")
    sys.stdout.buffer.flush()


def _text(data, key="text", limit=QUESTION_CHARS):
    value = data.get(key)
    if not isinstance(value, str) or "\0" in value or len(value) > limit:
        raise ValueError(f"Check the text and keep it within {limit:,} characters.")
    return value.strip()


def _flag(data, key="on"):
    if type(data.get(key)) is not bool:
        raise ValueError("Choose on or off.")
    return data[key]


class Workspace(Client):
    """Reuse the desktop controller, including its live voice and approval lifecycle.

    Its native window stays withdrawn until a learner opens a specialist tool.
    There is one session, one microphone owner and one set of provider counters.
    """

    def __init__(self, *args):
        self.attached = False
        self.classic = False
        self.pending_display = None
        self.review_version = self.draft_version = 0
        self.previous_state = None
        self.last_usage = -1
        self.subjects = {}
        super().__init__(*args)
        self.root.protocol("WM_DELETE_WINDOW", self.return_to_room)
        self.inbox = Queue(maxsize=64)
        self.attached = True
        chat = self.text_chat or self.chat
        publish(
            "ready",
            model=chat.model if chat else "",
            cloud=self.cloud,
            practice=self.practice,
            maxChars=QUESTION_CHARS,
        )
        self.push_state()
        self.connect()

    def connect(self):
        # Avoid holding a buffered stdin lock during interpreter shutdown.
        reader = os.fdopen(os.dup(sys.stdin.fileno()), "rb")
        Thread(target=read_commands, args=(reader, self.inbox), daemon=True).start()
        self.root.after(20, self.receive)

    def start_message(self, text):
        super().start_message(text)
        if self.attached:
            publish("question", text=text)

    def write(self, text, clear=False):
        super().write(text, clear)
        if self.attached:
            publish("answer", text=text, clear=clear)

    def review_voice(self, text, origin, review, status):
        super().review_voice(text, origin, review, status)
        self.draft_version += 1

    def display_review(self):
        if (
            not self.classic
            and self.attached
            and (self.context.dialog or self.lookup_window or self.native_dialog)
        ):
            self.open_classic()
        if self.classic:
            return super().display_review()
        review = self.current_review()
        if review is self.displayed_review[1]:
            return
        self.clear_displayed_review()
        if review is None:
            return
        token = review if isinstance(review, PlayerChoice) else object()
        self.review_version += 1
        self.displayed_review = (token, review, None)
        self.pending_display = self.review_version

    def clear_displayed_review(self):
        self.pending_display = None
        super().clear_displayed_review()

    def acknowledge(self, version):
        token, review, when = self.displayed_review
        if (
            type(version) is int
            and version == self.pending_display
            and when is None
            and review is not None
            and review is self.current_review()
        ):
            self.displayed_review = (token, review, time.monotonic())
            self.pending_display = None

    def pause(self):
        self.forget_preview()
        super().pause()
        if self.attached:
            publish("reset")

    def close(self):
        self.attached = False
        super().close()

    def push_state(self):
        if self.classic:
            return
        draft = self.heard.get() if self.heard_origin else ""
        status = self.status.get()
        state = {
            "status": status,
            "busy": self.running_turn is not None
            and self.running_turn is self.session.turn,
            "dictating": self.append_draft is not None,
            "mic": self.mic_label.get(),
            "mode": self.mic_mode,
            "wakePhrase": self.listener.wake_phrase,
            "level": round(float(self.meter["value"])),
            "read": self.speak.get(),
            "review": self.review.get(),
            "related": self.add_memories.get(),
            "private": self.actions.private,
            "memoryPaused": self.memory_paused,
            "lessonMode": self.lesson_mode,
            "lessonReminder": bool(
                self.lesson_exchange and self.lesson_exchange.reminder()
            ),
            "speech": self.playback_status.get(),
            "work": self.work_status.get(),
            "playing": self.speaker.speaking.is_set(),
            "canReplay": bool(self.speaker.reply and self.speaker.reply.pieces),
            "side": self.side_text.get("1.0", "end-1c"),
            "draft": draft,
            "draftId": self.draft_version,
            "display": self.pending_display,
            "offer": bool(self.offer_id),
            "weekly": self.weekly_title.get() if self.weekly_id else "",
        }
        if state != self.previous_state:
            publish("state", **state)
            self.previous_state = state
        if self.plan_usage and self.last_usage != self.plan_usage.version:
            self.last_usage = self.plan_usage.version
            publish("usage", **self.plan_usage.snapshot())

    def forget_preview(self):
        self.subjects.clear()
        if self.lesson_panel:
            self.lesson_panel.close()

    def library(self, data):
        self.forget_preview()
        kind = data.get("kind")
        if kind not in SUBJECTS:
            raise ValueError("Select tasks, interests or notes.")
        items = []
        results = self.service.lesson_tasks(_text(data, "query", 200), kind=kind)
        titles = [row["title"] for row in results]
        for result in results:
            key = uuid4().hex
            self.subjects[key] = result["ref"]
            item = {"id": key, "title": result["title"], "date": result["captured_at"]}
            if result["until_at"]:
                item["until"] = result["until_at"]
            if titles.count(result["title"]) > 1:
                item["suffix"] = result["ref"][-6:]
            items.append(item)
        publish("library", items=items, kind=kind, request=data.get("request"))

    def select_subject(self, data):
        ref = self.subjects.get(data.get("id"))
        if not ref and data.get("options") is not True:
            if self.lesson_panel:
                self.lesson_panel.close()
            raise ValueError("Refresh the lesson list and choose a subject.")
        if self.sync_memory():
            raise ValueError("Your saved context changed. Review the subject again.")
        self.lessons()
        panel = self.lesson_panel
        request = data.get("request")
        panel.on_close = lambda: publish("lessonClosed", request=request)
        try:
            publish("preview", request=request, **panel.open(ref))
        except (KeyError, ValueError, OSError, sqlite3.Error):
            panel.close()
            raise

    def evidence(self, data):
        if not self.lesson_panel:
            raise ValueError("Review this lesson again first.")
        try:
            result = self.lesson_panel.handle(data)
        except (KeyError, ValueError, OSError, sqlite3.Error) as exc:
            message = (
                str(exc)
                if isinstance(exc, ValueError)
                else "Reopen the subject and try again."
            )
            publish("lessonError", id=data.get("id"), text=message)
            return
        if result:
            publish("preview", previous=data.get("id"), **result)

    def begin(self, data):
        if not self.lesson_panel:
            raise ValueError("Review this lesson again first.")
        self.lesson_panel.begin(
            data.get("id"), _flag(data, "share"), _flag(data, "questions")
        )
        self.subjects.clear()

    def open_classic(self, tool=""):
        if tool == "usage" and self.plan_usage:
            import webbrowser

            from .plan_auth import USAGE

            webbrowser.open(USAGE)
            return
        self.forget_preview()
        self.classic = True
        self.root.title("Luna · Classic controls · Close to return to the study room")
        self.root.deiconify()
        self.root.lift()
        publish("classic", visible=True)
        if tool == "audio":
            self.audio_settings()
        elif tool == "advanced":
            self.show_advanced()
        elif tool == "work":
            self.show_work()

    def return_to_room(self):
        # No invisible window observation, one-shot attachments or hidden approvals.
        self.stop_and_cancel()
        self.stop_screen()
        self.shortcuts.set(False)
        self.context.toggle_shortcuts()
        self.close_task_windows()
        self.advanced.withdraw()
        if self.lesson_panel:
            self.lesson_panel.close()
        self.root.withdraw()
        self.classic = False
        self.previous_state = None
        publish("classic", visible=False)

    def send_text(self, data):
        text = _text(data)
        mode = data.get("mode")
        if mode not in ("Discuss", "Find", "Save") or not text:
            raise ValueError("Choose an action and enter some text.")
        if self.heard_origin:
            raise ValueError("Review or discard the spoken draft first.")
        if mode == "Save":
            kind = data.get("kind")
            if kind not in SUBJECTS:
                raise ValueError("Choose a note, task or interest.")
            self.kind.set(kind)
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", text)
        if mode == "Discuss":
            self.submit_text()
        else:
            previous = self.running_turn
            self.send(mode)
            if self.running_turn is previous:
                raise ValueError(self.status.get())
            self.start_message(text)
            if mode == "Find":
                self.editor.delete("1.0", "end")
        publish("submitted", id=data.get("id"))

    def handle_draft(self, data):
        if (
            not self.heard_origin
            or type(data.get("id")) is not int
            or data.get("id") != self.draft_version
        ):
            raise ValueError("This voice draft is no longer current.")
        if data.get("choice") == "discard":
            return self.discard_review()
        if data.get("choice") not in ("append", "send"):
            raise ValueError("Choose how to use this draft.")
        value = _text(data, limit=RECOVERY_CHARS)
        if not value:
            raise ValueError("Enter your words or discard this draft.")
        self.heard.delete(0, "end")
        self.heard.insert(0, value)
        if data.get("choice") == "append":
            self.append_heard()
        elif data.get("choice") == "send":
            self.submit_heard()

    def dispatch(self, action, data):
        if self.classic:
            return
        if action == "microphone":
            mode = data.get("mode")
            if mode not in MODES:
                raise ValueError("Unknown microphone mode.")
            if mode == "off":
                self.stop_and_cancel()
            elif not self.heard_origin:
                self.mode.current(MODES.index(mode))
                self.change_mode(True)
        elif action == "wakePhrase":
            phrase = wake_name(data.get("phrase"))
            if not self.practice:
                save_wake(phrase)
            if self.mic_mode != "off" or not self.listener.stop.is_set():
                self.mode.current(0)
                self.change_mode(True)
            self.apply_wake(phrase)
            self.status.set(f"Wake phrase set to “{phrase}” · mic off")
        elif action == "speak":
            self.speak.set(_flag(data))
            self.toggle_speech()
        elif action == "review":
            self.review.set(_flag(data))
        elif action == "notes":
            self.add_memories.set(
                _flag(data) and not (self.actions.private or self.memory_paused)
            )
        elif action == "shown":
            self.acknowledge(data.get("id"))
        elif action == "playback" and data.get("command") in (
            "pause",
            "resume",
            "all",
            "restart",
            "last 1",
        ):
            self.playback(data["command"])
        elif action == "models" and not self.practice:
            from .model_settings import launch

            launch()
        elif (
            action == "feedback"
            and self.offer_id
            and data.get("choice") in ("accepted", "dismissed")
        ):
            self.feedback(data["choice"])
        elif (
            action == "weekly"
            and self.weekly_id
            and data.get("choice") in ("later", "continue", "drop")
        ):
            self.weekly(data["choice"])
        elif action == "background" and data.get("choice") in (
            "cancel_work",
            "continue",
        ):
            self.task(data["choice"])
        else:
            handler = {
                "send": partial(self.send_text, data),
                "draft": partial(self.handle_draft, data),
                "pause": self.pause,
                "interrupt": self.cancel_request,
                "briefing": self.briefing,
                "dismissSide": self.dismiss_side,
                "library": partial(self.library, data),
                "preview": partial(self.select_subject, data),
                "evidence": partial(self.evidence, data),
                "forgetPreview": self.forget_preview,
                "begin": partial(self.begin, data),
                "classic": partial(self.open_classic, data.get("tool")),
            }.get(action)
            if handler:
                handler()

    def receive(self):
        try:
            for _ in range(12):
                try:
                    packet = self.inbox.get_nowait()
                except Empty:
                    break
                if packet is None:
                    self.close()
                    return
                try:
                    self.dispatch(*packet)
                except (KeyError, TypeError, ValueError, OSError, sqlite3.Error) as exc:
                    message = (
                        str(exc)
                        if isinstance(exc, ValueError)
                        else "Couldn't complete that action. Try again."
                    )
                    publish("error", text=message)
            # Keep the existing capture indicators and consent controls visible.
            if not self.classic and (
                self.context.dialog
                or self.lookup_window
                or self.native_dialog
                or self.session.window
                or self.frame_ids
            ):
                self.open_classic()
            self.push_state()
        except (BrokenPipeError, OSError):
            self.close()
            return
        self.root.after(50, self.receive)
