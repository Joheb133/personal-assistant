"""Windows account and model picker shared by the desktop and Study Along."""

import queue
import subprocess
import sys
import webbrowser
from threading import Event, Thread

from .plan_auth import USAGE, Accounts, PlanError
from .plan_chat import PlanChat
from .provider_budget import BudgetError, ProviderBudget


def launch():
    subprocess.Popen(
        [sys.executable, "-m", "brain.model_settings"],
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def check_models(store, client, names, budget):
    prompt = "Reply with only the word ready."
    chats = [
        PlanChat(store, client, name, testing=True, budget=budget) for name in names
    ]
    slots = budget.reserve_many(len(chats))
    try:
        for chat in chats:
            chat.prepare(prompt, (), None, chat.style(prompt))
        for chat, slot in zip(chats, slots, strict=True):
            result = "".join(chat.stream(prompt, (), None, Event(), reservation=slot))
            if not result.strip():
                raise PlanError("Model check returned no text.")
    finally:
        for slot in slots:
            slot.release()


def main():
    import tkinter as tk
    from tkinter import messagebox, ttk

    root = tk.Tk()
    root.title("Assistant Models")
    bar = ttk.Frame(root, padding=18)
    bar.pack(fill="both", expand=True)
    bar.columnconfigure(0, weight=1)
    store = Accounts()
    budget = ProviderBudget(plan=True)
    results = queue.Queue()
    pending = False
    clients = []
    models = {}
    status = tk.StringVar()
    active = tk.StringVar()
    ttk.Label(bar, textvariable=active, font=("Segoe UI", 11, "bold")).grid(
        row=0, columnspan=3, sticky="w"
    )
    ttk.Label(
        bar,
        text="Settings apply to new desktop and Study Along sessions. ChatGPT receives submitted questions, recent turns and relevant lesson text. Selected images, enabled note excerpts and sources for requested drafts or research also go to OpenAI. Approved Wikipedia lookups send the search terms to Wikipedia. Audio and indexing stay local.",
        wraplength=515,
    ).grid(row=1, columnspan=3, sticky="w", pady=10)
    account = ttk.Combobox(bar, state="readonly", width=36)
    account.grid(row=2, columnspan=2, sticky="ew", pady=5)
    picker = ttk.Combobox(bar, state="readonly", width=36)
    picker.grid(row=4, columnspan=2, sticky="ew", pady=6)
    ttk.Label(
        bar,
        text="Optional second model for “Quick answer” requests, simple facts, brief conversation, clarifications and short side questions. Both models use the same ChatGPT account.",
        wraplength=510,
    ).grid(row=5, columnspan=3, sticky="w")
    quick = ttk.Combobox(bar, state="readonly", width=36)
    quick.grid(row=6, columnspan=2, sticky="ew", pady=6)
    ttk.Label(
        bar,
        text="ChatGPT controls plan allowance and credit use. The app can limit requests but cannot cap charges. Enabling sends one short test prompt per selected model.",
        wraplength=510,
    ).grid(row=7, columnspan=3, sticky="w", pady=5)
    ttk.Label(bar, textvariable=status, wraplength=510).grid(
        row=9, columnspan=3, sticky="w", pady=8
    )
    buttons = []

    def refresh(chosen=None):
        with store.locked() as data:
            current = data["active"]
            active.set(
                "Using ChatGPT plan · "
                + current[1]
                + (" · Quick " + data["quick"] if data.get("quick") else "")
                if current
                else "Local · Ollama"
            )
            clients[:] = list(data["accounts"]) + [None]
            labels = [
                p["email"]
                + " · "
                + c[-6:]
                + ("" if p.get("refresh_token") else " (signed out)")
                for c, p in data["accounts"].items()
            ]
            account["values"] = labels + ["Add a ChatGPT account"]
            account.current(clients.index(chosen or (current and current[0])))
        clear()

    def clear(*_):
        models.clear()
        picker.set("")
        picker["values"] = []
        quick.set("Use main model")
        quick["values"] = []
        status.set(
            "Choose Continue with ChatGPT or load models for a connected account."
        )

    def selected_client():
        return clients[account.current()]

    def poll():
        nonlocal pending
        try:
            ok, value, success = results.get_nowait()
        except queue.Empty:
            root.after(100, poll)
            return
        pending = False
        for button in buttons:
            button.configure(state="normal")
        account.configure(state="readonly")
        picker.configure(state="readonly")
        quick.configure(state="readonly")
        if ok:
            success(value)
        else:
            status.set(value)

    def start(message, work, success):
        nonlocal pending
        if pending:
            return
        pending = True
        status.set(message)
        for widget in [account, picker, quick, *buttons]:
            widget.configure(state="disabled")

        def run():
            try:
                results.put((True, work(), success))
            except (PlanError, BudgetError) as exc:
                results.put((False, str(exc), None))
            except Exception:  # noqa: BLE001 - keep credentials and HTTP diagnostics private
                results.put(
                    (
                        False,
                        "Could not verify the connection. Check your network and try signing in again.",
                        None,
                    )
                )

        Thread(target=run, daemon=True).start()
        root.after(100, poll)

    def load():
        client = selected_client()
        if not client:
            status.set("Continue with ChatGPT to add an account.")
            return

        def show(choices):
            models.update(choices)
            picker["values"] = [f"{name} ({slug})" for slug, name in choices.items()]
            quick["values"] = ["Use main model", *picker["values"]]
            with store.locked() as data:
                active_pair = data["active"]
                same = active_pair and active_pair[0] == client
                main = active_pair[1] if same else None
                other = data.get("quick") if same else None
            picker.current(list(models).index(main) if main in models else 0)
            quick.current(1 + list(models).index(other) if other in models else 0)
            status.set("Select a model, then choose Test and use.")

        clear()
        start("Loading your model list…", lambda: store.models(client), show)

    def signin():
        client = selected_client()

        def signed(issued):
            refresh(issued)
            load()

        start(
            "Complete sign-in in your browser within five minutes.",
            lambda: store.signin(client),
            signed,
        )

    def enable():
        if picker.current() < 0:
            status.set("Load models and select one first.")
            return
        client, model = selected_client(), list(models)[picker.current()]
        other = list(models)[quick.current() - 1] if quick.current() > 0 else None

        def test():
            models_to_test = [model]
            if other and other != model:
                models_to_test.append(other)
            check_models(store, client, models_to_test, budget)
            store.select(client, model, quick=other)
            with store.locked(write=True) as data:
                welcome = not data.get("welcomed")
                data["welcomed"] = True
            return welcome

        def done(welcome):
            refresh()
            status.set(
                "Model verified. Restart the desktop or start a new Study Along session."
            )
            if welcome:
                messagebox.showinfo(
                    "Using your ChatGPT plan",
                    "Eligible requests now use your ChatGPT plan. Manage usage and limits in ChatGPT settings.",
                )

        start("Testing access with a short prompt…", test, done)

    def signout():
        client = selected_client()
        if not client:
            return

        def done(revoked):
            refresh()
            status.set(
                "Signed out."
                if revoked
                else "Signed out locally. Remote revocation unconfirmed. Disconnect in ChatGPT settings."
            )

        start("Signing out…", lambda: store.signout(client), done)

    def local():
        store.select()
        refresh()
        status.set(
            "Local selected. Restart the desktop or start a new Study Along session."
        )

    def button(row, col, text, command, span=1):
        item = ttk.Button(bar, text=text, command=command)
        item.grid(row=row, column=col, columnspan=span, sticky="ew", padx=3, pady=4)
        buttons.append(item)

    button(2, 2, "Sign out", signout)
    button(3, 0, "Continue with ChatGPT", signin)
    button(3, 1, "Load models", load)
    button(3, 2, "Manage usage", lambda: webbrowser.open(USAGE))
    button(4, 2, "Test and use", enable)
    button(8, 0, "Use local Ollama", local)
    account.bind("<<ComboboxSelected>>", clear)
    refresh()
    root.mainloop()


if __name__ == "__main__":
    main()
