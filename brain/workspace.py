"""Private Electron IPC. Only the controller thread owns the desktop session."""

import json
import os
import sqlite3
import stat
import sys
import time
from functools import partial
from queue import Empty, Queue
from threading import Thread
from uuid import uuid4

from .lesson import SUBJECTS
from .live import Client
from .model_settings import ModelSettings
from .room_audio import AUDIO_COMMANDS, TurboSetup, audio_command
from .room_calibration import Calibration, Trial
from .room_tools import RoomTools
from .spoken_draft import QUESTION_CHARS, RECOVERY_CHARS
from .voice import save_wake, wake_name

MODES = ("off", "wake", "chat", "conversation")
SAVE_KINDS = (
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
)


def read_commands(stream, inbox):
    trial = None
    try:
        # Never pass a prefix of a damaged or oversized message to the client.
        while line := stream.readline(400_001):
            if len(line) > 400_000 or not line.endswith(b"\n"):
                return
            packet = json.loads(line)
            if (
                not isinstance(packet, dict)
                or not isinstance(packet.get("action"), str)
                or not isinstance(packet.get("data"), dict)
            ):
                return
            action, data = packet["action"], packet["data"]
            # Revoke input immediately, even behind a busy controller or a
            # queued start. No user-supplied object is a capture permission.
            if action == "calibrate":
                request = data.get("request")
                if type(request) is not int or request < 1:
                    continue
                op = data.get("op")
                if op == "start":
                    if trial:
                        trial.cancel()
                    trial = data["_trial"] = Trial(request)
                else:
                    # Preserve the clip on Stop. Never replay a control against
                    # a later trial when the controller drains its inbox.
                    if trial and request == trial.request:
                        if op == "stop":
                            trial.stop.set()
                        elif op == "cancel":
                            trial.cancel()
                    continue
            elif trial:
                trial.cancel()
            inbox.put((action, data))
    except (OSError, ValueError):
        pass
    finally:
        if trial:
            trial.cancel()
        inbox.put(None)


def _send(output, event, fields):
    packet = json.dumps({"event": event, **fields}, allow_nan=False).encode() + b"\n"
    try:
        if output.write(packet) != len(packet):
            raise BrokenPipeError
        output.flush()
    except (OSError, ValueError) as exc:
        # A local descriptor or stream closure can race the recording guard.
        raise BrokenPipeError from exc


def publish(event, **fields):
    _send(sys.stdout.buffer, event, fields)


def _same_pipe(fd, original):
    if sys.platform == "win32":
        # Windows reports zero device and inode numbers for every pipe.
        import ctypes
        import msvcrt

        return bool(
            ctypes.windll.kernelbase.CompareObjectHandles(
                ctypes.c_void_p(msvcrt.get_osfhandle(fd)),
                ctypes.c_void_p(msvcrt.get_osfhandle(original)),
            )
        )
    return os.path.sameopenfile(fd, original)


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
    """One session, microphone owner and set of provider counters per room."""

    def __init__(self, *args):
        self.attached = False
        self.draft_version = 0
        self.dictation_version = 0
        self.previous_state = None
        self.last_usage = -1
        self.model_settings = ModelSettings()
        self.turbo_setup = TurboSetup()
        self.room_tools = RoomTools(self)
        self.calibration = Calibration()
        self.output_pipe = None
        self._private_output = None
        self.subjects = {}
        super().__init__(*args)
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
        self.output_pipe = sys.stdout
        # Pin the Electron endpoint before any recording. Never buffer a
        # transcript for a later flush through a possibly redirected stdout.
        self._private_output = os.fdopen(os.dup(sys.stdout.fileno()), "wb", buffering=0)
        # Avoid holding a buffered stdin lock during interpreter shutdown.
        reader = os.fdopen(os.dup(sys.stdin.fileno()), "rb")
        if sys.platform == "win32":
            # The duplicate is the sole command reader. A pending read on
            # the Windows standard input pipe can stall native imports (NumPy)
            # until another command arrives. Keep the pipe off standard input
            # so the reader can still sleep indefinitely between commands.
            with open(os.devnull, "rb") as empty:
                os.dup2(empty.fileno(), sys.stdin.fileno(), inheritable=False)
        Thread(target=read_commands, args=(reader, self.inbox), daemon=True).start()

    def _output_available(self):
        try:
            fd = self.output_pipe.fileno()
            mode = os.fstat(fd).st_mode
            if not (stat.S_ISFIFO(mode) or stat.S_ISSOCK(mode)):
                return False
            return self._private_output is None or (
                sys.stdout is self.output_pipe
                and _same_pipe(fd, self._private_output.fileno())
            )
        except (AttributeError, OSError, ValueError):
            return False

    def _watch_output(self, trial):
        # The Windows venv launcher retains a second writer. Electron won't
        # see EOF if only this worker loses stdout. Check our own endpoint
        # independently of the controller and of incoming microphone blocks.
        # Stop ends capture. The comparison and queued results are still private.
        while not trial.cancelled.wait(0.1) and self.calibration.current is trial:
            if not self._output_available() and self.calibration.current is trial:
                trial.cancel()
                self.inbox.put(None)
                return

    def emit(self, event, **fields):
        if self.attached:
            if event == "calibration" and self.output_pipe is not None:
                # Results can beat the watcher. Even a redirect between the
                # check and the write cannot change the pinned destination.
                if not self._output_available():
                    return self.close()
                if self._private_output is not None:
                    try:
                        return _send(self._private_output, event, fields)
                    except BrokenPipeError:
                        return self.close()
            if event == "dictated":
                self.dictation_version += 1
                fields["id"] = self.dictation_version
            publish(event, **fields)

    def review_voice(self, text, origin, review, status):
        super().review_voice(text, origin, review, status)
        self.draft_version += 1

    def pause(self):
        self.calibration.cancel()
        self.turbo_setup.cancel()
        self.room_tools.reset()
        self.forget_preview()
        self.previous_state = None
        super().pause()
        if self.attached:
            publish("reset")

    def close(self):
        self.calibration.cancel()
        if self._private_output is not None:
            self._private_output.close()
        self.turbo_setup.cancel()
        self.attached = False
        self.previous_state = None
        super().close()

    def display_kind(self):
        review = self.displayed_review[1]
        if review is None or review is not self.current_review():
            return None
        if review is self.native_dialog:
            return "native"
        if review is self.lookup_review:
            return "lookup"
        if review is self.context.dialog:
            return "context"
        return "answer"

    def push_state(self):
        self.calibration.poll(self)
        if self.closed:
            return
        if result := self.model_settings.poll():
            publish("models", **result)
        if result := self.turbo_setup.poll():
            publish("turbo", **result)
        # A revoked capture can close its review. Reflect that in this same update.
        self.room_tools.push(publish)
        review = self.native_dialog
        task = None
        if review:
            p = review.preview
            task = {
                "id": self.review_version,
                "text": (
                    f"Save one task to {p.object_id} · revision {p.revision}\n"
                    f"Share status with {p.recipient}\nDue {p.due}\n\n"
                    f"Title\n{p.title!r}\n\nTask\n{p.body!r}"
                ),
            }

        draft = self.heard.get() if self.heard_origin else ""
        status = self.status.get()
        state = {
            "status": status,
            "busy": (
                self.running_turn is not None and self.running_turn is self.session.turn
            )
            or bool(self.native and not self.native.delivered),
            "dictating": self.dictating,
            "mic": self.mic_label.get(),
            "micName": self.mic_name.get(),
            "mode": self.mic_mode,
            "wakePhrase": self.listener.wake_phrase,
            "level": self.level,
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
            "side": self.side_text,
            "draft": draft,
            "draftId": self.draft_version,
            "display": self.pending_display,
            "displayKind": self.display_kind(),
            "reviewId": self.acknowledged_version(),
            "taskReview": task,
            "reconciliation": self.reconciliation,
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
        panel.on_close = lambda: self.emit("lessonClosed", request=request)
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

    def send_text(self, data):
        text = _text(data)
        mode = data.get("mode")
        if mode not in ("Discuss", "Find", "Save") or not text:
            raise ValueError("Choose an action and enter some text.")
        if self.heard_origin or self.dictating:
            raise ValueError("Finish or discard the spoken draft first.")
        version = data.get("reviewId")
        if (
            mode == "Discuss"
            and self.needs_review_receipt(text)
            and (type(version) is not int or version != self.acknowledged_version())
        ):
            raise ValueError("Check the current preview and enter a fresh reply.")
        if mode == "Save":
            kind = data.get("kind")
            if kind not in SAVE_KINDS:
                raise ValueError("Choose a valid type of memory.")
            self.kind.set(kind)
        self.editor.set(text)
        if mode == "Discuss":
            self.submit_text()
        else:
            previous = self.running_turn
            self.send(mode)
            if self.running_turn is None or self.running_turn is previous:
                raise ValueError(self.status.get())
            self.start_message(text)
            self.dictated, self.dictated_review, self.dictated_origin = "", None, None
            if mode == "Find":
                self.editor.set("")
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
        self.heard.set(value)
        if data.get("choice") == "append":
            self.append_heard()
        elif data.get("choice") == "send":
            self.submit_heard()

    def dispatch(self, action, data):
        if self.closed:
            return
        if action == "calibrate":
            starting = self.output_pipe is not None and data.get("op") == "start"
            if starting and not self._output_available():
                return self.close()
            previous = self.calibration.current
            self.calibration.dispatch(
                self,
                data,
                output_available=self._output_available if starting else None,
            )
            trial = self.calibration.current
            if starting and trial and trial is not previous:
                Thread(target=self._watch_output, args=(trial,), daemon=True).start()
            return
        if getattr(self, "calibration", None):
            self.calibration.cancel()
        if action == "microphone":
            mode = data.get("mode")
            if mode not in MODES:
                raise ValueError("Unknown microphone mode.")
            if mode == "off":
                self.stop_and_cancel()
            elif not self.heard_origin:
                self.mode.current(MODES.index(mode))
                self.change_mode(True)
        elif action == "dictate":
            if self.heard_origin or self.dictating:
                raise ValueError("Finish or discard the spoken draft first.")
            self.editor.set(_text(data))
            self.listen()
        elif action == "discardDictation":
            # The displayed draft can be cleared during another recording.
            # Its ID expires on delivery, and the new onset stays independent.
            if (
                self.dictated
                and type(data.get("id")) is int
                and data["id"] == self.dictation_version
            ):
                self.dictated, self.dictated_review, self.dictated_origin = (
                    "",
                    None,
                    None,
                )
                self.editor.set("")
                if not self.recording_origin:
                    self.context.voice_start = None
        elif action in AUDIO_COMMANDS:
            publish("audio", **audio_command(self, action, data))
        elif action == "turboSetup":
            publish("turbo", **self.turbo_setup.command(data.get("op")))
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
        elif action == "tools":
            self.room_tools.dispatch(data)
        elif action == "toolsBlur":
            self.room_tools.blurred()
        elif action == "answerHidden":
            if (
                type(data.get("id")) is int
                and data["id"] == self.review_version
                and self.display_kind() == "answer"
            ):
                self.room_tools.blurred()
        elif action == "notes":
            self.add_memories.set(
                _flag(data) and not (self.actions.private or self.memory_paused)
            )
        elif action == "shown":
            if (kind := self.display_kind()) and data.get("kind") == kind:
                self.acknowledge(data.get("id"))
        elif action == "taskDecision":
            self.choose_native(data.get("id"), data.get("choice"))
        elif action == "usage" and self.plan_usage:
            import webbrowser

            from .plan_auth import USAGE

            if not webbrowser.open(USAGE):
                raise ValueError("Could not open the usage page in your browser.")
        elif action == "playback" and data.get("command") in (
            "pause",
            "resume",
            "all",
            "restart",
            "last 1",
        ):
            self.playback(data["command"])
        elif action == "models" and not self.practice:
            self.model_settings.start(data)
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
            }.get(action)
            if handler:
                handler()

    def voice_event(self, tag, key, text, *args, **kwargs):
        # A blur may already be waiting behind the previous IPC batch. Apply
        # that bounded snapshot before a transcript can consume a receipt.
        if key in ("voice", "parked"):
            self.receive(limit=self.inbox.qsize())
            if self.closed:
                return
        super().voice_event(tag, key, text, *args, **kwargs)

    def receive(self, timeout=0, *, limit=12):
        """Bound each batch so sustained input cannot starve expiry or cancellation."""
        for index in range(limit):
            try:
                packet = self.inbox.get(timeout=timeout if index == 0 else 0)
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

    def serve(self):
        """Wait for commands between controller ticks and stop on either pipe closing."""
        try:
            while not self.closed:
                self.tick()
                self.push_state()
                delay = 0.05
                if self.next_sample:
                    delay = min(delay, max(0, self.next_sample[0] - time.monotonic()))
                self.receive(delay)
        except BrokenPipeError:
            pass
        finally:
            self.close()
