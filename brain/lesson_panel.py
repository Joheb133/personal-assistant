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
        self.reminder = None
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
        heading = ttk.Frame(frame)
        heading.grid(row=0, sticky="ew")
        ttk.Label(heading, text="Choose a task", font=("Segoe UI", 13, "bold")).pack(
            side="left"
        )
        self.plan = ttk.Button(
            heading,
            text="Review tomorrow’s task…",
            command=lambda: self.review(self.exchange.reminder()),
        )
        if self.exchange and self.exchange.reminder():
            self.plan.pack(side="right")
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
        options = ttk.LabelFrame(
            frame, text="Discussion excerpts · this session", padding=6
        )
        options.grid(row=10, sticky="ew", pady=(10, 0))
        self.mode = tk.StringVar(value=client.lesson_mode)
        for value, label in (
            ("manual", "Saved tasks only"),
            ("pilot", "Review new tasks"),
            ("private", "Private · no excerpts"),
        ):
            ttk.Radiobutton(
                options,
                text=label,
                variable=self.mode,
                state="disabled"
                if value == "pilot" and client.memory_paused
                else "normal",
                value=value,
                command=self.change_mode,
            ).pack(side="left", padx=5)
        ttk.Label(
            win, textvariable=self.message, foreground="#175665", wraplength=550
        ).grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 12))
        self.refresh()

    def change_mode(self):
        client = self.client
        mode = self.mode.get()
        if mode == client.lesson_mode:
            return
        if "private" in (mode, client.lesson_mode):
            if not messagebox.askokcancel(
                "Start a fresh session",
                "Switching clears the current chat, draft and microphone session. "
                "Private blocks discussion excerpts. Explicit saves and model requests still work.",
                parent=self.window,
            ):
                self.mode.set(client.lesson_mode)
                return
            client.pause()
            client.lesson_mode = mode
            client.set_exchange(None)
            return
        client.lesson_mode = mode
        client.set_exchange(None)
        self.exchange = None
        self.plan.pack_forget()
        self.show(self.item)
        self.message.set(
            "In your next discussion, follow your explanation with “I want to learn about caching tomorrow, "
            "can you add that to my vault?” Open Lessons to review it. Nothing saves automatically."
            if mode == "pilot"
            else "New task reviews off. You can still add excerpts to saved tasks."
        )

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
        if self.exchange and self.exchange.reminder():
            self.message.set(
                "Review tomorrow’s task above to save it with selected words from this discussion."
            )
        elif self.client.memory_paused:
            self.message.set(
                "Discussion memory paused for this vault. Say “resume memory” to allow selection."
            )
        elif self.client.lesson_mode == "private":
            self.message.set(
                "Private session. You can open saved lessons. New discussions cannot be attached."
            )
        elif self.tasks:
            self.message.set("Choose a saved task. Due reminders appear first.")
        else:
            self.message.set(
                "No matching tasks. Save a task first or change your search."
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
            self.client.actions.focus = note
            if self.client.lesson_mode != "private":
                self.message.set(
                    "" if self.exchange else "Discuss your example to add it to a task."
                )
        except (KeyError, ValueError, OSError, sqlite3.Error):
            self.show(None)
            self.message.set(
                "Choose an available personal task of up to 500 characters."
            )

    def review(self, reminder=None):
        if not self.exchange or not (self.item or reminder):
            return
        self.reminder = reminder
        self.target = (
            f"Task · {_local_date(reminder.until)} · {reminder.body}"
            if reminder
            else "Task · " + self.item.task
        )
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
        _show(self.words, reminder.discussion if reminder else self.exchange.learner)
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
        self.save = ttk.Button(
            bar,
            text="Save task and excerpts" if reminder else "Save with task",
            command=lambda: self.edit("save"),
        )
        self.save.pack(side="right")
        self.clear()
        self.message.set(
            "Save the reminder with your own words and optional tutor feedback. No model will be called."
            if reminder
            else "Only the chosen text is saved locally. This replaces any previous lesson context."
        )

    def back(self):
        self.reminder = None
        self.review_frame.destroy()
        self.main.grid()
        self.message.set("")

    def clear(self):
        self.selected.clear()
        _show(self.chosen, self.target)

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
            self.target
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
        if not item and not self.reminder:
            return
        if action != "save":
            scope = (
                "the question and tutor feedback"
                if action == "resolve"
                else "all lesson context"
            )
            if not messagebox.askyesno(
                "Update this task",
                f"Remove {scope} from this task and retire dependent summaries and queued work? Your task, reminder and reviews will stay.",
                parent=self.window,
            ):
                return
        try:
            if action == "save" and (
                self.client.lesson_panel is not self
                or self.client.lesson_exchange is not self.exchange
            ):
                raise ValueError("The discussion changed. Review it again.")
            if action == "save" and self.reminder:
                if self.reminder != self.exchange.reminder():
                    raise ValueError("The reminder changed. Review it again.")
                task = self.service.save_lesson_task(self.exchange, **self.selected)
                self.client.actions.focus = task
                self.client.set_exchange(None)
                self.close()
                self.client.status.set(
                    "Saved task and excerpts locally · "
                    + _local_date(self.reminder.until)
                )
                return
            kwargs = (
                {"exchange": self.exchange, **self.selected} if action == "save" else {}
            )
            self.service.edit_lesson(item.ref, item.revision, action, **kwargs)
            if self.client.sync_memory():
                self.client.status.set(
                    "Lesson updated. Cleared the old session context."
                )
                return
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
