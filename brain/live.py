"""Windows desktop client. Run with python -m brain.live --help."""

import argparse
import io
import os
import queue
import time
from copy import copy
from dataclasses import dataclass, replace
from datetime import timedelta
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
from .provider_budget import BudgetError
from .spoken_draft import QUESTION_CHARS, RECOVERY_CHARS
from .voice import (
    DEFAULT_WAKE,
    Listener,
    Speaker,
    audio_options,
    configured_wake,
    save_audio,
    wake_name,
)


@dataclass(frozen=True)
class _SpeechOrigin:
    at: float
    source: tuple
    review: bool


@dataclass(frozen=True, eq=False)
class _Unconfirmed:
    """Keep local reply vocabulary without the identity of an active prompt."""

    players: frozenset[PlayerChoice]


def _player_choices(*prompts):
    for prompt in prompts:
        if isinstance(prompt, PlayerChoice):
            yield prompt
        elif isinstance(prompt, _Unconfirmed):
            yield from prompt.players


def _shared_review(first, second):
    # Combining drafts can only narrow permission. Neither an edit nor a
    # second dictation can confer authority on words from a different prompt.
    if first is second:
        return first
    return _Unconfirmed(frozenset(_player_choices(first, second)))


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
        # PW_RENDERFULLCONTENT helps accelerated apps. Classic windows may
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
    def __init__(self, root, service, chat, excluded, text_chat=None):
        import tkinter as tk
        from tkinter import ttk

        self.root, self.service, self.chat = root, service, chat
        self.cloud = getattr(chat, "cloud", False) is True
        self.text_chat = text_chat
        self.warmup = VoiceWarmup()
        self.session = LiveSession(excluded)
        self.running_turn = None
        self.conversation = Conversation(service)
        self.context = DesktopContext(self)
        self.capture_frames = True
        self.mic_mode = "off"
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
        self.lookup_window = None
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
        self.display_review_id = None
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
        root.title(
            "Practice · Temporary vault"
            if practice
            else "Personal Assistant · "
            + ("Using ChatGPT plan · " + chat.model if self.cloud else "Local session")
        )
        root.minsize(780, 400)
        root.geometry("900x600")
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tick_id = None
        root.bind("<Destroy>", self.on_destroy, add="+")
        root.bind("<Escape>", lambda _: self.pause())
        root.bind("<Control-Shift-M>", lambda _: self.stop_and_cancel())
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        self.advanced = tk.Toplevel(root)
        self.advanced.withdraw()
        self.advanced.title("Advanced controls · Personal Assistant")
        self.advanced.transient(root)
        self.advanced.columnconfigure(0, weight=1)
        self.advanced.protocol("WM_DELETE_WINDOW", self.advanced.withdraw)
        self.advanced.bind("<Escape>", lambda _: self.pause())

        def row(index):
            parent = self.advanced if index in (0, 1, 4, 8, 12, 13, 14, 17) else root
            bar = ttk.Frame(parent, padding=(12, 6))
            bar.grid(row=index, column=0, sticky="ew")
            return bar

        def button(bar, text, callback):
            ttk.Button(bar, text=text, command=callback).pack(side="left", padx=3)

        ink, muted, accent = "#172d43", "#495e72", "#006963"
        paper = "#f1f5f8"
        root.configure(background=paper)
        style = ttk.Style(root)
        style.configure("Conversation.TFrame", background=paper)
        style.configure("Conversation.TCheckbutton", background=paper, foreground=ink)
        style.configure("Conversation.TLabel", background=paper, foreground=muted)

        header = tk.Frame(root, bg=ink, padx=18, pady=10)
        header.grid(row=0, sticky="ew")
        tk.Label(
            header,
            text="Practice" if practice else "Personal Assistant",
            bg=ink,
            fg="white",
            font=("Segoe UI", 13, "bold"),
        ).pack(side="left")
        tk.Label(
            header,
            bg=ink,
            fg="#c2d7e7",
            font=("Segoe UI", 10),
            text="Temporary vault"
            if practice
            else "ChatGPT plan"
            if self.cloud
            else "Local session",
        ).pack(side="left", padx=12)

        def action(parent, label, callback, color):
            return tk.Button(
                parent,
                text=label,
                command=callback,
                font=("Segoe UI", 10),
                bg=color,
                fg="white",
                activebackground="#405e76",
                activeforeground="white",
                relief="flat",
                borderwidth=0,
                padx=10,
                pady=4,
                highlightthickness=1,
                highlightbackground=color,
                highlightcolor="white",
                takefocus=True,
            )

        for label, callback, color in (
            ("Interrupt", self.cancel_request, "#344e65"),
            ("Pause all · Esc", self.pause, "#344e65"),
            ("Advanced", self.show_advanced, ink),
            ("Audio settings", self.audio_settings, ink),
        ):
            action(header, label, callback, color).pack(side="right", padx=3)
        if service:
            self.lesson_button = action(header, "Lessons", self.lessons, accent)
            self.lesson_button.pack(side="right", padx=3)
        bar = row(0)
        button(bar, "List windows", self.list_windows)
        self.picker = ttk.Combobox(bar, state="readonly")
        self.picker.pack(side="left", fill="x", expand=True)
        self.picker.bind("<<ComboboxSelected>>", lambda _: self.stop_screen())
        button(bar, "Snapshot", self.snapshot)
        button(bar, "Watch", lambda: self.snapshot(True))
        button(bar, "Clear", self.stop_screen)
        bar = row(1)
        self.screen = tk.StringVar(value="Screen off")
        ttk.Label(bar, textvariable=self.screen).pack(side="left")
        self.activity_bar = tk.Frame(root, bg=paper, padx=18, pady=6)
        self.activity_bar.grid(row=1, sticky="ew")
        self.mic_label = tk.StringVar(value="Microphone off")
        tk.Label(
            self.activity_bar,
            textvariable=self.mic_label,
            bg=paper,
            fg=ink,
            font=("Segoe UI", 10, "bold"),
        ).pack(side="left")
        button(self.activity_bar, "Stop mic & work", self.stop_and_cancel)
        self.end_capture = ttk.Button(
            self.activity_bar, text="Clear screen", command=self.stop_screen
        )
        self.sharing = tk.StringVar()
        tk.Label(
            self.activity_bar, textvariable=self.sharing, bg=paper, fg="#8d4917"
        ).pack(side="right")
        self.screen_label = tk.Label(
            self.activity_bar,
            textvariable=self.screen,
            bg=paper,
            fg=muted,
            wraplength=250,
            justify="left",
            font=("Segoe UI", 10),
        )
        self.screen_label.pack(side="left", padx=(14, 4))
        self.frame = ttk.Combobox(bar, state="readonly", width=33)
        self.frame.bind("<<ComboboxSelected>>", self.speech_source_changed)
        self.frame.pack(side="right")
        self.frame.set("No attachment")
        ttk.Label(bar, text="Discuss with").pack(side="right", padx=5)

        transcript = tk.Frame(
            root, bg="white", highlightthickness=1, highlightbackground="#d2dde6"
        )
        transcript.grid(row=2, sticky="nsew", padx=18)
        scroll = ttk.Scrollbar(transcript, orient="vertical")
        scroll.pack(side="right", fill="y")
        self.output = tk.Text(
            transcript,
            width=1,
            height=4,
            state="disabled",
            wrap="word",
            padx=16,
            pady=10,
            borderwidth=0,
            highlightthickness=0,
            bg="white",
            fg=ink,
            font=("Segoe UI", 11),
            spacing2=2,
        )
        self.output.pack(fill="both", expand=True)
        scroll.configure(command=self.output.yview)

        # Tk estimates scroll fractions for wrapped lines. Track whether the
        # last line was visible before resizing without pulling readers forward.
        at_end = True

        def update_scroll(first, last):
            nonlocal at_end
            scroll.set(first, last)
            at_end = self.output.dlineinfo("end-1c") is not None

        def keep_latest(_):
            if at_end:
                self.output.see("end")

        self.output.configure(yscrollcommand=update_scroll)
        self.output.bind("<Configure>", keep_latest)
        self.output.tag_configure("intro", foreground=muted, font=("Segoe UI", 10))
        self.output.tag_configure(
            "prompt", foreground=ink, font=("Segoe UI", 12, "bold"), spacing3=4
        )
        for role, color in (("You", "#235697"), ("Assistant", accent)):
            self.output.tag_configure(
                role,
                foreground=color,
                font=("Segoe UI", 10, "bold"),
                spacing1=12,
                tabs=("68p",),
            )
        self.output.tag_configure("body", lmargin2="68p", lmargin1="68p")
        self.transcript_role = None
        self.write(
            "Ask a question, share an idea or say “What can you do?”\n"
            + (
                (
                    "ChatGPT discussion shares your question, recent discussion, selected frame and enabled note excerpts with OpenAI."
                    if self.cloud
                    else f"Text · {text_chat.model}   Images · {chat.model}"
                    if text_chat
                    else f"Discuss uses local Ollama · {chat.model}"
                )
                if chat
                else "Start with --model for local discussion."
            )
        )
        self.output.tag_add("intro", "1.0", "end-1c")
        self.output.tag_add("prompt", "1.0", "1.end")
        composer = tk.Frame(
            root,
            bg="white",
            highlightthickness=2,
            highlightbackground="#9eafbf",
            highlightcolor=accent,
        )
        composer.grid(row=3, sticky="ew", padx=18, pady=(10, 0))
        self.editor = tk.Text(
            composer,
            height=3,
            wrap="word",
            font=("Segoe UI", 11),
            bg="white",
            fg=ink,
            insertbackground=ink,
            padx=12,
            pady=7,
            borderwidth=0,
            highlightthickness=0,
            width=1,
        )
        self.editor.pack(side="left", fill="both", expand=True)
        action(composer, "Send  ↵", self.submit_text, accent).pack(
            side="right", padx=10
        )
        self.editor.focus_set()
        self.editor.bind("<Return>", self.submit_text)
        self.editor.bind("<Shift-Return>", lambda _: None)
        self.editor.bind("<Control-Return>", self.submit_text)
        bar = row(4)
        for action in ["Find", "Discuss"]:
            button(bar, action, lambda name=action: self.send(name))
        ttk.Label(bar, text="Save as").pack(side="left", padx=(10, 3))
        self.kind = ttk.Combobox(
            bar,
            state="readonly",
            width=11,
            values=(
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
            ),
        )
        self.kind.current(0)
        self.kind.pack(side="left")
        button(bar, "Save", lambda: self.send("Save"))
        button(bar, "Briefing", self.briefing)
        button(bar, "Experiment", self.experiment)
        bar = toolbar = row(5)
        bar.configure(style="Conversation.TFrame", padding=(15, 8, 18, 4))
        button(bar, "Dictate", self.listen)
        self.speak = tk.BooleanVar()
        ttk.Checkbutton(
            bar,
            style="Conversation.TCheckbutton",
            text="Read aloud",
            variable=self.speak,
            command=self.toggle_speech,
        ).pack(side="left")
        self.mode = ttk.Combobox(
            bar,
            state="readonly",
            values=self.listening_modes(),
            width=23,
        )
        self.mode.current(0)
        self.mode.pack(side="left", padx=5)
        self.mode.bind("<<ComboboxSelected>>", self.change_mode)
        self.mic_activity = time.monotonic()
        self.add_memories = tk.BooleanVar()
        self.related_button = ttk.Checkbutton(
            bar,
            style="Conversation.TCheckbutton",
            text="Discuss with related notes",
            variable=self.add_memories,
        )
        self.related_button.pack(side="right")
        self.set_exchange(None)
        ttk.Label(
            bar, style="Conversation.TLabel", text="Shift+Enter for a new line"
        ).pack(side="left", padx=5)
        self.status = tk.StringVar(value="Ready")
        bar = row(6)
        bar.configure(style="Conversation.TFrame", padding=(18, 3, 18, 8))
        self.previous_verified = 0
        self.previous_unknown = False
        self.reconciliation = ttk.Label(
            bar, style="Conversation.TLabel", wraplength=480
        )
        self.mic_name = tk.StringVar()
        self.meter = ttk.Progressbar(bar, length=70, maximum=100)

        def show_meter(*_):
            if self.mic_name.get():
                self.meter.pack(side="right", padx=4)
            else:
                self.meter.pack_forget()

        self.mic_name.trace_add("write", show_meter)
        ttk.Label(
            bar, style="Conversation.TLabel", textvariable=self.mic_name, wraplength=170
        ).pack(side="right", padx=6)
        self.status_line = tk.Label(
            bar,
            textvariable=self.status,
            bg=paper,
            fg=accent,
            wraplength=455,
            justify="left",
            font=("Segoe UI", 10, "bold"),
        )
        self.status_line.pack(side="left")
        self.offer_id = None
        self.feedback_bar = row(7)
        ttk.Label(self.feedback_bar, text="This experiment").pack(side="left")
        button(self.feedback_bar, "Useful", lambda: self.feedback("accepted"))
        button(self.feedback_bar, "Dismiss", lambda: self.feedback("dismissed"))
        self.feedback_bar.grid_remove()
        bar = row(8)
        self.preload = tk.BooleanVar(value=os.getenv("AI_TEACHER_VOICE_WARMUP") == "1")
        ttk.Checkbutton(
            bar,
            text="Preload on speech",
            state="disabled" if self.cloud else "normal",
            variable=self.preload,
            command=lambda: None if self.preload.get() else self.warmup.cancel(),
        ).pack(side="left")
        self.review = tk.BooleanVar()
        self.dictated_review = self.heard_review = self.recording_review = None
        ttk.Checkbutton(bar, text="Review speech", variable=self.review).pack(
            side="left"
        )
        ttk.Label(bar, text="Session spellings").pack(side="left", padx=5)
        self.terms = ttk.Entry(bar)
        self.terms.pack(side="left", expand=True, fill="x")
        button(bar, "Apply", self.set_terms)
        self.review_bar = row(9)
        ttk.Label(self.review_bar, text="I heard").pack(side="left")
        self.heard = ttk.Entry(self.review_bar)
        self.heard.pack(side="left", expand=True, fill="x", padx=6)
        self.heard.bind("<Return>", lambda _: self.submit_heard())
        button(self.review_bar, "Discuss", self.submit_heard)
        button(self.review_bar, "Continue speaking", self.append_heard)
        button(self.review_bar, "Discard", self.discard_review)
        self.review_bar.grid_remove()
        self.weekly_id = None
        self.weekly_bar = row(10)
        self.weekly_title = tk.StringVar()
        ttk.Label(self.weekly_bar, textvariable=self.weekly_title).pack(side="left")
        button(self.weekly_bar, "Continue", lambda: self.weekly("continue"))
        button(self.weekly_bar, "Later · 7 days", lambda: self.weekly("later"))
        button(self.weekly_bar, "Drop reminder", lambda: self.weekly("drop"))
        self.weekly_bar.grid_remove()
        if practice:
            ttk.Label(
                row(11),
                text="PRACTICE · Desktop notes disappear on close. Browser and T3 still use your regular vault.",
                foreground="#984210",
            ).pack(side="left")
            self.write(
                "\n\nTry Briefing, then Experiment. Close the window to reset the sample vault."
            )
        if not practice:
            from .model_settings import launch

            provider = row(12)
            button(provider, "Assistant Models", launch)
            ttk.Label(
                provider,
                text="Using ChatGPT plan · " + chat.model
                if self.cloud
                else "Local discussion",
            ).pack(side="left", padx=6)
            if self.cloud:
                import webbrowser

                from .plan_auth import USAGE

                button(provider, "Manage usage", lambda: webbrowser.open(USAGE))
        from .provider_budget import ProviderBudget

        self.plan_usage = None
        if self.cloud and isinstance(getattr(chat, "budget", None), ProviderBudget):
            self.plan_usage = chat.budget.usage
            self.usage_version = -1
            usage_bar = row(18)
            self.usage_label = ttk.Label(usage_bar, wraplength=570)
            self.usage_label.pack(side="left", fill="x", expand=True)
            button(usage_bar, "Usage details", self.show_usage)
        playback = row(13)
        self.playback_status = tk.StringVar()
        self.waiting_cue = tk.StringVar(value="Off")
        for label, action in (
            ("Pause speech", "pause"),
            ("Resume / next", "resume"),
            ("Read rest", "all"),
            ("Restart", "restart"),
            ("Repeat last", "last 1"),
        ):
            button(playback, label, lambda command=action: self.playback(command))
        ttk.Label(playback, text="Feedback").pack(side="left", padx=4)
        ttk.Combobox(
            playback,
            textvariable=self.waiting_cue,
            width=7,
            state="readonly",
            values=("Off", "Tone"),
        ).pack(side="left")
        ttk.Label(playback, textvariable=self.playback_status, wraplength=208).pack(
            side="left", padx=5
        )
        tasks = row(14)
        button(tasks, "Side question", lambda: self.task("side"))
        button(tasks, "Think in background", lambda: self.task("think"))
        if self.cloud and chat.quick:
            button(tasks, "Brief + detail (2 calls)", lambda: self.task("pair"))
        if research.available():
            button(tasks, "Research…", lambda: self.task("review"))
        button(tasks, "Results", self.show_work)
        button(tasks, "Cancel task", lambda: self.task("cancel_work"))
        self.work_status = tk.StringVar()
        ttk.Label(tasks, textvariable=self.work_status, wraplength=265).pack(
            side="left", padx=6
        )
        activity = row(16)
        activity.configure(padding=(16, 2))
        activity.grid_remove()

        def show_activity(*_):
            if self.playback_status.get() or self.work_status.get():
                activity.grid()
            else:
                activity.grid_remove()

        self.playback_status.trace_add("write", show_activity)
        self.work_status.trace_add("write", show_activity)
        ttk.Label(activity, textvariable=self.playback_status, wraplength=410).pack(
            side="left"
        )
        ttk.Label(activity, textvariable=self.work_status, wraplength=330).pack(
            side="right"
        )
        self.side_bar = row(15)
        self.side_bar.configure(padding=(16, 2))
        button(self.side_bar, "Back to answer", lambda: self.task("continue"))
        button(self.side_bar, "Dismiss", self.dismiss_side)
        side_scroll = ttk.Scrollbar(self.side_bar, orient="vertical")
        side_scroll.pack(side="right", fill="y")
        self.side_text = tk.Text(
            self.side_bar,
            font=("Segoe UI", 10),
            foreground=ink,
            # Job.display() separates the question and reply with a blank line.
            height=3,
            width=1,
            state="disabled",
            wrap="word",
            yscrollcommand=side_scroll.set,
            padx=6,
            pady=4,
        )
        side_scroll.configure(command=self.side_text.yview)
        self.side_text.pack(side="left", expand=True, fill="x")
        self.side_bar.grid_remove()
        inputs = row(17)
        self.shortcuts = tk.BooleanVar()
        self.frames_enabled = tk.BooleanVar(value=True)
        self.audio_enabled = tk.BooleanVar()
        self.dialogue_enabled = tk.BooleanVar()
        self.window_seconds = tk.IntVar(value=60)
        ttk.Label(inputs, text="Watch inputs").pack(side="left", padx=4)
        for label, variable in (
            ("Frames", self.frames_enabled),
            ("Audio", self.audio_enabled),
            ("Transcribe", self.dialogue_enabled),
        ):
            ttk.Checkbutton(
                inputs, text=label, variable=variable, command=self.stop_screen
            ).pack(side="left")
        seconds = ttk.Combobox(
            inputs,
            values=(30, 45, 60, 90, 120),
            width=4,
            state="readonly",
            textvariable=self.window_seconds,
        )
        seconds.bind("<<ComboboxSelected>>", lambda _: self.stop_screen())
        seconds.pack(side="left", padx=4)
        ttk.Label(inputs, text="seconds").pack(side="left")
        ttk.Checkbutton(
            inputs,
            text="Snapshot shortcut · Ctrl+Alt+J",
            variable=self.shortcuts,
            state="normal" if self.context.enabled else "disabled",
            command=self.context.toggle_shortcuts,
        ).pack(side="left", padx=8)

        # Leave four lines for the transcript even when optional rows appear.
        # Measure actual themed controls, including scaled fonts, after geometry
        # negotiation. Only fixed controls should determine the minimum width.
        def fit_window(_=None):
            # Unmap can arrive during shutdown after a sibling was destroyed.
            if not all(w.winfo_exists() for w in (header, toolbar, self.activity_bar)):
                return
            width = max(
                780,
                header.winfo_reqwidth(),
                toolbar.winfo_reqwidth(),
                self.activity_bar.winfo_reqwidth(),
            )
            height = max(400, root.winfo_reqheight())
            if root.minsize() != (width, height):
                root.minsize(width, height)

        for child in root.winfo_children():
            if isinstance(child, (tk.Frame, ttk.Frame)):
                for event in ("<Configure>", "<Map>", "<Unmap>"):
                    child.bind(event, fit_window, add="+")
        self.tick()

    def show_advanced(self):
        self.advanced.deiconify()
        self.advanced.lift()

    def submit_text(self, event=None):
        text = self.editor.get("1.0", "end").strip()
        if self.dictated and len(text) > QUESTION_CHARS:
            self.status.set(
                f"Shorten the draft to {QUESTION_CHARS:,} characters. Nothing sent."
            )
            return "break"
        if text:
            self.send()
            self.dictated, self.dictated_review, self.dictated_origin = "", None, None
            self.editor.delete("1.0", "end")
            self.editor.focus_set()
        else:
            self.discard_proposals()
        return "break"

    def start_message(self, text):
        # The visible transcript is local and bounded separately from the six
        # discussion messages eligible to travel to a configured provider.
        self.output.configure(state="normal")
        separator = "\n" if self.output.compare("end-1c", ">", "1.0") else ""
        self.output.insert("end", separator + "You\t", "You")
        self.output.insert("end", text, "body")
        self.transcript_role = "You"
        if int(self.output.index("end-1c").split(".")[0]) > 400:
            self.output.delete("1.0", "100.0")
        self.output.see("end")
        self.output.configure(state="disabled")

    def dismiss_side(self):
        self.discard_proposals()
        self.coordinator.cancel_side()
        self.speaker.suspend()
        self.show_side("")

    def show_side(self, text):
        self.side_text.configure(state="normal")
        self.side_text.delete("1.0", "end")
        self.side_text.insert("end", text)
        self.side_text.configure(state="disabled")
        if text:
            self.side_bar.grid()
        else:
            self.side_bar.grid_remove()

    def close_task_windows(self):
        for window in (self.work_window, self.lookup_window):
            if window and window.winfo_exists():
                window.destroy()
        self.work_window = self.lookup_window = None

    def review_lookup(self, query):
        import tkinter as tk
        from tkinter import ttk

        review = self.current_review()
        self.discard_proposals()
        if _desktop_decision(query, review):
            self.status.set("Cancelled. Enter a public search topic.")
            return
        if not research.available():
            self.status.set("Online research disabled in this session.")
            return
        self.close_task_windows()
        dialog = self.lookup_window = tk.Toplevel(self.root)
        dialog.title("Review Wikipedia search")
        dialog.transient(self.root)
        box = ttk.Frame(dialog, padding=16)
        box.pack(fill="both", expand=True)
        provider = "your selected ChatGPT model" if self.cloud else "your local model"
        ttk.Label(
            box,
            text=f"Only this topic goes to English Wikipedia. The topic and up to three article introductions go to {provider}. No notes, frames or history are attached.",
            wraplength=450,
        ).pack(anchor="w")

        # A spoken approval belongs to the topic that was visible at onset.
        def changed(*_):
            self.lookup_review = object()
            self.display_review()

        topic = tk.StringVar(box, value=" ".join(query.split()))
        topic.trace_add("write", changed)
        entry = ttk.Entry(box, width=68, textvariable=topic)
        entry.pack(fill="x", pady=12)
        entry.focus_set()
        warning = ttk.Label(
            box,
            text=f"Use a short public topic, up to {research.QUERY_LIMIT} characters.",
        )
        warning.pack(anchor="w")

        def submit():
            if self.lookup_window is not dialog or not dialog.winfo_exists():
                return
            value = topic.get().strip()
            if not 0 < len(value) <= research.QUERY_LIMIT:
                warning.configure(text="Enter a shorter, nonempty topic.")
                return
            dialog.destroy()
            self.task("research", value)

        self.submit_lookup = submit
        expiry = dialog.after(60000, dialog.destroy)
        dialog.bind(
            "<Destroy>",
            lambda event: (
                dialog.after_cancel(expiry) if event.widget is dialog else None
            ),
            add="+",
        )
        ttk.Label(
            box,
            text="Check the topic above, then say “approve this search” or choose Search Wikipedia.",
        ).pack(anchor="w")
        ttk.Button(box, text="Search Wikipedia", command=submit).pack(
            side="left", pady=8
        )
        ttk.Button(box, text="Cancel", command=dialog.destroy).pack(side="right")
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        changed()

    def show_work(self, *, refresh=False):
        import tkinter as tk
        import webbrowser
        from tkinter import ttk

        if not refresh:
            self.discard_proposals()
        work = self.coordinator.work
        if not work:
            self.work_status.set("No background task.")
            return
        if self.work_window and self.work_window.winfo_exists():
            self.work_window.destroy()
        window = self.work_window = tk.Toplevel(self.root)
        window.title("Background result · session only")
        box = tk.Text(window, wrap="word", width=76, height=20, padx=14, pady=14)
        box.insert("end", work.display())
        # Only make the collector's verified article URLs clickable. The
        # answer itself is untrusted text, even when it contains a URL.
        for i, source in enumerate(work.sources):
            start = box.search(source.url, "end", backwards=True, exact=True)
            if start:
                tag = f"article{i}"
                box.tag_add(tag, start, f"{start}+{len(source.url)}c")
                box.tag_configure(tag, foreground="#12634f", underline=True)
                box.tag_bind(
                    tag, "<Button-1>", lambda _, url=source.url: webbrowser.open(url)
                )
        box.configure(state="disabled")
        box.pack(fill="both", expand=True)
        if work.answer:
            self.coordinator.read_work()
            ttk.Button(
                window,
                text="Read result aloud",
                command=lambda: self.task("read_work", aloud=True),
            ).pack(side="left", padx=10, pady=8)
        ttk.Button(window, text="Close", command=window.destroy).pack(
            side="right", padx=10, pady=8
        )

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
            query = self.editor.get("1.0", "end").strip()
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
            if self.work_window and self.work_window.winfo_exists():
                self.show_work(refresh=True)

    def playback(self, command):
        self.discard_proposals()
        if not self.check_native():
            return
        self.coordinator.cancel_side()
        self.coordinator.listening = False
        self.playback_status.set(self.speaker.replay(command))

    def listening_modes(self):
        phrase = self.listener.wake_phrase
        return (
            "Push to talk",
            f"{phrase} (mic on)",
            "Hands-free (mic on)",
            f"{phrase} + follow-ups",
        )

    def apply_wake(self, phrase):
        self.listener.wake_phrase = phrase
        self.mode.configure(values=self.listening_modes())

    def audio_settings(self):
        self.discard_proposals()
        import tkinter as tk
        from tkinter import ttk

        try:
            options = audio_options()
        except Exception:  # noqa: BLE001 - optional audio driver may fail to load
            self.status.set(
                "Audio devices unavailable. Check your Windows audio setup."
            )
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Audio settings")
        dialog.transient(self.root)
        box = ttk.Frame(dialog, padding=18)
        box.pack(fill="both", expand=True)

        def choice(label, values, current):
            ttk.Label(box, text=label).pack(anchor="w", pady=(8, 3))
            picker = ttk.Combobox(box, width=52, state="readonly", values=values)
            picker.set(current)
            picker.pack(fill="x")
            return picker

        mic = choice(
            "Microphone", options["input"]["options"], options["input"]["selected"]
        )
        channel = choice(
            "Input channel · Auto uses the louder input",
            ["Auto", "1", "2"],
            options["channel"],
        )
        output = choice(
            "Speech output", options["output"]["options"], options["output"]["selected"]
        )
        voice = choice("Speaking voice", options["voices"], options["voice"])
        recognizer = choice(
            "Transcription · Automatic prefers Parakeet",
            options["recognizers"],
            options["recognizer"],
        )
        pause = choice(
            "Pause before sending · 0.42 s / adaptive / 1.6 s",
            ["Quick", "Natural", "Relaxed"],
            options["pause"],
        )
        wake = choice(
            "Wake phrase · choose or type up to four words",
            ["Athena", DEFAULT_WAKE],
            self.listener.wake_phrase if self.practice else options["wake"],
        )
        wake.configure(state="normal")
        ttk.Label(
            box,
            text="Custom phrases use local transcription of short speech clips. "
            "Say the phrase on its own and wait for “Yes?”.",
            wraplength=405,
        ).pack(anchor="w", pady=(5, 0))
        status = ttk.Label(
            box,
            text=(
                "The wake phrase is temporary in practice. Saving switches this mic off."
                if self.practice
                else "Shared with Study Along. Saving switches this mic off."
            ),
            wraplength=405,
        )
        status.pack(anchor="w", pady=12)

        def apply(test=False):
            try:
                phrase = wake_name(wake.get())
                selected_voice = save_audio(
                    mic.get(),
                    output.get(),
                    channel.get(),
                    pause.get(),
                    voice=voice.get(),
                    recognizer=recognizer.get(),
                    wake=None if self.practice else phrase,
                )
            except Exception as exc:  # noqa: BLE001 - report driver errors in the dialog
                status.configure(text=str(exc))
                return
            self.stop()
            self.apply_wake(phrase)
            self.speaker.voice = selected_voice
            self.status.set("Audio saved · mic off")
            if test:
                self.speaker.feed("This is your selected audio output.", True)
                status.configure(text="Saved. Listen for a short spoken message.")
            else:
                dialog.destroy()

        ttk.Button(box, text="Save and test output", command=lambda: apply(True)).pack(
            side="left"
        )
        ttk.Button(box, text="Save", command=apply).pack(side="right")
        ttk.Button(box, text="Close", command=dialog.destroy).pack(side="right", padx=6)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        dialog.grab_set()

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
        self.heard.delete(0, "end")
        self.review_bar.grid_remove()

    def speech_source_changed(self, event=None):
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
        self.heard.insert(0, text)
        self.review_bar.grid()
        self.heard.focus_set()
        self.status.set(status)

    def append_heard(self):
        text = self.heard.get().strip()
        origin = self.heard_origin
        if not origin or not self.valid_speech(origin):
            return
        if len(text) > QUESTION_CHARS:
            self.status.set("Shorten the draft before continuing.")
            return
        self.discard_heard()
        self.listen()
        self.append_draft = (text, origin)
        self.status.set("Continue speaking · review before sending")

    def discard_review(self):
        self.discard_proposals()
        self.discard_heard()
        if self.check_native():
            self.coordinator.empty(self.speaker, self.speak.get())

    def current_review(self):
        if self.native_dialog:
            return self.native_dialog
        if self.lookup_window and self.lookup_window.winfo_exists():
            return self.lookup_review
        return self.context.dialog or self.actions.pending or self.actions.players

    def display_review(self):
        """Publish the prompt to speech only after Tk has drawn its contents."""
        review = self.current_review()
        if review is not None and review is self.displayed_review[1]:
            return
        self.clear_displayed_review()
        if review is None:
            return

        # A player name is already a local reply while the widget is being
        # drawn. It may only select that player after display, never before.
        token = review if isinstance(review, PlayerChoice) else object()
        self.displayed_review = (token, review, None)

        def displayed():
            self.display_review_id = None
            if self.current_review() is review:
                self.displayed_review = (token, review, time.monotonic())
            else:
                self.clear_displayed_review()

        self.display_review_id = self.root.after_idle(displayed)

    def clear_displayed_review(self):
        if self.display_review_id is not None:
            self.root.after_cancel(self.display_review_id)
            self.display_review_id = None
        _, prompt, _ = self.displayed_review
        if isinstance(prompt, PlayerChoice) and not self.listener.stop.is_set():
            # The microphone may already have the answer, even if the
            # detector has yet to report an utterance. Keep only the latest
            # retirement for each set of names within this listen.
            self.retired_players[prompt.options] = (time.monotonic(), prompt)
        self.displayed_review = (None, None, 0)

    def stale_decision(self, text, review):
        current = self.current_review()
        if review is current or not _desktop_decision(text, review, current):
            return False
        self.discard_review()
        self.status.set("The review changed. Ask again for a new prompt.")
        return True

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
        self.output.configure(state="normal")
        if clear:
            self.transcript_role = None
            self.output.delete("1.0", "end")
            if hasattr(self, "feedback_bar"):
                self.offer_id = None
                self.feedback_bar.grid_remove()
                self.weekly_id = None
                self.weekly_bar.grid_remove()
        if self.transcript_role == "You" and text:
            self.output.insert("end", "\nAssistant\t", "Assistant")
            self.transcript_role = "Assistant"
        self.output.insert("end", text, "body" if self.transcript_role else ())
        self.output.see("end")
        self.output.configure(state="disabled")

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
        self.picker["values"] = [f"{w.executable}  ·  {w.title}" for w in self.choices]
        self.picker.set("")

    def stop_screen(self):
        self.speech_source_changed()
        self.actions.cancel_pending()
        self.capture_stopped.set()
        self.context.clear()
        if self.next_sample is not None:
            self.root.after_cancel(self.next_sample)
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
            if self.picker.current() < 0:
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
            self.next_sample = self.root.after(25, self.sample, watch)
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
                self.next_sample = self.root.after(50, check)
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
                self.next_sample = self.root.after(delay, self.sample, True)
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
        selected = self.frame_ids[prior] if prior >= 0 else None
        self.frame_ids = ids
        self.frame["values"] = ["No attachment"] + [
            f"{f.timestamp.astimezone():%H:%M:%S} · {f.origin}"
            for f, _ in self.session.frames
        ]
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
        self.native_onset = self.recording_review = None
        self.recording_origin = self.append_draft = None
        self.retired_players.clear()
        self.mic_activity = time.monotonic()
        mode = ("off", "wake", "chat", "conversation")[self.mode.current()]
        self.mic_mode = mode
        if mode == "off":
            if event is not None:
                self.discard_proposals()
            self.meter["value"] = 0
            self.mic_name.set("")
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
        # worker has offered but Tk has not displayed yet.
        if self.native and self.native.review:
            self.interrupt()
        self.clear_displayed_review()
        self.actions.cancel_pending()
        if self.lookup_window and self.lookup_window.winfo_exists():
            self.lookup_window.destroy()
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
                self.reconciliation.configure(text="Earlier turns · " + summary)
                self.reconciliation.pack(
                    side="bottom", anchor="w", before=self.status_line
                )
        self.context.clip_stop.set()
        self.coordinator.end_turn()
        self.show_side("")
        self.session.interrupt()
        self.speaker.cancel()
        if self.native:
            self.close_native_review()
            # Local replay must never become the next model's playback hint.
            if self.native.delivered:
                self.speaker.reply = self.speaker.marker = None
                self.reply = ""
                if span := self.output.tag_ranges("native"):
                    self.output.configure(state="normal")
                    self.output.delete(*span)
                    self.output.configure(state="disabled")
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
        self.reconciliation.configure(text="")
        self.reconciliation.pack_forget()
        self.advanced.withdraw()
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
        self.feedback_bar.grid_remove()
        self.weekly_bar.grid_remove()
        self.speaker.marker = None
        self.speaker.reply = None
        self.playback_status.set("")
        self.terms.delete(0, "end")
        self.listener.set_terms([])
        self.choices.clear()
        self.picker.set("")
        self.picker["values"] = ()
        self.add_memories.set(False)
        self.kind.current(0)
        self.dictated, self.reply, self.draft = "", "", None
        self.dictated_review = None
        self.dictated_origin = self.voice_submission = self.context.voice_start = None
        self.action_text = ""
        self.editor.delete("1.0", "end")
        self.status.set("Stopped")
        self.write("Session cleared. Microphone and screen off.", clear=True)

    def on_destroy(self, event):
        if event.widget is self.root:
            self.listener.cancel()
            if self.native:
                self.native.cancel()
            self.clear_displayed_review()
            self.context.shortcut_stop.set()
            if self.tick_id:
                self.root.after_cancel(self.tick_id)
                self.tick_id = None

    def close(self):
        if self.tick_id:
            self.root.after_cancel(self.tick_id)
            self.tick_id = None
        self.pause()
        self.speaker.close()
        self.root.destroy()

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
        self.listener.start("once")

    def queue_voice(self, tag, key, text):
        # Called from the listener thread. A preview or edit can arrive before
        # Tk processes this onset, even during the very same UI tick.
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
                origin = _Unconfirmed(frozenset(_player_choices(origin)))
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
            self.meter["value"] = int(text)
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
            current = self.current_review()
            token, shown, _ = self.displayed_review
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
                    origin = _Unconfirmed(frozenset(_player_choices(origin, *prompts)))
            # Direct UI events have no queue delay. For listener events even
            # an absent prompt at onset is binding, never infer it later.
            if epoch is None or (origin is token and shown is current):
                self.recording_review = current
            else:
                self.recording_review = _Unconfirmed(
                    frozenset(_player_choices(origin, current))
                )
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
            self.mic_label.set("Transcribing...")
        elif key == "failed":
            self.mode.current(0)
            self.change_mode()
            self.discard_review()
            self.status.set(text)
        elif key in ("voice", "parked"):
            interrupted = self.native_onset is tag
            self.native_onset = None
            review = _shared_review(self.recording_review, self.current_review())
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
            if len(text) > RECOVERY_CHARS:
                self.stop_and_cancel()
                self.status.set("Speech too long to recover. Nothing sent.")
                return
            if key == "parked" or append or len(text) > QUESTION_CHARS:
                self.speaker.suspend()
                self.review_voice(
                    text,
                    origin,
                    _Unconfirmed(frozenset(_player_choices(review))),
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
                previous = self.editor.get("1.0", "end").strip()
                if previous:
                    review = _shared_review(self.dictated_review, review)
                if not previous or not self.dictated_origin:
                    self.dictated_origin = origin
                self.editor.insert("end", (" " if previous else "") + text)
                self.dictated = self.editor.get("1.0", "end").strip()
                self.dictated_review = review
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
        self.manual_action(
            "suggest_experiment", context=self.editor.get("1.0", "end").strip()
        )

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
        self.related_button.configure(state="disabled" if blocked else "normal")
        if blocked:
            self.add_memories.set(False)
        self.lesson_exchange = None if blocked else exchange
        if self.service:
            label = "Lessons"
            if self.lesson_mode == "private":
                label += " · Private"
            elif self.memory_paused:
                label += " · Paused"
            elif self.lesson_mode == "pilot":
                label += (
                    " · Review task" if exchange and exchange.reminder() else " · Pilot"
                )
            self.lesson_button.configure(text=label)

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
        text = spoken or self.editor.get("1.0", "end").strip()
        if not text:
            self.discard_proposals()
            self.status.set("Enter or dictate some text first.")
            return
        key = control_phrase(text)
        if action == "Discuss" and self.immediate_control(key):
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
        if (
            action == "Discuss"
            and self.lookup_window
            and self.lookup_window.winfo_exists()
        ):
            if text.casefold().strip(".!? ") in SEARCH_APPROVALS:
                self.submit_lookup()
                return
            self.lookup_window.destroy()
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
            self.native_dialog.destroy()
            self.native_dialog = None

    def show_native_review(self, native, review):
        import tkinter as tk
        from tkinter import ttk

        p = review.preview
        dialog = self.native_dialog = tk.Toplevel(self.root)
        dialog.title("Review one task · Local trial")
        dialog.transient(self.root)
        dialog.bind("<Escape>", lambda _: self.pause())
        dialog.bind("<Control-Shift-M>", lambda _: self.stop_and_cancel())
        ttk.Label(
            dialog,
            text=(
                f"Save one task to {p.object_id} · revision {p.revision}\n"
                f"Share status with {p.recipient}\nDue {p.due}"
            ),
            wraplength=500,
        ).pack(anchor="w", padx=12, pady=8)
        words = tk.Text(dialog, wrap="word", width=64, height=14)
        words.insert("end", f"Title\n{p.title!r}\n\nTask\n{p.body!r}")
        words.configure(state="disabled")
        words.pack(fill="both", expand=True, padx=12)

        def choose(choice):
            if self.native is native and self.native_dialog is dialog:
                native.choose(review, choice)
                self.close_native_review()

        dialog.protocol("WM_DELETE_WINDOW", lambda: choose("cancel"))
        for label, choice in (
            ("Save once", "yes"),
            ("Skip", "skip"),
            ("Cancel all", "cancel"),
        ):
            ttk.Button(dialog, text=label, command=lambda c=choice: choose(c)).pack(
                side="left", padx=12, pady=8
            )
        self.status.set("Review the proposed task. No voice approval.")
        self.display_review()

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
                start = self.output.index("end-1c")
                self.write(self.reply)
                self.output.tag_add("native", start, "end-1c")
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

    def show_usage(self):
        import json
        import tkinter as tk
        import webbrowser
        from tkinter import ttk
        from tkinter.scrolledtext import ScrolledText

        from .plan_auth import USAGE

        window = tk.Toplevel(self.root)
        window.title("ChatGPT usage for this session")
        report = ScrolledText(window, width=86, height=18, wrap="word")
        report.pack(fill="both", expand=True)
        meter = self.plan_usage

        def refresh():
            summary, details = meter.display()
            report.configure(state="normal")
            report.delete("1.0", "end")
            report.insert(
                "end",
                summary + "\n\nInput / cached input / output / reasoning tokens\n"
                "Cached and reasoning counts are subsets. -- means unreported.\n\n"
                + details,
            )
            report.configure(state="disabled")

        def copy_report():
            window.clipboard_clear()
            window.clipboard_append(json.dumps(meter.snapshot(), indent=2))

        refresh()
        for label, command in (
            ("Refresh", refresh),
            ("Copy counters as JSON", copy_report),
            ("Manage usage", lambda: webbrowser.open(USAGE)),
        ):
            ttk.Button(window, text=label, command=command).pack(
                side="left", padx=6, pady=6
            )

    def tick(self):
        if self.tick_id:
            self.root.after_cancel(self.tick_id)
            self.tick_id = None
        if (
            getattr(self, "plan_usage", None)
            and self.usage_version != self.plan_usage.version
        ):
            self.usage_version = self.plan_usage.version
            self.usage_label.configure(text=self.plan_usage.display()[0])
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
        if (
            self.session.window or self.frame_ids
        ) and not self.end_capture.winfo_manager():
            self.end_capture.pack(side="right", before=self.screen_label, padx=6)
        elif not self.session.window and not self.frame_ids:
            self.end_capture.pack_forget()
        self.sharing.set("Frame selected" if self.frame.current() > 0 else "")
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
                            text, origin, _Unconfirmed(frozenset()), str(part)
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
        self.tick_id = self.root.after(50, self.tick)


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
    import tkinter as tk

    from .mcp_server import DEFAULT_DB, DEFAULT_VAULT
    from .memory import MemoryService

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
    factory = Client
    if args.workspace:
        from .workspace import Workspace

        factory = Workspace
    root = tk.Tk()
    if args.workspace:
        root.withdraw()
    factory(
        root,
        service,
        chat,
        args.exclude,
        LocalChat(args.text_model, budget=chat.budget if chat else None)
        if args.text_model
        else None,
    )
    try:
        root.mainloop()
    finally:
        service.close()


if __name__ == "__main__":
    main()
