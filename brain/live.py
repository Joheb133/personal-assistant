"""Headless Windows controller for the Electron study room."""

import argparse
import io
import os
import queue
import sys
import time
from copy import copy
from dataclasses import dataclass, replace
from datetime import timedelta
from functools import partial
from threading import Event, Thread

from . import client_actions, coordinator, guide_lookup, research
from . import windows as win
from .capabilities import PlayerChoice
from .conversation import Conversation, Plan
from .desktop_context import DesktopContext
from .intents import (
    BACKGROUND_STOPS,
    MIC_STOPS,
    PRIVACY_STOPS,
    SCREEN_APPROVALS,
    SEARCH_APPROVALS,
    control_phrase,
    help_request,
    intent,
    isolated_control,
    memory_request,
    review_reply,
)
from .lesson import Exchange
from .live_session import (
    LiveSession,
    LocalChat,
    Observation,
    VoiceWarmup,
    respond,
)
from .memory_controls import MODE_CHANGES
from .playback import playback_command
from .provider_budget import BudgetError, ProviderBudget
from .spoken_draft import QUESTION_CHARS, RECOVERY_CHARS
from .voice import Listener, Speaker, configured_wake


@dataclass
class Value:
    """A session setting shared with controller collaborators."""

    value: str | bool | int

    def get(self):
        return self.value

    def set(self, value):
        self.value = value


@dataclass
class Selection:
    index: int = 0

    def current(self, index=None):
        if index is not None:
            self.index = index
        return self.index


@dataclass(frozen=True)
class _SpeechOrigin:
    at: float
    source: tuple
    review: bool


@dataclass(frozen=True, eq=False)
class _ReviewToken:
    """Unique per display. Retain only player vocabulary for stale local replies."""

    players: frozenset[PlayerChoice]


def _player_choices(*prompts):
    for prompt in prompts:
        if isinstance(prompt, PlayerChoice):
            yield prompt
        elif isinstance(prompt, _ReviewToken):
            yield from prompt.players


def _shared_review(first, second):
    # Combining drafts can only narrow permission. Neither an edit nor a
    # second dictation can confer authority on words from a different prompt.
    if first is second:
        return first
    return _ReviewToken(frozenset(_player_choices(first, second)))


def _desktop_decision(text, *prompts):
    """Keep exact prompt replies local, including a previous player choice."""
    if control_phrase(text) in ("interrupt", "stop answering"):
        return "cancel"
    if isolated_control(text):
        return review_reply(text) or "local"
    if any(prompt.match(text) is not None for prompt in _player_choices(*prompts)):
        return "player"


def identify(hwnd, excluded=()):
    return win.identify(hwnd, excluded)


def windows(excluded=()):
    import pywintypes
    import win32gui

    choices = []

    def collect(hwnd, _):
        try:
            window = identify(hwnd, excluded)
            if window:
                choices.append(window)
        except pywintypes.error:
            pass
        return True

    win32gui.EnumWindows(collect, None)
    return choices


def grab(hwnd):
    if os.getenv("AI_TEACHER_CAPTURE") == "wgc":
        return win.graphics_grab(hwnd)
    import ctypes
    from ctypes import wintypes

    import win32gui
    from PIL import Image

    # Ask the selected application to render its client area into a private
    # bitmap. Never fall back to reading the desktop behind a covered window.
    _, _, width, height = win32gui.GetClientRect(hwnd)
    if not (0 < width * height <= 40_000_000):
        raise ValueError("Invalid window dimensions")
    render = ctypes.windll.user32.PrintWindow
    render.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    render.restype = wintypes.BOOL
    handle = win32gui.GetDC(hwnd)
    target = bitmap = None
    try:
        target = win32gui.CreateCompatibleDC(handle)
        bitmap = win32gui.CreateCompatibleBitmap(handle, width, height)
        win32gui.SelectObject(target, bitmap)
        read = ctypes.windll.gdi32.GetBitmapBits
        read.argtypes = [wintypes.HBITMAP, wintypes.LONG, ctypes.c_void_p]
        data = ctypes.create_string_buffer(width * height * 4)
        # PW_RENDERFULLCONTENT helps accelerated apps. Older windows may
        # instead require plain PW_CLIENTONLY to handle WM_PRINTCLIENT.
        for flags in (3, 1):
            if not render(hwnd, target, flags):
                continue
            if read(int(bitmap), len(data), data) != len(data):
                raise ValueError("Unsupported window pixel format")
            image = Image.frombytes("RGB", (width, height), data.raw, "raw", "BGRX")
            if any(lo != hi for lo, hi in image.getextrema()):
                break
            image.close()
        else:
            raise ValueError("The selected window returned a blank frame")
    finally:
        if target:
            win32gui.DeleteDC(target)
        win32gui.ReleaseDC(hwnd, handle)
        if bitmap:
            win32gui.DeleteObject(bitmap)
    with image:
        image.thumbnail((1440, 900))
        data = io.BytesIO()
        image.save(data, format="JPEG", quality=85)
        return data.getvalue()


class Client:
    def __init__(self, service, chat, excluded, text_chat=None):
        self.service, self.chat = service, chat
        self.closed = False
        self.cloud = getattr(chat, "cloud", False) is True
        self.text_chat = text_chat
        self.warmup = VoiceWarmup()
        self.session = LiveSession(excluded)
        self.running_turn = None
        self.conversation = Conversation(service)
        self.context = DesktopContext(self)
        self.capture_frames = True
        self.mic_mode = "off"
        self.dictating = False
        self.actions = client_actions.new_dispatcher(
            service,
            session=self,
            handlers={
                "screen": self.context.handle,
                "media_control": self.context.media_handler(self.session.turn),
            },
            available={
                "screen": lambda: self.context.enabled,
                "media_control": win.media_available,
            },
        )
        self.last_user = ""
        self.control_reply = False
        self.native = self.native_dialog = self.native_onset = None
        self.messages = queue.Queue()
        self.results = queue.Queue()
        self.coordinator = coordinator.Coordinator(
            self.results.put, budget=getattr(text_chat or chat, "budget", None)
        )
        self.work_window = None
        self.lookup_window = self.lookup_review = self.lookup_provider = None
        self.lesson_exchange = self.lesson_panel = None
        self.lesson_mode = "manual"
        self.memory_state = (
            service.memory_state() if hasattr(service, "memory_state") else None
        )
        self.discussion_sources = {}
        self.voice_events = queue.Queue()
        self.voice_epoch = self.recording_epoch = object()
        self.interrupted_at = float("-inf")
        self.source_changed_at = float("-inf")
        self.recording_origin = self.heard_origin = self.dictated_origin = None
        self.append_draft = self.voice_submission = None
        self.displayed_review = (None, None, 0)
        self.retired_players = {}
        self.pending_display = None
        self.review_version = 0
        self.speaker = Speaker(
            lambda err: self.voice_events.put((self.speaker.stop, "sound_error", err))
        )
        self.listener = Listener(self.queue_voice)
        self.listener.playing = self.speaker.speaking
        self.draft = None
        self.dictated, self.reply = "", ""
        self.next_sample = None
        self.capture_stopped = Event()
        self.frame_ids = []
        self.choices = []
        practice = os.getenv("AI_TEACHER_PRACTICE") == "1"
        self.practice = practice
        if not practice:
            self.listener.wake_phrase = configured_wake()
        self.picker = Selection(-1)
        self.frame = Selection()
        self.mode = Selection()
        self.mic_activity = time.monotonic()
        self.screen = Value("Screen off")
        self.mic_label = Value("Microphone off")
        self.mic_name = Value("")
        self.level = 0
        self.editor = Value("")
        self.kind = Value("note")
        self.speak = Value(False)
        self.review = Value(False)
        self.add_memories = Value(False)
        self.preload = Value(os.getenv("AI_TEACHER_VOICE_WARMUP") == "1")
        self.terms = Value("")
        self.heard = Value("")
        self.dictated_review = self.heard_review = self.recording_review = None
        self.status = Value("Ready")
        self.previous_verified = 0
        self.previous_unknown = False
        self.reconciliation = ""
        self.offer_id = self.weekly_id = None
        self.weekly_title = Value("")
        self.plan_usage = None
        if self.cloud and isinstance(getattr(chat, "budget", None), ProviderBudget):
            self.plan_usage = chat.budget.usage
        self.playback_status = Value("")
        self.waiting_cue = Value("Off")
        self.work_status = Value("")
        self.side_text = ""
        self.shortcuts = Value(False)
        self.frames_enabled = Value(True)
        self.audio_enabled = Value(False)
        self.dialogue_enabled = Value(False)
        self.window_seconds = Value(60)

    def emit(self, event, **fields):
        """The room consumes display events. Never store a second transcript here."""

    def submit_text(self):
        text = self.editor.get().strip()
        if self.dictated and len(text) > QUESTION_CHARS:
            self.status.set(
                f"Shorten the draft to {QUESTION_CHARS:,} characters. Nothing sent."
            )
            return
        if text:
            self.send()
            self.dictated, self.dictated_review, self.dictated_origin = "", None, None
            self.editor.set("")
        else:
            self.discard_proposals()

    def start_message(self, text):
        self.emit("question", text=text)

    def dismiss_side(self):
        self.discard_proposals()
        self.coordinator.cancel_side()
        self.speaker.suspend()
        self.show_side("")

    def show_side(self, text):
        self.side_text = text

    def close_task_windows(self):
        self.work_window = None
        self.close_lookup()

    def close_lookup(self):
        if (
            self.lookup_review is not None
            and self.displayed_review[1] is self.lookup_review
        ):
            self.clear_displayed_review()
        self.lookup_window = self.lookup_review = self.lookup_provider = None
        self.lookup_model = None

    def review_lookup(self, query):
        review = self.current_review()
        self.discard_proposals()
        if _desktop_decision(query, review):
            self.status.set("Cancelled. Enter a public search topic.")
            return
        if not research.available():
            self.status.set("Online research disabled in this session.")
            return
        self.close_task_windows()
        provider = self.text_chat or self.chat
        if not provider:
            self.status.set("Select a discussion model before searching Wikipedia.")
            return
        self.lookup_provider = provider
        self.lookup_model = getattr(provider, "model", None)
        self.lookup_expires = time.monotonic() + 60
        self.edit_lookup(" ".join(query.split()))

    def edit_lookup(self, topic):
        if self.lookup_provider is None:
            return
        self.lookup_window = topic
        self.lookup_review = object()
        self.display_review()

    def submit_lookup(self):
        if self.lookup_window is None:
            return
        provider = self.text_chat or self.chat
        _, shown, when = self.displayed_review
        if (
            when is None
            or shown is not self.lookup_review
            or self.current_review() is not shown
            or time.monotonic() >= self.lookup_expires
            or not research.available()
            or provider is not self.lookup_provider
            or getattr(provider, "model", None) != self.lookup_model
        ):
            self.close_lookup()
            self.status.set("Review changed or expired. Nothing sent.")
            return
        topic = self.lookup_window.strip()
        if not 0 < len(topic) <= research.QUERY_LIMIT:
            self.status.set("Enter a shorter, nonempty topic.")
            return
        self.close_lookup()
        self.task("research", topic)

    def show_work(self, *, refresh=False):
        if not refresh:
            self.discard_proposals()
        self.work_window = work = self.coordinator.work
        if not work:
            self.status.set("No background task.")
        elif work.answer:
            self.coordinator.read_work()

    def task(self, action, query=None, *, aloud=False):
        if self.sync_memory():
            self.status.set("Saved context changed. Start a fresh task.")
            return
        # A task is a different submission even if validation fails. It can
        # neither answer a preview nor turn a local decision into a new topic.
        review = self.current_review()
        # A player choice in the editor can outlive the prompt it answered.
        # Explicit queries (for example a reviewed lookup) have their own source.
        origin = self.dictated_review if query is None and self.dictated else None
        self.discard_proposals()
        coord = self.coordinator
        coord.listening = False
        if action == "continue" and not self.check_native():
            return
        if query is None:
            query = self.editor.get().strip()
        if action in ("side", "think", "research", "pair", "review"):
            if _desktop_decision(query, review, origin):
                self.status.set("Cancelled. Enter a question to start a task.")
                return
            if help_request(query):
                self.send(spoken=query)
                return
        if action == "review":
            self.review_lookup(query)
            return
        if action == "drop":
            self.interrupt()
            self.status.set("Answer stopped.")
            return
        if action in ("side", "think", "research", "pair"):
            chat = self.text_chat or self.chat
            if action == "research" and not chat:
                self.status.set("Select a discussion model before searching Wikipedia.")
                return
            try:
                coord.begin(
                    action,
                    query,
                    self.conversation,
                    lambda: chat,
                    history=tuple(self.session.history),
                    context=coord.context(self.speaker),
                    pair_model=self.chat if self.cloud else None,
                )
            except ValueError as exc:
                self.status.set(str(exc))
                return
            if action in ("side", "pair"):
                self.speaker.suspend()
                self.show_side(coord.side.display())
                if coord.side.finished and self.speak.get():
                    self.speaker.aside(coord.side.answer)
            if action != "side":
                self.close_task_windows()
                self.work_status.set(
                    "Researching…"
                    if action == "research"
                    else "Thinking in background…"
                )
            return
        if action == "cancel_work":
            if coord.side and coord.side.paired:
                self.show_side("")
            self.close_task_windows()
            self.work_status.set("")
        message = coord.control(action, self.speaker, self.speak.get() or aloud)
        if action == "continue":
            self.show_side("")
        if action == "read_work" and coord.work and coord.work.answer:
            if not aloud:
                self.show_work()
            message = "Background answer ready."
        self.playback_status.set(message)

    def task_result(self, result):
        coord = self.coordinator
        if not coord.accept(result):
            return
        job = result.job
        if job.kind == "side":
            self.show_side(job.display())
            if job.answer and self.speak.get() and not coord.listening:
                self.speaker.aside(job.answer)
        else:
            self.work_status.set(job.error or "Ready · open Results")
            if self.work_window is not None:
                self.show_work(refresh=True)

    def playback(self, command):
        self.discard_proposals()
        if not self.check_native():
            return
        self.coordinator.cancel_side()
        self.coordinator.listening = False
        self.playback_status.set(self.speaker.replay(command))

    def apply_wake(self, phrase):
        self.listener.wake_phrase = phrase

    def set_terms(self):
        self.discard_proposals()
        try:
            self.listener.set_terms(
                [s.strip() for s in self.terms.get().split(",") if s.strip()]
            )
            self.status.set("Session spellings updated")
        except ValueError as exc:
            self.status.set(str(exc))

    def discard_heard(self):
        self.heard_review = self.heard_origin = self.append_draft = None
        self.heard.set("")

    def speech_source_changed(self):
        self.source_changed_at = time.monotonic()
        if self.recording_origin or self.heard_origin:
            self.stop_and_cancel()
            self.status.set("Source changed. Draft discarded and microphone off.")

    def speech_source(self):
        index = self.frame.current() - 1
        frame = self.frame_ids[index] if 0 <= index < len(self.frame_ids) else None
        return (
            self.session.id,
            self.session.window,
            self.context.token,
            self.capture_stopped,
            frame,
        )

    def valid_speech(self, origin):
        if origin is None:
            return True
        self.refresh_frames()
        if origin.at > self.source_changed_at and origin.source == self.speech_source():
            return True
        self.stop_and_cancel()
        self.status.set("Source changed or expired. Nothing sent. Please speak again.")
        return False

    def review_voice(self, text, origin, review, status):
        self.mode.current(0)
        self.change_mode()
        self.discard_heard()
        self.heard_origin = origin
        self.heard_review = review
        self.heard.set(text)
        self.status.set(status)

    def append_heard(self):
        text = self.heard.get().strip()
        origin = self.heard_origin
        if not origin or not self.valid_speech(origin):
            return
        if len(text) > QUESTION_CHARS:
            self.status.set("Shorten the draft before continuing.")
            return
        review = self.heard_review
        self.discard_heard()
        self.listen()
        self.append_draft = (text, origin, review)
        self.status.set("Continue speaking · review before sending")

    def discard_review(self):
        self.discard_proposals()
        self.discard_heard()
        if self.check_native():
            self.coordinator.empty(self.speaker, self.speak.get())

    def current_review(self):
        if self.native_dialog:
            return self.native_dialog
        if self.lookup_window is not None:
            return self.lookup_review
        return self.context.dialog or self.actions.pending or self.actions.players

    def display_review(self):
        """A speech onset can only answer a review acknowledged after rendering."""
        review = self.current_review()
        if review is self.displayed_review[1]:
            return
        self.clear_displayed_review()
        if review is None:
            return
        token = _ReviewToken(frozenset(_player_choices(review)))
        self.review_version += 1
        self.displayed_review = (token, review, None)
        self.pending_display = self.review_version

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

    def acknowledged_version(self):
        _, shown, when = self.displayed_review
        if shown is not None and shown is self.current_review() and when is not None:
            return self.review_version

    def clear_displayed_review(self):
        self.pending_display = None
        _, prompt, _ = self.displayed_review
        if isinstance(prompt, PlayerChoice) and not self.listener.stop.is_set():
            # The microphone may already have the answer, even if the
            # detector has yet to report an utterance. Keep only the latest
            # retirement for each set of names within this listen.
            self.retired_players[prompt.options] = (time.monotonic(), prompt)
        self.displayed_review = (None, None, 0)

    def speech_review(self, captured=None):
        """Return the exact receipt or an unmatchable token for an unseen prompt."""
        token, shown, when = self.displayed_review
        current = self.current_review()
        if (
            shown is current
            and when is not None
            and (captured is None or captured > when)
        ):
            return token
        return _ReviewToken(frozenset(_player_choices(shown, current)))

    def stale_decision(self, text, review):
        current = self.speech_review()
        if review is current or not _desktop_decision(text, review, current):
            return False
        self.discard_review()
        self.status.set("The review changed. Ask again for a new prompt.")
        return True

    def needs_review_receipt(self, text):
        current = self.current_review()
        if current is None or control_phrase(text) in (
            *MIC_STOPS,
            *PRIVACY_STOPS,
            *BACKGROUND_STOPS,
        ):
            return False
        # Dispatcher.prepare advances a sequence on both "no" and "skip".
        # Only an outright cancellation can retire it without a receipt.
        if reply := review_reply(text):
            return reply != "cancel"
        if isinstance(current, PlayerChoice):
            return current.match(text) is not None
        return text.casefold().strip(".!? ") in (*SCREEN_APPROVALS, *SEARCH_APPROVALS)

    def submit_heard(self):
        text = self.heard.get().strip()
        # A corrected local stop is independent of the prompt visible at onset.
        if self.immediate_control(control_phrase(text)):
            self.discard_heard()
            return
        if len(text) > QUESTION_CHARS:
            self.status.set(
                f"Shorten the draft to {QUESTION_CHARS:,} characters. Nothing sent."
            )
            return
        if not self.valid_speech(self.heard_origin):
            return
        if self.stale_decision(text, self.heard_review):
            return
        if text:
            if self.heard_origin:
                self.context.voice_start = self.heard_origin.at
            self.discard_heard()
            self.send("Discuss", spoken=text, reviewed_voice=True)
        else:
            self.discard_review()

    def write(self, text, clear=False):
        if clear:
            self.offer_id = self.weekly_id = None
        self.emit("answer", text=text, clear=clear)

    def list_windows(self):
        if not self.prepare_capture():
            return
        self.choices = [
            w
            for w in (
                windows(self.session.excluded) if self.session.excluded else windows()
            )
            if w.executable.casefold() not in self.session.excluded
        ]
        self.picker.current(-1)

    def stop_screen(self):
        self.speech_source_changed()
        self.actions.cancel_pending()
        self.capture_stopped.set()
        self.context.clear()
        self.next_sample = None
        self.session.clear_frames()
        self.screen.set("Screen off")
        self.refresh_frames()

    def prepare_capture(self):
        self.stop_screen()
        if not self.context.enabled or self.actions.unavailable_reason("screen"):
            self.status.set("Desktop capture is disabled in this session.")
            return False
        return True

    def snapshot(self, watch=False, *, window=None, options=None):
        if not self.prepare_capture():
            return False
        if window is None:
            if not 0 <= self.picker.current() < len(self.choices):
                self.status.set("List windows and explicitly select one.")
                return False
            window = self.choices[self.picker.current()]
        try:
            self.session.select(window)
            context = self.context
            context.last_request = time.monotonic()
            self.session.ttl = timedelta(
                seconds=min(45, self.window_seconds.get()) if watch else 45
            )
            self.capture_frames = True
            if watch:
                if options is None:
                    options = {
                        "frames": self.frames_enabled.get(),
                        "audio": self.audio_enabled.get(),
                        "transcript": self.dialogue_enabled.get(),
                    }
                self.capture_frames = options["frames"]
                context.replay.seconds = self.window_seconds.get()
                context.token = context.replay.start(
                    window,
                    frames=self.capture_frames,
                    audio=options["audio"],
                    transcript=options["transcript"],
                )
        except (ValueError, OSError) as exc:
            self.stop_screen()
            self.status.set(str(exc))
            return False
        self.capture_stopped = Event()
        self.screen.set("Opening " + window.executable + "…")
        if self.capture_frames:
            self.next_sample = (time.monotonic() + 0.025, partial(self.sample, watch))
        return True

    def sample(self, watch):
        window, started = self.session.window, self.session.clock()
        stopped = self.capture_stopped
        self.sample_time = time.monotonic()
        excluded = self.session.excluded
        resolve = (lambda hwnd: identify(hwnd, excluded)) if excluded else identify
        results = queue.SimpleQueue()

        def capture():
            try:
                results.put(
                    LiveSession.capture(
                        window, resolve, grab, lambda: not stopped.is_set()
                    )
                )
            except Exception as exc:  # noqa: BLE001 - handle driver and OS errors in the UI
                results.put(ValueError(str(exc)))

        def check():
            if stopped.is_set():
                return
            if results.empty():
                self.next_sample = (time.monotonic() + 0.05, check)
                return
            self.next_sample = None
            self.finish_sample(watch, window, started, results.get())

        Thread(target=capture, daemon=True).start()
        check()

    def finish_sample(self, watch, window, started, image):
        try:
            if isinstance(image, Exception):
                raise image
            self.session.store_frame(window, started, image)
            self.refresh_frames()
            if watch:
                replay = self.context.replay
                replay.frame(self.context.token, window, self.sample_time, image)
                delay = replay.delay_ms(time.monotonic() - self.sample_time)
                self.next_sample = (
                    time.monotonic() + delay / 1000,
                    partial(self.sample, True),
                )
            else:
                self.screen.set("Snapshot · " + window.executable + " · held for 45 s")
                if self.context.question:
                    question, self.context.question = self.context.question, None
                    result = self.context.snapshot_ready(self.frame_ids[-1], question)
                    self.status.set(result.text)
                    self.write("\n" + result.text)
                else:
                    self.speech_source_changed()
                    self.frame.current(len(self.frame_ids))
        except Exception as exc:  # noqa: BLE001 - stop all capture on adapter errors
            self.stop_screen()
            self.status.set(f"Capture stopped. {exc}")

    def refresh_frames(self):
        self.session.expire()
        ids = [f.attachment for f, _ in self.session.frames]
        if ids == self.frame_ids:
            return
        prior = self.frame.current() - 1
        selected = self.frame_ids[prior] if 0 <= prior < len(self.frame_ids) else None
        self.frame_ids = ids
        self.frame.current(ids.index(selected) + 1 if selected in ids else 0)
        if selected and selected not in ids:
            self.speech_source_changed()
            self.status.set("Frame expired. Select a current frame.")
        if not ids and self.next_sample is None:
            self.screen.set("Screen off")

    def toggle_speech(self):
        self.actions.cancel_pending()
        result = self.actions.execute("read_aloud", {"enabled": self.speak.get()})
        if result.status != "done":
            self.speak.set(self.actions.read_aloud)
            self.status.set(result.text)
            return
        if self.speak.get():
            self.speaker.warm()
        else:
            self.speaker.replay("pause")

    def change_mode(self, event=None):
        self.dictating = False
        self.native_onset = self.recording_review = None
        self.recording_origin = self.append_draft = None
        self.retired_players.clear()
        self.mic_activity = time.monotonic()
        mode = ("off", "wake", "chat", "conversation")[self.mode.current()]
        self.mic_mode = mode
        self.mic_name.set("")
        if mode == "off":
            if event is not None:
                self.discard_proposals()
            self.level = 0
            self.warmup.cancel()
        else:
            self.discard_heard()
        if mode in ("wake", "conversation"):
            self.speaker.wake_cue(prepare=True)
        self.listener.start(mode)
        self.mic_label.set("Microphone off" if mode == "off" else "Starting mic...")
        if mode != "off":
            self.status.set("Use headphones · Ctrl+Shift+M to stop the mic")

    def cancel_request(self):
        # Leave the chosen microphone mode alone, but retire both queued
        # events and a recognition still in progress at the time of Interrupt.
        self.interrupted_at = time.monotonic()
        self.voice_epoch = object()
        self.native_onset = self.recording_review = None
        self.recording_origin = self.append_draft = None
        self.listener.rearm.set()
        if self.mode.current() == 0:
            # One-shot dictation has no later ready event to reset the label.
            self.change_mode()
        self._cancel_turn()

    def _cancel_turn(self):
        effects = self.interrupt()
        self.discard_proposals()
        self.status.set("Interrupted" + (" · " + effects if effects else ""))

    def stop_and_cancel(self):
        # Internal mode changes and typed turns also call stop().
        self.stop()
        self.discard_proposals()

    def immediate_control(self, key):
        """These stops apply even during speech review or after a turn ended."""
        if key in MIC_STOPS:
            self.stop_and_cancel()
        elif key in PRIVACY_STOPS:
            self.pause()
        elif key in BACKGROUND_STOPS:
            self.task("cancel_work")
        else:
            return False
        return True

    def discard_proposals(self):
        if self.lesson_panel:
            self.lesson_panel.close()
        # A replacement must retire a native preview too, including one the
        # worker has offered before the renderer receives it.
        if self.native and self.native.review:
            self.interrupt()
        self.clear_displayed_review()
        self.actions.cancel_pending()
        if self.lookup_window is not None:
            self.close_lookup()
        self.context.cancel_review()
        self.context.question = None

    def interrupt(self):
        if self.lesson_panel:
            self.lesson_panel.close()
        effects = ""
        if self.native:
            from .desktop_turn import save_status

            verified, unknown = self.native.cancel()
            effects = save_status(verified, unknown)
            if effects:
                # The next turn can replace the status immediately. Keep only
                # counts and a warning, separate from transcript and playback.
                self.previous_verified += verified
                self.previous_unknown |= unknown
                summary = save_status(self.previous_verified, self.previous_unknown)
                self.reconciliation = "Earlier turns · " + summary
        self.context.clip_stop.set()
        self.coordinator.end_turn()
        self.show_side("")
        self.session.interrupt()
        self.running_turn = None
        self.speaker.cancel()
        if self.native:
            self.close_native_review()
            # Local replay must never become the next model's playback hint.
            if self.native.delivered:
                self.speaker.reply = self.speaker.marker = None
                self.reply = ""
                self.emit("retireNative")
            self.native = None
        return effects

    def stop(self, *, keep_work=False):
        effects = self.interrupt()
        if (
            not keep_work
            and self.coordinator.work
            and not self.coordinator.work.finished
        ):
            self.coordinator.cancel_work()
            self.close_task_windows()
            self.work_status.set("Task cancelled.")
        self.discard_heard()
        self.mode.current(0)
        self.change_mode()
        self.status.set("Stopped" + (" · " + effects if effects else ""))

    def pause(self):
        self.clear_displayed_review()
        self.stop()
        self.previous_verified = 0
        self.previous_unknown = False
        self.reconciliation = ""
        self.coordinator.clear()
        self.close_task_windows()
        self.work_status.set("")
        self.shortcuts.set(False)
        self.context.toggle_shortcuts()
        self.stop_screen()
        self.session.pause()
        self.discussion_sources = {}
        if self.lesson_mode != "private":
            self.lesson_mode = "manual"
        self.set_exchange(None)
        self.conversation = Conversation(self.service)
        self.actions.clear()
        self.actions.read_aloud = self.speak.get()
        self.speaker.speed = 1.0
        self.last_user = ""
        self.offer_id = self.weekly_id = None
        self.weekly_title.set("")
        self.speaker.marker = None
        self.speaker.reply = None
        self.playback_status.set("")
        self.terms.set("")
        self.listener.set_terms([])
        self.choices.clear()
        self.picker.current(-1)
        self.add_memories.set(False)
        self.kind.set("note")
        self.dictated, self.reply, self.draft = "", "", None
        self.dictated_review = None
        self.dictated_origin = self.voice_submission = self.context.voice_start = None
        self.action_text = ""
        self.editor.set("")
        self.status.set("Stopped")
        self.write("Session cleared. Microphone and screen off.", clear=True)

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.pause()
        finally:
            self.listener.cancel()
            self.context.shortcut_stop.set()
            self.speaker.close()

    def run(self, action, source):
        turn = self.session.turn
        self.running_turn = turn

        def work():
            try:
                for part in source:
                    if turn.stopped.is_set():
                        return
                    self.messages.put((turn, action, part))
                self.messages.put((turn, action, None))
            except Exception as exc:  # noqa: BLE001 - isolate desktop adapter failures
                error = (
                    BudgetError(exc.code)
                    if isinstance(exc, BudgetError)
                    else RuntimeError(str(exc))
                )
                self.messages.put((turn, action, error))

        Thread(target=work, daemon=action == "Discuss").start()

    def listen(self):
        self.mode.current(0)
        self.change_mode()
        self.coordinator.interrupt(self.speaker)
        self.mic_label.set("Starting mic...")
        self.status.set("Dictating into draft")
        self.dictating = True
        self.listener.start("once")

    def queue_voice(self, tag, key, text):
        # Called from the listener thread. A preview or edit can arrive before
        # the controller processes this onset, even during the very same UI tick.
        epoch = self.voice_epoch
        origin = captured = None
        if key == "onset":
            # Device samples can be older than the listener's detection.
            captured = self.listener.onset_at
            origin, _, displayed_at = self.displayed_review
            # Directly emitted events have no buffer but still require display.
            if displayed_at is None or (
                captured is not None and captured <= displayed_at
            ):
                origin = _ReviewToken(frozenset(_player_choices(origin)))
        self.voice_events.put((tag, key, text, epoch, origin, captured))

    def voice_event(self, tag, key, text, epoch=None, origin=None, captured=None):
        if key == "sound_error":
            if tag is self.speaker.stop:
                self.playback_status.set(text)
            return
        if tag is not self.listener.stop or tag.is_set():
            return
        if key in (
            "onset",
            "decoding",
            "voice",
            "empty",
            "resumed",
            "holding",
            "ack",
            "parked",
            "discarded",
        ):
            if epoch is not None and epoch is not self.voice_epoch:
                return
            if key == "onset":
                if captured is not None and captured <= self.interrupted_at:
                    # Ignore this entire utterance, including a transcript after
                    # a capture gap. The following onset starts a new recording.
                    self.native_onset = None
                    self.recording_epoch = self.recording_review = None
                    if self.mode.current() == 0:
                        self.change_mode()
                        self.status.set("Audio interrupted. Please dictate again.")
                    return
                self.recording_epoch = self.voice_epoch
            elif self.recording_epoch is not self.voice_epoch:
                return
        if key == "device":
            self.mic_name.set(text)
        elif key == "level":
            self.level = int(text)
        elif key == "ready":
            self.mic_label.set(
                {
                    "wake": f"Waiting for {self.listener.wake_phrase}",
                    "conversation": f"Waiting for {self.listener.wake_phrase}",
                    "follow": "Mic on · follow-ups (30s)",
                    "chat": "Mic on",
                    "once": "Speak once",
                }[text]
            )
        elif key == "onset":
            current = self.speech_review(captured)
            if epoch is None:
                origin = current
            if captured is not None and self.retired_players:
                # Audio arrives in order. A newer recording cannot be the
                # answer to an already closed player prompt.
                self.retired_players = {
                    names: record
                    for names, record in self.retired_players.items()
                    if record[0] >= captured
                }
                if self.retired_players:
                    prompts = (p for _, p in self.retired_players.values())
                    origin = _ReviewToken(frozenset(_player_choices(origin, *prompts)))
            # A queued absence is binding too. Never infer consent at delivery.
            self.recording_review = _shared_review(origin, current)
            started = captured if captured is not None else time.monotonic()
            self.recording_origin = (
                self.append_draft[1]
                if self.append_draft
                else _SpeechOrigin(started, self.speech_source(), self.review.get())
            )
            self.context.voice_start = self.recording_origin.at
            self.mic_activity = time.monotonic()
            self.native_onset = None
            if self.native and not self.native.delivered:
                # This onset belongs to the replacement utterance. Keep its
                # epoch and the identity of the prompt visible at onset.
                self.native_onset = tag
                self._cancel_turn()
            elif self.native or self.coordinator.discussing or self.coordinator.side:
                self.coordinator.interrupt(self.speaker)
            else:
                self.interrupt()
            if self.mode.current() in (1, 3) and text != "follow":
                self.speaker.wake_cue()
            self.mic_label.set("Listening...")
        elif key == "ack":
            if self.speak.get() and self.conversation.allow_prompts:
                self.speaker.aside(text)
        elif key in ("holding", "resumed"):
            if key == "resumed":
                self.speaker.suspend()
            self.mic_activity = time.monotonic()
            self.mic_label.set("Still listening")
            self.status.set("Say “I'm done, go ahead” to send or “Discard that draft”.")
        elif key in ("empty", "discarded"):
            self.native_onset = self.recording_review = None
            self.recording_origin = self.context.voice_start = None
            if key == "discarded":
                self.speaker.suspend()
                self.status.set("Voice draft discarded.")
            self.discard_proposals()
            if self.check_native():
                self.coordinator.empty(self.speaker, self.speak.get())
        elif key == "decoding":
            if self.dictating:
                # The one-shot listener closes its input before decoding.
                self.mic_name.set("")
            self.mic_label.set("Transcribing...")
        elif key == "failed":
            self.mode.current(0)
            self.change_mode()
            self.discard_review()
            self.status.set(text)
        elif key in ("voice", "parked"):
            interrupted = self.native_onset is tag
            self.native_onset = None
            review = _shared_review(self.recording_review, self.speech_review())
            self.recording_review = None
            origin, self.recording_origin = self.recording_origin, None
            append, self.append_draft = self.append_draft, None
            dictating = self.mode.current() == 0
            if dictating:
                # One-shot recognition has no subsequent ready event, even
                # when the utterance is consumed as a local control.
                self.change_mode()
                self.coordinator.listening = False
            if (not dictating or interrupted or append) and self.immediate_control(
                control_phrase(text)
            ):
                return
            if not self.valid_speech(origin):
                return
            if append:
                text = (append[0] + " " + text).strip()
                review = _shared_review(append[2], review)
            if len(text) > RECOVERY_CHARS:
                self.stop_and_cancel()
                self.status.set("Speech too long to recover. Nothing sent.")
                return
            if key == "parked" or append or len(text) > QUESTION_CHARS:
                self.speaker.suspend()
                self.review_voice(
                    text,
                    origin,
                    _ReviewToken(frozenset(_player_choices(review))),
                    f"Shorten to {QUESTION_CHARS:,} characters. Nothing sent."
                    if len(text) > QUESTION_CHARS
                    else "Draft paused · mic off. Continue speaking, edit, discuss or discard.",
                )
                return
            # Onset already revoked the worker. Never send its stop or review
            # response to the ordinary discussion provider after transcription.
            if interrupted and _desktop_decision(text, review, self.current_review()):
                self.stale_decision(text, review)
                return
            if dictating:
                previous = self.editor.get().strip()
                if previous:
                    review = _shared_review(self.dictated_review, review)
                if not previous or not self.dictated_origin:
                    self.dictated_origin = origin
                self.editor.set((previous + " " if previous else "") + text)
                self.dictated = self.editor.get().strip()
                self.dictated_review = review
                self.emit("dictated", text=text)
                self.status.set("Draft ready")
                return
            if (
                not self.native
                and not interrupted
                and not self.cloud
                and self.preload.get()
                and not isolated_control(text)
            ):
                chat = (
                    self.chat
                    if self.frame.current() > 0
                    else self.text_chat or self.chat
                )
                self.warmup.start(chat, enabled=True)
            if self.review.get() or (origin and origin.review):
                self.review_voice(
                    text, origin, review, "Mic off · edit or discard before discussing"
                )
            elif not self.stale_decision(text, review):
                self.send("Discuss", spoken=text)

    def manual_action(self, name, **args):
        self.sync_memory()
        self.discard_proposals()
        self.write("", clear=True)
        client_actions.run_action(self, (name, args, False), manual=True)

    def feedback(self, action):
        self.manual_action("record_feedback", action=action)

    def weekly(self, choice):
        self.manual_action("weekly_action", choice=choice)

    def experiment(self):
        self.manual_action("suggest_experiment", context=self.editor.get().strip())

    def briefing(self):
        self.manual_action("get_briefing")

    @property
    def memory_paused(self):
        return bool(self.memory_state and self.memory_state[0])

    def sync_memory(self):
        """Clear local context before another client’s edit can enter a new request."""
        if self.memory_state is None:
            return False
        state = self.service.memory_state()
        if state == self.memory_state and self.service.context_current(
            self.discussion_sources.copy()
        ):
            return False
        self.memory_state = self.service.memory_state()
        self.pause()
        return True

    def set_exchange(self, exchange):
        self.actions.private = self.lesson_mode == "private"
        blocked = self.actions.private or self.memory_paused
        if blocked:
            self.add_memories.set(False)
        self.lesson_exchange = None if blocked else exchange

    def lessons(self):
        from .lesson_panel import LessonPanel

        self.sync_memory()
        self.interrupt()
        self.discard_proposals()
        self.lesson_panel = LessonPanel(self)

    def start_lesson(self, item, share, questions):
        self.interrupt()
        self.discard_proposals()
        turn = self.session.begin()
        self.control_reply = True
        self.reply = ""
        self.start_message("Start lesson · " + item.task)
        self.status.set("Checking your lesson…")
        # A played fragment must not become a later model's resume hint.
        self.speaker.marker = None
        self.speaker.begin_reply(
            "Lesson opening", can_play=lambda: not turn.stopped.is_set()
        )
        chat = self.text_chat or self.chat
        questions = questions and self.conversation.allow_prompts

        def opening():
            if turn.stopped.is_set():
                return
            active = item.activate(self.service)
            if not share or not chat:
                yield "Added to your study agenda. Local preview only.\n\n"
            yield from active.teach(
                self.service, chat, turn.stopped, share=share, questions=questions
            )

        # A reviewed opening has no general search, proposals or prior history.
        # Keep the one-use material out of later ordinary discussions too.
        self.run("Lesson", opening())

    def send(self, action="Discuss", spoken=None, *, native=None, reviewed_voice=False):
        """Only trusted host code can supply a native issuer for this submission."""
        text = spoken or self.editor.get().strip()
        if not text:
            self.discard_proposals()
            self.status.set("Enter or dictate some text first.")
            return
        key = control_phrase(text)
        if action == "Discuss" and self.immediate_control(key):
            return
        if (
            action == "Discuss"
            and native is None
            and not self.native
            and (self.actions.pending or self.actions.players)
            and self.needs_review_receipt(text)
            and self.acknowledged_version() is None
        ):
            self.status.set("Check the current preview and enter a fresh reply.")
            return
        if not spoken and self.dictated and self.dictated_origin:
            if not self.valid_speech(self.dictated_origin):
                return
            self.context.voice_start = self.dictated_origin.at
        if (
            not spoken
            and self.dictated
            and self.stale_decision(text, self.dictated_review)
        ):
            return
        from_draft = bool(
            self.context.voice_start is not None or (not spoken and self.dictated)
        )
        if self.sync_memory() and (
            from_draft or review_reply(text) or action != "Discuss"
        ):
            self.status.set(
                "Saved context changed. Review the current selection again."
            )
            return
        if action == "Discuss" and (local := memory_request(text)):
            if (spoken and not reviewed_voice) and (
                local[1].get("command") in ("resume", "end_private")
                or local[1].get("action") == "correct_explanation"
            ):
                self.discard_proposals()
                self.status.set(
                    "Type or review this memory change before submitting it."
                )
                return
            if local[1].get("command") in MODE_CHANGES:
                # A following submission must never overtake a privacy change.
                self.pause()
                result = self.actions.execute(*local)
                if result.status == "done":
                    self.lesson_mode = "private" if self.actions.private else "manual"
                    self.memory_state = self.service.memory_state()
                    self.set_exchange(None)
                self.reply = result.text
                self.write(result.text, clear=True)
                self.status.set("Ready")
                return
            native = None
        trial = self.native is not None or native is not None
        decision = _desktop_decision(text, self.current_review())
        if decision and self.lesson_exchange and self.lesson_exchange.pilot:
            # The regular review saves just the reminder. Never leave a second
            # route to save the same proposed task after a yes, skip or decline.
            self.set_exchange(replace(self.lesson_exchange, pilot=False))
        if action != "Discuss":
            self.discard_proposals()
            if decision:
                self.status.set("Cancelled. Enter the text to save or find.")
                return
        if action == "Discuss" and trial:
            if decision == "cancel":
                self.cancel_request()
                return
            if self.native and self.native.review and decision:
                self.status.set("Use the buttons on the current preview.")
                return
            if command := playback_command(key, desktop=True):
                self.playback(command)
                return
            control = coordinator.command(
                key, discussing=bool(self.native or self.coordinator.discussing)
            )
            if control and control[0] in (
                "status",
                "read_work",
                "hold",
                "continue",
                "drop",
            ):
                self.task(*control)
                return
            if native is not None:
                self.discard_proposals()
                if decision:
                    self.status.set("No pending action. Ask again for a new review.")
                    return
        if action == "Discuss" and self.lookup_window is not None:
            if text.casefold().strip(".!? ") in SEARCH_APPROVALS:
                self.submit_lookup()
                return
            self.close_lookup()
            if key in ("cancel", "no", "cancel the search"):
                self.status.set("Search cancelled.")
                return
        context = self.context
        context.last_request = time.monotonic()
        context.asked_at = (
            context.voice_start
            if (spoken or self.dictated) and context.voice_start is not None
            else context.last_request
        )
        context.voice_start = None
        if context.pending:
            key = text.casefold().strip(".!? ")
            if key in SCREEN_APPROVALS:
                context.approve()
                return
            context.cancel_review()
            if key in ("cancel", "no", "never mind", "cancel that"):
                self.status.set("Review cancelled.")
                return
        context.question = None
        if action == "Discuss":
            if native is None:
                request = self.actions.prepare(
                    text,
                    previous=self.last_user,
                    reviewed_voice=reviewed_voice or text == self.dictated,
                )
            else:
                # Only standalone controls precede the experiment. Never let a
                # free-form save, lookup, review or mixed clause consume the goal.
                try:
                    control = intent(text)
                except ValueError:  # An invalid local control cannot consume a goal.
                    control = None
                request = None
                if control and (
                    control[0] in ("read_aloud", "speech_speed", "help")
                    or control == ("screen", {"command": "stop"})
                    or (
                        control[0] == "media_control"
                        and control[1]["command"] != "catalogue"
                        and control[1].get("target", "") in ("", "music", "video")
                    )
                ):
                    request = (*control, False)
            if request:
                self.action_text = text
                self.start_message(text)
                if isinstance(request, tuple) and request[0] == "screen":
                    if request[1]["command"] == "listen":
                        self.interrupt()
                        answer = self.actions.execute(*request)
                        self.write(answer.text)
                        self.status.set(answer.text)
                        return
                    request = self.actions.execute(*request)
                lookup = None if trial else guide_lookup.prepare(self, text, request)
                client_actions.run_action(self, request, lookup=lookup)
                return
        if (
            action == "Discuss"
            and not trial
            and (command := playback_command(key, desktop=True))
        ):
            self.playback(command)
            return
        hint = ""
        if action == "Discuss" and native is None:
            if request := self.coordinator.interpret(
                text, self.speaker, self.speak.get()
            ):
                self.task(*request)
                return
            if decision:
                self.discard_proposals()
                self.start_message(text)
                client_actions.run_action(
                    self,
                    client_actions.Result(
                        "help",
                        "cancelled",
                        "No pending action. Ask again for a new review.",
                    ),
                )
                return
            hint = self.coordinator.context(self.speaker)
        if spoken:
            self.interrupt()
        else:
            self.stop(keep_work=True)
        turn = self.session.begin()
        attachment, image = None, None
        if action == "Discuss" and native is not None:
            # Claim replay before even local preflight can reject this request.
            self.speaker.reply = self.speaker.marker = None
            self.reply = ""
            if self.frame.current() > 0 or self.add_memories.get():
                self.status.set(
                    "Detach the frame and turn off related notes for this text trial."
                )
                return
        if action == "Discuss" and self.frame.current() > 0:
            attachment = self.frame_ids[self.frame.current() - 1]
            try:
                image = self.session.resolve(attachment)
                if self.cloud:
                    self.frame.current(0)
                    self.start_message(text)
                    result = context.snapshot_ready(attachment, text)
                    client_actions.run_action(self, result)
                    return
            except ValueError as exc:
                self.status.set(str(exc))
                return
        voice = bool(spoken) or text == self.dictated
        self.voice_submission = (
            (turn, text, _SpeechOrigin(context.asked_at, self.speech_source(), True))
            if voice and action == "Discuss"
            else None
        )
        note = Observation(
            session_id=self.session.id,
            turn_id=turn.id,
            timestamp=self.session.clock()
            - timedelta(seconds=max(0, context.last_request - context.asked_at)),
            text=text,
            attachment=attachment,
            origin="local-whisper" if voice else "keyboard",
            modality="voice" if voice else "text",
            retention="save" if action == "Save" else "session",
            kind=self.kind.get() if action == "Save" else "note",
        )
        if (
            action == "Save"
            and self.draft
            and self.draft.text == text
            and self.draft.kind == note.kind
        ):
            note = note.model_copy(update={"event_id": self.draft.event_id})
        if not self.session.accept(note):
            return
        if action in ("Save", "Find"):
            self.actions.cancel_pending()
            self.action_text = text
            self.write("", clear=True)
            if action == "Save":
                self.draft = note
                request = (
                    "capture_memory",
                    {"body": text, "kind": note.kind, "locator": f"live:{note.origin}"},
                    False,
                )
            else:
                request = ("recall", {"query": text}, False)
            client_actions.run_action(
                self, request, event_id=note.event_id, manual=True
            )
            return
        self.actions.drop_discussion()
        self.set_exchange(None)
        if action == "Discuss" and native is not None:
            from .desktop_turn import DesktopTurn

            self.control_reply = True
            self.last_user = self.action_text = ""
            self.conversation.pending = ""
            self.start_message(text)
            self.playback_status.set("")
            self.native = DesktopTurn(turn, self.coordinator.budget)
            self.speaker.begin_reply("Local trial", can_play=self.native.can_play)
            self.status.set("Working on this turn…")
            self.native.start(note, native)
            return
        self.last_user = text
        plan = None
        if action == "Discuss":
            try:
                plan = self.conversation.plan(
                    text, image=bool(image), adaptive=self.cloud
                )
            except (OSError, ValueError) as exc:
                self.status.set(str(exc))
                return
            if (
                plan.request
                and self.lesson_mode != "private"
                and not self.memory_paused
                and not note.attachment
                and not self.add_memories.get()
                and (not spoken or reviewed_voice)
            ):
                self.set_exchange(
                    Exchange.from_submission(
                        note,
                        reviewed_voice=voice,
                        pilot=self.lesson_mode == "pilot",
                    )
                )
                if (
                    not (self.chat or self.text_chat)
                    and self.lesson_exchange.reminder()
                ):
                    plan = Plan(
                        request="",
                        instant=True,
                        reply="Open Lessons to review tomorrow’s task locally. Nothing has been saved.",
                    )
            if plan.request:
                if image and self.cloud:
                    self.frame.current(0)
                self.playback_status.set("")
                self.coordinator.start_turn()
                self.speaker.begin_reply(
                    plan.request,
                    plan=plan,
                    waiting_cue=self.speak.get() and self.waiting_cue.get() == "Tone",
                )
                if not hint:
                    hint = self.speaker.resume_hint(plan.request)
        self.control_reply = bool(plan and plan.reply)
        self.action_text = plan.request if plan else text
        self.reply = ""
        self.start_message(text)
        chat = self.text_chat if self.text_chat and not image else self.chat
        if (
            self.cloud
            and plan
            and plan.request
            and not image
            and not self.add_memories.get()
        ):
            chat = chat.for_turn(plan.request)
        label = (
            "Local"
            if plan and plan.instant
            else chat.model
            if self.cloud and plan and plan.request
            else "Working"
        )
        self.status.set(f"{action} · {label}")
        include_notes = (
            self.add_memories.get()
            and not self.actions.private
            and not self.memory_paused
        )
        history = tuple(self.session.history)
        configured = client_actions.model_turn(
            chat,
            plan,
            image,
            include_notes,
            self.actions,
            history=history,
            playback=hint,
        )
        source = respond(
            note,
            self.service,
            action,
            turn.stopped,
            chat=chat,
            history=history,
            image=image,
            use_memories=include_notes,
            memory_scope=(self.memory_state, self.discussion_sources)
            if self.memory_state is not None
            else None,
            playback=hint,
            plan=configured,
        )
        if client_actions.reviewable(chat, plan, image, include_notes):
            source = client_actions.contextual_turn(
                source,
                copy(self.actions),
                text,
                turn.stopped,
                suggestions=configured is not plan,
            )
        self.run(action, source)

    def close_native_review(self):
        if self.native_dialog:
            self.clear_displayed_review()
            self.native_dialog = None

    def show_native_review(self, native, review):
        if native is self.native and review is native.review:
            self.native_dialog = review
            self.status.set("Review the proposed task. No voice approval.")
            self.display_review()

    def choose_native(self, version, choice):
        review = self.native_dialog
        if (
            type(version) is not int
            or version != self.review_version
            or review is None
            or not self.native
            or self.native.review is not review
            or self.displayed_review[1] is not review
            or (choice == "yes" and self.displayed_review[2] is None)
            or choice not in ("yes", "skip", "cancel")
        ):
            raise ValueError("Review this task again first.")
        self.native.choose(review, choice)
        self.close_native_review()

    def check_native(self):
        if self.native and (problem := self.native.invalid()):
            effects = self.interrupt()
            self.status.set(problem + (" " + effects if effects else ""))
            return False
        return True

    def poll_native(self):
        if not self.check_native():
            return
        native = self.native
        if native.delivered:
            return
        if review := native.review:
            if not self.native_dialog and not review.ready.is_set():
                self.show_native_review(native, review)
            return
        self.close_native_review()
        if answer := native.answer:
            native.delivered = True
            native.answer = None
            # Never enqueue replay, evidence or a provisional text delta. The
            # visible answer and local speech live only with this submission.
            if answer.text:
                settings = self.conversation.defaults | self.conversation.session
                plan = Plan(request="", quiet=not settings.get("questions", True))
                self.reply = "".join(plan.filter([answer.text]))
                self.emit("answer", text=self.reply, clear=False, native=True)
                if not self.check_native():
                    return
                self.read_aloud(self.reply, False)
            self.read_aloud("", True)
            self.status.set(answer.status)
        elif native.progress.is_set():
            native.progress.clear()
            self.status.set("Checking the tool result…")

    def read_aloud(self, part, final):
        if self.speak.get():
            self.speaker.feed(part, final)
        elif self.speaker.recording is not None:
            self.speaker.feed(part, final, silent=True)

    def remember_discussion(self, answer):
        if self.lesson_exchange:
            self.lesson_exchange = self.lesson_exchange.answered(answer)
        if self.lesson_mode != "private" and not self.memory_paused:
            self.actions.discussion(self.action_text, answer, "Desktop conversation")
        self.session.history.extend(
            [
                {"role": "user", "content": self.action_text},
                {"role": "assistant", "content": answer},
            ]
        )

    def tick(self):
        """Drain worker results and advance capture on the session owner thread."""
        if self.closed:
            return
        if self.lookup_window is not None and time.monotonic() >= self.lookup_expires:
            self.close_lookup()
            self.status.set("Search review expired. Nothing sent.")
        if self.next_sample and time.monotonic() >= self.next_sample[0]:
            _, callback = self.next_sample
            self.next_sample = None
            callback()
        self.context.tick()
        if self.mode.current() > 0 and time.monotonic() - self.mic_activity > 900:
            self.stop()
            self.status.set("Inactive for 15 minutes. Microphone off.")
        while not self.voice_events.empty():
            self.voice_event(*self.voice_events.get_nowait())
        while not self.results.empty():
            self.task_result(self.results.get_nowait())
        if self.native:
            self.poll_native()
        self.refresh_frames()
        while not self.messages.empty():
            turn, action, part = self.messages.get_nowait()
            if (
                turn is not self.session.turn
                or (turn and turn.stopped.is_set())
                or self.native
            ):
                continue
            if isinstance(part, Exception):
                self.running_turn = None
                self.speaker.cancel()
                self.status.set(f"{str(part)[:110]}")
                if (
                    isinstance(part, BudgetError)
                    and part.code in ("context_limit", "image_limit")
                    and self.voice_submission
                    and self.voice_submission[0] is turn
                    and not self.recording_origin
                ):
                    _, text, origin = self.voice_submission
                    if self.valid_speech(origin):
                        self.review_voice(
                            text, origin, _ReviewToken(frozenset()), str(part)
                        )
                self.voice_submission = None
            elif turn is None:
                # Offline diagnostics can arrive without an active submission.
                continue
            elif part is None:
                self.running_turn = None
                self.voice_submission = None
                if action == "Discuss" and not self.control_reply:
                    self.remember_discussion(self.reply)
                elif (
                    action == "Evidence"
                    and turn is self.context.active
                    and not self.actions.private
                    and not self.memory_paused
                ):
                    self.actions.discussion(
                        self.action_text, self.reply, self.context.locator
                    )
                self.read_aloud("", True)
                if (
                    action == "Discuss"
                    and not self.control_reply
                    and self.speak.get()
                    and self.speaker.reply
                    and self.speaker.reply.held
                ):
                    self.playback_status.set("Say “go on” or “read the rest”.")
                self.status.set("Ready")
            else:
                completed = isinstance(part, client_actions.Completed)
                if completed:
                    result = part.result
                    part = client_actions.show_result(self, part)
                    if result.name == "revise_memory" and result.status == "done":
                        focus = self.actions.focus
                        if self.sync_memory():
                            self.actions.focus = focus
                            self.reply = part
                            self.write(part, clear=True)
                            self.status.set("Ready")
                            continue
                    if action == "Discuss" and self.reply.strip():
                        self.remember_discussion(self.reply.rstrip())
                self.reply += part
                self.write(part)
                if completed:
                    self.display_review()
                self.read_aloud(part, False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--model", help="Local Ollama model for Discuss")
    parser.add_argument(
        "--plan", action="store_true", help="Use the selected ChatGPT plan model"
    )
    parser.add_argument("--text-model", help="Optional local model for text-only turns")
    parser.add_argument(
        "--exclude", action="append", default=[], help="Excluded executable name"
    )
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Live desktop mode requires Windows.")
    if not args.workspace:
        from .desktop import launch_room

        launch_room(sys.argv[1:], os.environ.copy())
        return

    from .mcp_server import DEFAULT_DB, DEFAULT_VAULT
    from .memory import MemoryService
    from .workspace import Workspace

    if args.plan:
        from .plan_chat import selected

        chat = selected()
        if not chat or args.model or args.text_model:
            parser.error(
                "Select a ChatGPT model in Assistant Models and omit local model flags."
            )
    else:
        chat = LocalChat(args.model) if args.model else None
    service = MemoryService(
        os.getenv("AI_TEACHER_VAULT_PATH", DEFAULT_VAULT),
        os.getenv("AI_TEACHER_DB_PATH", DEFAULT_DB),
        watch=True,
    )
    try:
        room = Workspace(
            service,
            chat,
            args.exclude,
            LocalChat(args.text_model, budget=chat.budget if chat else None)
            if args.text_model
            else None,
        )
        room.serve()
    finally:
        service.close()


if __name__ == "__main__":
    main()
