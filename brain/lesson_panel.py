"""Local task chooser and one-use lesson preview for the conversation window."""

import sqlite3
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from . import reasoning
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
        win.title("Lessons from saved subjects")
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
        ttk.Label(heading, text="Choose a subject", font=("Segoe UI", 13, "bold")).pack(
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
        self.kind = ttk.Combobox(
            bar, state="readonly", values=("Tasks", "Interests", "Notes"), width=11
        )
        self.kind.current(0)
        self.kind.pack(side="left", padx=(0, 6))
        self.kind.bind("<<ComboboxSelected>>", lambda _: self.refresh())
        entry = ttk.Entry(bar, textvariable=self.search)
        entry.pack(side="left", fill="x", expand=True)
        entry.bind("<Return>", lambda _: self.refresh())
        ttk.Button(bar, text="Find", command=self.refresh).pack(
            side="left", padx=(6, 0)
        )
        self.chooser = ttk.Combobox(frame, state="readonly", width=58)
        self.chooser.grid(row=2, column=0, sticky="ew")
        self.chooser.bind("<<ComboboxSelected>>", lambda _: self.select())
        self.caption = tk.StringVar()
        bar = ttk.Frame(frame)
        bar.grid(row=3, column=0, sticky="ew", pady=6)
        self.history = ttk.Button(bar, text="History", command=self.show_history)
        self.history.pack(side="right")
        ttk.Label(bar, textvariable=self.caption, wraplength=405).pack(side="left")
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
            text="Starting adds this subject to your study agenda without grading it. Leave sharing off to open the preview locally.",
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
            ("manual", "Saved subjects only"),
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
            else "New task reviews off. You can still add excerpts to saved subjects."
        )

    def close(self):
        self.client.lesson_panel = None
        self.window.destroy()

    def refresh(self):
        self.chooser.set("")
        self.tasks = []
        self.show(None)
        try:
            self.tasks = self.service.lesson_tasks(
                self.search.get().strip(), kind=self.kind.get()[:-1].lower()
            )
        except (OSError, sqlite3.Error, ValueError):
            self.message.set("Couldn't read the subject list. Try again.")
            return
        self.chooser.configure(
            values=[
                f"{_local_date(t['until_at']) if t['until_at'] else self.kind.get()[:-1]} · {t['ref'][-6:]} · {t['title'][:75]}"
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
            self.message.set(
                "Choose a saved subject. Only your selected excerpts can appear in the lesson."
            )
        else:
            self.message.set("No matching subjects. Change the category or search.")

    def show_history(self):
        if self.viewing:
            self.show(self.item)
            return
        if not self.item:
            return
        try:
            timeline = self.service.learner_history(self.item.ref)
        except (OSError, sqlite3.Error, KeyError, ValueError):
            self.refresh()
            self.message.set("The subject changed. Choose it again.")
            return
        self.viewing = True
        self.share.set(False)
        for button in (
            self.start,
            self.permission,
            self.check,
            self.attach,
            self.resolve,
            self.remove,
        ):
            button.configure(state="disabled")
        self.history.configure(text="Back to preview")
        self.caption.set("Local history · " + timeline["status"])
        lines = [reasoning.describe(r) for r in timeline["observations"]]
        if timeline.get("partial"):
            lines.append(
                "Long selection. Only the opening and closing passages were analysed."
            )
        lines.extend(reasoning.describe_selection(s) for s in timeline["selections"])
        _show(
            self.preview, "\n\n".join(lines) or "No saved discussion for this subject."
        )
        self.message.set(
            "History stays local. Return to the preview to choose what to share."
        )

    def show(self, item):
        self.item = item
        self.viewing = False
        self.history.configure(text="History")
        self.share.set(False)
        point = item.checkpoint if item else None
        available = item and (item.kind == "task" or point)
        for button, enabled in (
            (self.history, point),
            (self.attach, item and self.exchange),
            (self.remove, point),
            (
                self.resolve,
                point and (point["has_question"] or point["has_feedback"]),
            ),
            (self.start, available),
            (
                self.permission,
                available and (self.client.text_chat or self.client.chat),
            ),
            (self.check, available and self.client.conversation.allow_prompts),
        ):
            button.configure(state="normal" if enabled else "disabled")
        label = "Lesson preview"
        if point:
            label += " · Discussion on " + _local_date(point["submitted"])
            if point["turns"] > 1:
                label += f" · {point['turns']} updates"
            if not point["prepared"]:
                label += " · Using latest approved words"
        elif item:
            label += (
                " · Task only"
                if item.kind == "task"
                else " · Attach an explanation to begin"
            )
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
                    "" if self.exchange else "Discuss your example to attach it here."
                )
        except (KeyError, ValueError, OSError, sqlite3.Error):
            self.show(None)
            self.message.set(
                "Choose a personal task or subject title of up to 500 characters."
            )

    def review(self, reminder=None):
        if not self.exchange or not (self.item or reminder):
            return
        self.reminder = reminder
        self.target = (
            f"Task · {_local_date(reminder.until)} · {reminder.body}"
            if reminder
            else self.item.kind.capitalize() + " · " + self.item.task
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
        self.update_choice = None
        if not reminder and self.item.checkpoint:
            self.update_choice = ttk.Combobox(
                bar,
                state="readonly",
                width=23,
                values=("Add to history", "I changed my mind", "Replace all context"),
            )
            self.update_choice.current(0)
            self.update_choice.pack(side="left", padx=4)
            self.update_choice.bind(
                "<<ComboboxSelected>>", lambda _: self.explain_update()
            )
        self.save = ttk.Button(
            bar,
            text="Save task and excerpts" if reminder else "Save selection",
            command=self.save_selection,
        )
        self.save.pack(side="right")
        self.clear()
        self.message.set(
            "Save the reminder with your own words and optional tutor feedback. No model will be called."
            if reminder
            else "Save only your chosen words with this subject. The original note stays unchanged."
        )
        if self.update_choice:
            self.explain_update()

    def explain_update(self):
        self.message.set(
            (
                "Keep previous selections and add this discussion to the same subject.",
                "Keep dated history. This explanation revises the earlier view. Old questions and tutor feedback become historical.",
                "Remove all earlier selections and their analysis. Only this selection will remain.",
            )[self.update_choice.current()]
        )

    def save_selection(self):
        action = (
            ("append", "reconsider", "save")[self.update_choice.current()]
            if self.update_choice
            else "save"
        )
        if (
            action == "save"
            and self.update_choice
            and not messagebox.askyesno(
                "Replace all context",
                "Remove the full saved discussion history and dependent summaries for this subject? The note and formal reviews stay.",
                parent=self.window,
            )
        ):
            return
        self.edit(action)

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
        if self.update_choice:
            self.explain_update()
        else:
            self.message.set(
                "Review your words and check any tutor feedback before saving."
            )

    def edit(self, action):
        item = self.item
        if not item and not self.reminder:
            return
        saving = action in ("save", "append", "reconsider")
        if not saving:
            scope = (
                "all saved questions and tutor feedback"
                if action == "resolve"
                else "all lesson context"
            )
            if not messagebox.askyesno(
                "Update this subject",
                f"Remove {scope} from this subject and retire dependent summaries and queued work? The note, any reminder and reviews will stay.",
                parent=self.window,
            ):
                return
        try:
            if saving and (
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
            kwargs = {"exchange": self.exchange, **self.selected} if saving else {}
            updated = self.service.edit_lesson(
                item.ref, item.revision, action, **kwargs
            )
            if self.client.sync_memory():
                self.client.actions.focus = updated
                self.client.status.set(
                    "Lesson updated. Cleared the old session context."
                )
                return
            if saving:
                self.back()
            self.select()
            self.message.set(
                "Lesson context updated locally. Your study agenda is unchanged."
            )
        except ValueError as exc:
            self.message.set(str(exc))
        except (KeyError, OSError, sqlite3.Error):
            self.message.set("Couldn't verify the subject. Reopen it before retrying.")

    def begin(self):
        if self.viewing or not self.item:
            return
        lesson, share, questions = self.item, self.share.get(), self.questions.get()
        self.close()
        self.client.start_lesson(lesson, share, questions)
