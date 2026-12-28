"""Local task chooser and one-use lesson preview for the conversation window."""

import sqlite3
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .lesson import LIMITS, Lesson


def _local_date(stamp):
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime("%d %b %Y")
    except (ValueError, TypeError, OSError, OverflowError):
        return "Date unavailable"


def _text(parent, height):
    return ScrolledText(
        parent,
        wrap="word",
        width=64,
        height=height,
        padx=10,
        pady=8,
        font=("Segoe UI", 10),
        relief="solid",
        borderwidth=1,
        state="disabled",
        exportselection=False,
    )


def _show(box, text):
    box.configure(state="normal")
    box.delete("1.0", "end")
    box.insert("1.0", text)
    box.configure(state="disabled")


class LessonPanel:
    """A local preview is neither a study commitment nor a sharing grant."""

    def __init__(self, client):
        self.client = client
        self.service = client.service
        self.exchange = client.lesson_exchange
        self.item = None
        self.window = win = tk.Toplevel(client.root)
        win.title("Lessons from saved tasks")
        win.transient(client.root)
        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", lambda _: self.close())
        win.columnconfigure(0, weight=1)
        win.rowconfigure(0, weight=1)
        self.message = tk.StringVar()
        self.share = tk.BooleanVar(value=False)
        self.questions = tk.BooleanVar(value=client.conversation.allow_prompts)
        self.search = tk.StringVar()
        self.main = frame = ttk.Frame(win, padding=16)
        frame.grid(row=0, column=0, sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(4, weight=1)
        ttk.Label(frame, text="Choose a task", font=("Segoe UI", 13, "bold")).grid(
            sticky="w"
        )
        bar = ttk.Frame(frame)
        bar.grid(row=1, column=0, sticky="ew", pady=(8, 4))
        entry = ttk.Entry(bar, textvariable=self.search)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _: self.refresh())
        ttk.Button(bar, text="Find tasks", command=self.refresh).pack(
            side="left", padx=(6, 0)
        )
        self.chooser = ttk.Combobox(frame, state="readonly", width=58)
        self.chooser.grid(row=2, column=0, sticky="ew")
        self.chooser.bind("<<ComboboxSelected>>", lambda _: self.select())
        self.caption = tk.StringVar()
        ttk.Label(frame, textvariable=self.caption, wraplength=540).grid(
            row=3, column=0, sticky="w", pady=8
        )
        self.preview = _text(frame, 10)
        self.preview.grid(row=4, column=0, sticky="nsew")
        bar = ttk.Frame(frame)
        bar.grid(row=5, column=0, sticky="ew", pady=8)
        self.attach = ttk.Button(bar, text="Use last discussion…", command=self.review)
        self.resolve = ttk.Button(
            bar, text="Mark resolved", command=lambda: self.edit("resolve")
        )
        self.remove = ttk.Button(
            bar, text="Remove context…", command=lambda: self.edit("remove")
        )
        for button in (self.attach, self.resolve, self.remove):
            button.pack(side="left", padx=(0, 6))
        chat = client.text_chat or client.chat
        provider = (
            "ChatGPT · " + chat.model
            if getattr(chat, "cloud", False) is True
            else "the local model"
        )
        self.permission = ttk.Checkbutton(
            frame,
            variable=self.share,
            text=f"Send only this preview once to {provider}",
        )
        self.permission.grid(row=6, column=0, sticky="w")
        self.check = ttk.Checkbutton(
            frame, variable=self.questions, text="Allow a follow-up question"
        )
        self.check.grid(row=7, column=0, sticky="w")
        ttk.Label(
            frame,
            wraplength=540,
            text="Starting adds this task to your study agenda without grading it. Leave sharing off to open your notes locally.",
        ).grid(row=8, column=0, sticky="w", pady=8)
        self.start = ttk.Button(frame, text="Start lesson", command=self.begin)
        self.start.grid(row=9, column=0, sticky="e")
        ttk.Button(frame, text="Close", command=self.close).grid(
            row=9, column=0, sticky="w"
        )
        ttk.Label(
            win, textvariable=self.message, foreground="#175665", wraplength=550
        ).grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 12))
        self.refresh()

    def close(self):
        self.client.lesson_panel = None
        self.window.destroy()

    def refresh(self):
        self.chooser.set("")
        self.tasks = []
        self.show(None)
        try:
            self.tasks = self.service.lesson_tasks(self.search.get().strip())
        except (OSError, sqlite3.Error, ValueError):
            self.message.set("Couldn't read the task list. Try again.")
            return
        self.chooser.configure(
            values=[
                f"{_local_date(t['until_at']) if t['until_at'] else 'Task'} · {t['ref'][-6:]} · {t['title'][:75]}"
                for t in self.tasks
            ]
        )
        self.message.set(
            "Choose a saved task. Due reminders appear first."
            if self.tasks
            else "No matching tasks. Save a task first or change your search."
        )

    def show(self, item):
        self.item = item
        self.share.set(False)
        point = item.checkpoint if item else None
        for button, enabled in (
            (self.attach, item and self.exchange),
            (self.remove, point),
            (
                self.resolve,
                point and (point["open_question"] or point["tutor_feedback"]),
            ),
            (self.start, item),
            (self.permission, item and (self.client.text_chat or self.client.chat)),
            (self.check, item and self.client.conversation.allow_prompts),
        ):
            button.configure(state="normal" if enabled else "disabled")
        label = "Lesson preview"
        if point:
            label += " · Discussion on " + _local_date(point["submitted"])
            if not point["prepared"]:
                label += " · Using reviewed excerpts while preparation is pending"
        elif item:
            label += " · Task only"
        self.caption.set(label)
        _show(self.preview, item.preview() if item else "")

    def select(self):
        index = self.chooser.current()
        if index < 0:
            return
        try:
            note = self.service.read_memory(self.tasks[index]["ref"])
            self.show(Lesson.from_note(note))
            self.message.set(
                "" if self.exchange else "Discuss your example to add it to a task."
            )
        except (KeyError, ValueError, OSError, sqlite3.Error):
            self.show(None)
            self.message.set(
                "Choose an available personal task of up to 500 characters."
            )

    def review(self):
        if not self.item or not self.exchange:
            return
        self.share.set(False)
        self.main.grid_remove()
        self.selected = {}
        self.review_frame = box = ttk.Frame(self.window, padding=16)
        box.grid(row=0, column=0, sticky="nsew")
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        ttk.Label(
            box,
            text="Highlight your own words, then choose what to keep.",
            font=("Segoe UI", 11, "bold"),
        ).grid(row=0, sticky="w")
        self.words = _text(box, 5)
        self.words.grid(row=1, sticky="nsew", pady=4)
        _show(self.words, self.exchange.learner)
        buttons = ttk.Frame(box)
        buttons.grid(row=2, sticky="ew")
        for key, label in (
            ("reasoning", "My explanation"),
            ("question", "My open question"),
        ):
            ttk.Button(buttons, text=label, command=lambda k=key: self.pick(k)).pack(
                side="left"
            )
        self.feedback = _text(box, 4)
        self.feedback.grid(row=3, sticky="ew", pady=4)
        _show(self.feedback, self.exchange.tutor or "No completed tutor answer.")
        ttk.Button(
            box,
            text="Keep selected tutor feedback",
            command=lambda: self.pick("feedback"),
            state="normal" if self.exchange.tutor else "disabled",
        ).grid(row=4, sticky="w")
        self.chosen = _text(box, 5)
        self.chosen.grid(row=5, sticky="ew", pady=8)
        bar = ttk.Frame(box)
        bar.grid(row=6, sticky="ew")
        ttk.Button(bar, text="Back", command=self.back).pack(side="left")
        ttk.Button(bar, text="Clear selection", command=self.clear).pack(
            side="left", padx=6
        )
        ttk.Button(bar, text="Save with task", command=lambda: self.edit("save")).pack(
            side="right"
        )
        self.clear()
        self.message.set(
            "Only the chosen text is saved locally. This replaces any previous lesson context."
        )

    def back(self):
        self.review_frame.destroy()
        self.main.grid()
        self.message.set("")

    def clear(self):
        self.selected.clear()
        _show(self.chosen, "Task · " + self.item.task)

    def pick(self, key):
        widget = self.feedback if key == "feedback" else self.words
        ranges = widget.tag_ranges("sel")
        value = widget.get(*ranges).strip() if ranges else ""
        if not value or len(value) > LIMITS[key]:
            self.message.set(
                f"Highlight up to {LIMITS[key]} characters in the matching passage."
            )
            return
        self.selected[key] = value
        _show(
            self.chosen,
            "Task · "
            + self.item.task
            + "".join(
                f"\n\n{label} · {self.selected[field]}"
                for field, label in (
                    ("reasoning", "My explanation"),
                    ("question", "My open question"),
                    ("feedback", "Tutor feedback"),
                )
                if field in self.selected
            ),
        )
        self.message.set(
            "Review your words and check any tutor feedback before saving."
        )

    def edit(self, action):
        item = self.item
        if not item:
            return
        if action != "save":
            scope = (
                "the question and tutor feedback"
                if action == "resolve"
                else "all lesson context"
            )
            if not messagebox.askyesno(
                "Update this task",
                f"Remove {scope} from this task? Your task and reviews will stay.",
                parent=self.window,
            ):
                return
        try:
            kwargs = (
                {"exchange": self.exchange, **self.selected} if action == "save" else {}
            )
            self.service.edit_lesson(item.ref, item.revision, action, **kwargs)
            if action == "save":
                self.back()
            self.select()
            self.message.set(
                "Lesson context updated locally. Your study agenda is unchanged."
            )
        except ValueError as exc:
            self.message.set(str(exc))
        except (KeyError, OSError, sqlite3.Error):
            self.message.set("Couldn't verify the task. Reopen it before retrying.")

    def begin(self):
        if not self.item:
            return
        lesson, share, questions = self.item, self.share.get(), self.questions.get()
        self.close()
        self.client.start_lesson(lesson, share, questions)
