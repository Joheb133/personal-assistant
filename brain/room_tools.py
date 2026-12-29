"""Electron controls for invited capture, one-use reviews and background tasks."""

import re
from base64 import b64encode
from uuid import uuid4

from . import research, windows
from .spoken_draft import QUESTION_CHARS

INTERVALS = (30, 45, 60, 90, 120)


def _text(data):
    text = data.get("text")
    if not isinstance(text, str) or "\0" in text or len(text) > QUESTION_CHARS:
        raise ValueError("Check the question and its length.")
    return text.strip()


def _flag(data, key):
    if type(data.get(key)) is not bool:
        raise ValueError("Choose on or off.")
    return data[key]


def _available(ui):
    return bool(ui.context.enabled and not ui.actions.unavailable_reason("screen"))


class RoomTools:
    """Only controller-owned objects can be selected. Never accept a URL or HWND."""

    def __init__(self, ui):
        self.ui = ui
        self.reset()

    def reset(self):
        self.panel = self.last_state = self.last_review = None
        self.choices = {}
        self.work = self.work_id = None

    def close_capture(self):
        ui = self.ui
        self.panel = None
        self.choices.clear()
        ui.choices.clear()
        ui.shortcuts.set(False)
        ui.context.toggle_shortcuts()
        if ui.session.window or ui.context.pending or ui.context.token:
            ui.stop_screen()

    def blurred(self):
        ui = self.ui
        # Replace the actual review identity too. An utterance already being
        # transcribed or held as a draft must not survive the loss of focus.
        if ui.lookup_window is not None:
            ui.edit_lookup(ui.lookup_window)
        elif ui.context.pending:
            ui.context.preview(ui.context.pending)
        elif ui.current_review() is not None:
            ui.clear_displayed_review()
            ui.display_review()

    def push(self, publish):
        ui = self.ui
        enabled = _available(ui)
        active = bool(ui.session.window or ui.shortcuts.get())
        if not enabled and (active or self.choices):
            self.close_capture()
            active = False
        if active and not self.panel:
            # Spoken invitations and opt-in shortcuts also need visible controls.
            self.panel = uuid4().hex
        frame = ui.frame.current() - 1
        state = {
            "reviewed": ui.review_version
            if ui.displayed_review[2] is not None and ui.displayed_review[1] is not None
            else None,
            "enabled": enabled,
            "panel": self.panel,
            "screen": ui.screen.get(),
            "active": active,
            "shortcuts": ui.shortcuts.get(),
            "frames": ui.frames_enabled.get(),
            "audio": ui.audio_enabled.get(),
            "transcript": ui.dialogue_enabled.get(),
            "seconds": ui.window_seconds.get(),
            "windows": [
                {"id": key, "label": f"{w.executable} · {w.title}"}
                for key, w in self.choices.items()
            ],
            "attachments": [
                {
                    "id": f.attachment,
                    "label": f"{f.timestamp.astimezone():%H:%M:%S} · {f.origin}",
                }
                for f, _ in ui.session.frames
            ],
            "selected": ui.frame_ids[frame] if 0 <= frame < len(ui.frame_ids) else "",
            "pair": bool(ui.cloud and ui.chat and getattr(ui.chat, "quick", None)),
            "research": bool((ui.text_chat or ui.chat) and research.available()),
            "work": self._result(),
        }
        if self.last_state != state:
            self.last_state = state
            publish("tools", **state)
        self._preview(publish)

    def _preview(self, publish):
        ui = self.ui
        _, shown, _ = ui.displayed_review
        kind = None
        if shown is not None and shown is ui.current_review():
            if shown is ui.context.dialog and ui.context.pending:
                kind = "context"
            elif ui.lookup_window is not None and shown is ui.lookup_review:
                kind = "lookup"
        key = (kind, ui.review_version) if kind else None
        if self.last_review == key:
            return
        self.last_review = key
        if not kind:
            publish("toolReview", kind=None)
            return
        if kind == "context":
            review = ui.context.pending
            _, cloud, model = review.recipient
            details = {
                "question": review.question,
                "label": review.label,
                "image": b64encode(review.image).decode("ascii")
                if review.image
                else "",
            }
        else:
            cloud, model = ui.cloud, ui.lookup_model or ""
            details = {"topic": ui.lookup_window, "limit": research.QUERY_LIMIT}
        publish(
            "toolReview",
            kind=kind,
            id=ui.review_version,
            recipient=("OpenAI · " if cloud else "Local model · ") + model,
            **details,
        )

    def _result(self):
        job = self.ui.work_window
        if job is not self.ui.coordinator.work:
            job = None
        if self.work is not job:
            self.work = job
            self.work_id = uuid4().hex if job else None
        if job:
            return {
                "id": self.work_id,
                "text": job.display(),
                "readable": bool(job.answer),
                "sources": [s.title for s in job.sources],
            }

    def _review(self, op, data):
        ui = self.ui
        review = ui.current_review()
        _, shown, when = ui.displayed_review
        if (
            type(data.get("id")) is not int
            or data["id"] != ui.review_version
            or not review
            or shown is not review
        ):
            raise ValueError("That review has changed. Check the current preview.")
        if op == "cancel":
            if review is ui.context.dialog:
                ui.context.cancel_review()
            elif ui.lookup_window is not None and review is ui.lookup_review:
                ui.close_lookup()
            return
        if op == "edit" and ui.lookup_window is not None and review is ui.lookup_review:
            # Empty topic means editing. No decision is accepted until the
            # replacement text gets a new identity and a focused display.
            value = _text(data)
            if len(value) > research.QUERY_LIMIT:
                raise ValueError("Enter a shorter Wikipedia topic.")
            ui.edit_lookup(" ".join(value.split()))
            return
        if when is None or ui.sync_memory():
            raise ValueError("Review this request again first.")
        if op == "use" and review is ui.context.dialog:
            ui.context.approve()
        elif (
            op == "search"
            and ui.lookup_window is not None
            and review is ui.lookup_review
        ):
            if not research.available() or not (ui.text_chat or ui.chat):
                ui.close_lookup()
                raise ValueError("Wikipedia research is unavailable.")
            ui.submit_lookup()
        else:
            raise ValueError("Check which request you are reviewing.")

    def _work(self, op, data):
        ui, work = self.ui, self.work
        if (
            not work
            or work is not ui.work_window
            or work is not ui.coordinator.work
            or self.work_id != data.get("id")
        ):
            raise ValueError("Reopen the current result.")
        if op == "dismiss":
            ui.work_window = None
        elif op == "read" and work.answer:
            ui.task("read_work", aloud=True)
        elif op == "article":
            import webbrowser

            index = data.get("index")
            if (
                type(index) is int
                and 0 <= index < len(work.sources)
                and research.available()
            ):
                url = work.sources[index].url
                if re.fullmatch(
                    r"https://en\.wikipedia\.org/\?curid=[1-9][0-9]{0,18}", url
                ):
                    webbrowser.open(url)
                    return
            raise ValueError("This source is unavailable.")

    def dispatch(self, data):
        ui = self.ui
        op = data.get("op")
        if op in ("cancel", "use", "search", "edit"):
            return self._review(op, data)
        if op in ("read", "article", "dismiss"):
            return self._work(op, data)
        if op == "results":
            if not ui.sync_memory():
                ui.show_work()
        elif op in ("side", "think", "pair", "review", "experiment"):
            if ui.heard_origin:
                raise ValueError("Review or discard the spoken draft first.")
            text = _text(data)
            ui.editor.set(text)
            if op == "experiment":
                ui.experiment()
            else:
                if op == "pair" and not (
                    ui.cloud and ui.chat and getattr(ui.chat, "quick", None)
                ):
                    ui.discard_proposals()
                    raise ValueError("Choose a second model first.")
                if op == "review" and not (ui.text_chat or ui.chat):
                    ui.discard_proposals()
                    raise ValueError("Choose a discussion model first.")
                ui.task(op)
        elif op == "open":
            if not self.panel:
                self.panel = uuid4().hex
        elif op == "close":
            self.close_capture()
        else:
            self._capture(op, data)

    def _capture(self, op, data):
        ui = self.ui
        if not self.panel or self.panel != data.get("panel"):
            raise ValueError("Reopen the window controls.")
        if op in ("deselect", "stop"):
            if op == "stop":
                ui.shortcuts.set(False)
                ui.context.toggle_shortcuts()
            ui.stop_screen()
            return
        if not _available(ui):
            self.close_capture()
            raise ValueError("Desktop capture is disabled in this session.")
        if op == "list":
            self.choices.clear()
            ui.choices.clear()
            ui.list_windows()
            if not ui.choices:
                ui.status.set("No allowed windows found.")
            self.choices = {uuid4().hex: w for w in ui.choices}
        elif op == "options":
            ui.stop_screen()
            seconds = data.get("seconds")
            if type(seconds) is not int or seconds not in INTERVALS:
                raise ValueError("Choose a replay length from the list.")
            frames, audio, transcript = (
                _flag(data, k) for k in ("frames", "audio", "transcript")
            )
            ui.window_seconds.set(seconds)
            ui.frames_enabled.set(frames)
            ui.audio_enabled.set(audio)
            ui.dialogue_enabled.set(transcript)
        elif op == "shortcuts":
            ui.shortcuts.set(_flag(data, "on"))
            ui.context.toggle_shortcuts()
        elif op in ("watch", "snapshot"):
            window = self.choices.get(data.get("id"))
            if (
                not window
                or windows.identify(window.handle, ui.session.excluded) != window
            ):
                ui.stop_screen()
                self.choices.clear()
                raise ValueError("List windows and select a current window.")
            ui.snapshot(op == "watch", window=window)
        elif op == "frame":
            ui.refresh_frames()
            key = data.get("id")
            ui.context.cancel_review()
            ui.speech_source_changed()
            if key != "" and key not in ui.frame_ids:
                ui.frame.current(0)
                raise ValueError("Frame expired. Select a current frame.")
            ui.frame.current(0 if not key else ui.frame_ids.index(key) + 1)
        else:
            raise ValueError("Unknown desktop tool.")
