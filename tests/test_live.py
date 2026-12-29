"""Replay live events without microphone access, screenshots or a network."""

import json
import os
import time
from datetime import UTC, datetime, timedelta
from io import BytesIO
from threading import Event

import pytest

from brain import live_session
from brain.live_session import LiveSession, LocalChat, Observation, Window, respond
from brain.memory import MemoryService


def voice(session, turn, **fields):
    return Observation(
        session_id=session.id,
        turn_id=turn.id,
        origin="synthetic",
        text="Find my notes about learning languages",
        modality="voice",
        **fields,
    )


def test_replay_final_retry_and_recall(tmp_path):
    session = LiveSession()
    turn = session.begin()
    service = MemoryService(tmp_path / "vault", tmp_path / "index")
    partial = voice(session, turn, final=False)
    assert not session.accept(partial)
    assert not list(respond(partial, service, "Save", turn.stopped))
    with pytest.raises(PermissionError):
        list(respond(voice(session, turn), service, "Save", turn.stopped))
    note = voice(session, turn, retention="save", kind="interest")
    assert session.accept(note)
    assert not session.accept(note)
    first = list(respond(note, service, "Save", turn.stopped))
    assert service.read_memory(first[0].removeprefix("Saved "))["kind"] == "interest"
    assert first == list(respond(note, service, "Save", turn.stopped))
    assert len(list((tmp_path / "vault").rglob("*.md"))) == 1
    next_turn = session.begin()
    assert turn.stopped.is_set()
    assert not session.accept(note)
    assert not list(respond(note, service, "Save", turn.stopped))
    assert first[0].removeprefix("Saved ") in "".join(
        respond(voice(session, next_turn), service, "Find", next_turn.stopped)
    )
    assert (
        service.read_memory(first[0].removeprefix("Saved "))["locator"]
        == "live:synthetic"
    )
    service.close()


def test_window_identity_expiry_and_pause():
    time = datetime.now(UTC)
    session = LiveSession(excluded=["Private.exe"], clock=lambda: time)
    win = Window(3, 5, "whiteboard.exe", "Diagram")
    blocked = Window(3, 7, "private.EXE", "Hidden")
    with pytest.raises(PermissionError):
        session.select(blocked)
    with pytest.raises(PermissionError):
        session.sample(lambda _: win, pytest.fail)
    session.select(win)
    with pytest.raises(PermissionError):
        session.sample(lambda _: blocked, pytest.fail)
    session.select(win)
    for i in range(12):
        session.sample(lambda _: win, lambda _, i=i: bytes([i]))
    assert len(session.frames) == 8
    frame = session.frames[-1][0].attachment
    session.sample(lambda _: win, lambda _: b"\x0b")
    assert session.resolve(frame) == b"\x0b"
    time += timedelta(seconds=45)
    with pytest.raises(ValueError, match="expired"):
        session.resolve(frame)
    session.sample(lambda _: win, lambda _: b"new")
    turn = session.begin()
    session.history.append({"content": "temporary"})
    session.pause()
    assert turn.stopped.is_set()
    assert not session.frames and not session.history and not session.window
    assert not session.accept(voice(session, turn))


def test_window_changes_mid_capture():
    session = LiveSession()
    win = Window(2, 34, "example.exe", "Original")
    session.select(win)
    windows = iter([win, Window(2, 34, "example.exe", "Other")])
    with pytest.raises(PermissionError):
        session.sample(lambda _: next(windows), lambda _: b"discard")
    assert not session.frames and not session.window


def test_discussion_memory_opt_in():
    class Service:
        def recall(self, q, limit):
            assert limit == 3
            return {"results": [{"ref": "demo:abc", "excerpt": "example"}]}

    class Chat:
        def stream(self, question, *args):
            yield question

    session = LiveSession()
    turn = session.begin()
    note = voice(session, turn)
    assert list(respond(note, Service(), "Discuss", turn.stopped, chat=Chat())) == [
        note.text
    ]
    (answer,) = respond(
        note, Service(), "Discuss", turn.stopped, chat=Chat(), use_memories=True
    )
    assert "demo:abc" in answer and "example" in answer


def test_thinking_only_local_model_does_not_speak_drafts():
    from unittest.mock import Mock, patch

    conn = Mock()
    response = BytesIO(
        b'{"message":{"thinking":"draft"}}\n'
        b'{"message":{"content":"Lisbon."},"done":true}\n'
    )
    response.status = 200
    conn.getresponse.return_value = response
    chat = LocalChat("qwen3:4b")
    with patch.object(chat, "_checked_connection", return_value=(conn, True)):
        assert list(chat.stream("Ask", [], None, Event())) == ["Lisbon."]
    assert json.loads(conn.request.call_args.args[2])["think"] is True


def test_ollama_local_only_interrupt(monkeypatch):
    requests = []
    monkeypatch.setenv("AI_TEACHER_OLLAMA_PORT", "21434")
    model_info = {"capabilities": ["vision"], "details": {"format": "gguf"}}

    class Response(BytesIO):
        status = 200

    class Fake:
        def __init__(self, host, port, **kwargs):
            assert (host, port) == ("127.0.0.1", 21434)

        def request(self, method, path, body):
            requests.append((path, json.loads(body)))

        def getresponse(self):
            if requests[-1][0] == "/api/show":
                return Response(json.dumps(model_info).encode())
            return Response(
                b'{"message":{"content":"first."}}\n{"message":{"content":"second."},"done":true}\n'
            )

        def close(self):
            pass

    monkeypatch.setattr(live_session, "HTTPConnection", Fake)
    with pytest.raises(ValueError):
        LocalChat("fake:cloud")
    chat = LocalChat("fake")
    assert not chat.supports_images
    stop = Event()
    output = chat.stream("Ask", [], b"screen", stop)
    assert next(output) == "first."
    assert chat.supports_images
    assert requests[1][1]["messages"][-1]["images"] == ["c2NyZWVu"]
    assert requests[1][1]["think"] is False
    stop.set()
    assert not list(output)
    model_info["capabilities"] = []
    with pytest.raises(ValueError, match="vision"):
        list(chat.stream("Ask", [], b"screen", Event()))
    assert not chat.supports_images
    model_info["remote_host"] = "forbidden"
    with pytest.raises(ValueError, match="Remote"):
        list(chat.stream("Ask", [], b"screen", Event()))
    assert len(requests) == 4


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
def test_review_and_preload_require_deliberate_voice(desktop, monkeypatch):
    import tkinter as tk

    from brain.live import Client

    root = tk.Toplevel(desktop)
    root.withdraw()
    try:
        client = Client(root, None, None, [])
        client.terms.insert(0, "Searle, chain rule")
        client.set_terms()
        assert client.listener.engine.hotwords == "Searle, chain rule"
        client.editor.insert("end", "Separate draft")
        client.review.set(True)
        client.preload.set(True)
        starts, calls = [], []
        cues = []
        monkeypatch.setattr(client.speaker, "wake_cue", lambda: cues.append("wake"))
        monkeypatch.setattr(
            client.warmup, "start", lambda chat, **kw: starts.append(chat)
        )
        monkeypatch.setattr(
            client,
            "send",
            lambda action, spoken, *, reviewed_voice: calls.append(
                (action, spoken, reviewed_voice)
            ),
        )
        tag = client.listener.stop = Event()
        client.voice_event(tag, "onset", "")
        assert not starts and not cues
        client.mode.current(1)
        client.voice_event(tag, "onset", "")
        assert not starts and cues == ["wake"]
        client.voice_event(tag, "voice", "Who is Sir?")
        assert len(starts) == 1
        assert not calls and tag.is_set() and client.heard.get() == "Who is Sir?"
        client.heard.delete(0, "end")
        client.heard.insert(0, "Who is Searle?")
        client.submit_heard()
        client.submit_heard()
        assert calls == [("Discuss", "Who is Searle?", True)]
        assert client.editor.get("1.0", "end").strip() == "Separate draft"
        client.pause()
        assert client.listener.engine.hotwords is None and not client.heard.get()
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
def test_hands_free_discussion_preserves_draft_and_times_out(desktop):
    import tkinter as tk

    from brain.live import Client

    root = tk.Toplevel(desktop)
    root.withdraw()
    try:
        client = Client(root, None, None, [])
        client.editor.insert("end", "An unrelated draft")
        client.mode.current(2)
        tag = Event()
        client.listener.stop = tag
        client.run = lambda action, source: None
        client.voice_event(tag, "onset", "")
        client.voice_event(tag, "voice", "Explain this step.")
        assert client.action_text == "Explain this step."
        assert client.editor.get("1.0", "end").strip() == "An unrelated draft"
        client.mic_activity -= 901
        client.tick()
        assert tag.is_set() and client.mode.current() == 0
        client.voice_event(tag, "voice", "Late question.")
        assert client.action_text == "Explain this step."
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
def test_desktop_interruption(desktop):
    import tkinter as tk

    from brain.live import Client

    events = []

    class Speaker:
        def feed(self, text, final):
            events.append((text, final))

        def cancel(self):
            events.append("cancel")

    root = tk.Toplevel(desktop)
    root.withdraw()
    try:
        client = Client(root, None, None, [])
        client.speaker = Speaker()
        client.speak.set(True)
        turn = client.session.begin()
        client.messages.put((turn, "Discuss", "hello."))
        client.tick()
        client.stop()
        client.messages.put((turn, "Discuss", "dropped."))
        client.tick()
        assert events == [("hello.", False), "cancel"]
        client.pause()
        assert not client.session.turn
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
def test_desktop_lesson_can_continue_without_new_turn(desktop, monkeypatch):
    import tkinter as tk
    from types import SimpleNamespace

    from brain.live import Client

    root = tk.Toplevel(desktop)
    root.withdraw()
    chat = LocalChat("fake")
    client = Client(root, None, chat, [])
    output = []
    requests = []
    answer = "Your money earns interest.\n\nThe interest earns more interest.\n\nThat adds up."

    def generate(*args):
        requests.append(args)
        yield answer

    def until(done):
        deadline = time.monotonic() + 4
        while not done():
            assert time.monotonic() < deadline
            root.update()
            time.sleep(0.01)

    monkeypatch.setattr(chat, "_stream", generate)
    client.speaker.output = lambda data, rate, stop: output.append(data)
    client.speaker.factory = lambda: SimpleNamespace(
        create=lambda s, *a, **k: (s, 24000)
    )
    try:
        client.speak.set(True)
        assert client.waiting_cue.get() == "Off"
        client.send("Discuss", spoken="How does compound interest work?")
        until(lambda: len(output) >= 1 and client.session.history)
        assert output == ["Your money earns interest."]
        assert client.session.history[-1]["content"] == answer
        assert "go on" in client.playback_status.get()
        client.voice_event(client.listener.stop, "onset", "follow")
        client.send("Discuss", spoken="Go on.")
        until(lambda: client.speaker.reply.cursor == 2)
        assert output[-1] == "The interest earns more interest."
        client.send("Discuss", spoken="Read the rest.")
        until(lambda: client.speaker.reply.cursor == 3)
        assert output[-1] == "That adds up."
        assert len(requests) == 1
    finally:
        client.speaker.close()
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
def test_spoken_calibration_preserves_topic_and_resets_on_pause(desktop, monkeypatch):
    import tkinter as tk

    from brain.live import Client
    from brain.live_session import LocalChat

    root = tk.Toplevel(desktop)
    root.withdraw()
    try:
        model = LocalChat("fake")
        calls, audio = [], []

        def stream(question, history, image, stopped, style):
            calls.append((question, history, style))
            yield "It saves work. Want to go deeper?"

        monkeypatch.setattr(model, "_stream", stream)
        client = Client(root, None, model, [])
        client.speak.set(True)
        monkeypatch.setattr(
            client.speaker, "feed", lambda part, final: audio.append((part, final))
        )

        def say(text):
            audio.clear()
            client.send("Discuss", spoken=text)
            deadline = time.monotonic() + 3
            while not audio or not audio[-1][1]:
                root.update()
                time.sleep(0.01)
                assert time.monotonic() < deadline
            return "".join(part for part, _ in audio)

        assert "quick" in say("What is a KV cache?")
        assert not calls and not client.session.history
        assert say("I'm tired. Don't ask me questions.") == "It saves work."
        assert calls[0][:2] == ("What is a KV cache?", ())
        assert client.session.history[-1]["content"] == "It saves work."
        client.stop()
        assert "No questions" in say("What are my conversation settings?")
        assert len(client.session.history) == 2
        client.pause()
        assert "quick" in say("What is a KV cache?")
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
def test_synthetic_window_discussion(monkeypatch, tmp_path, desktop):
    import tkinter as tk

    from brain import live

    win = Window(3, 5, "whiteboard.exe", "Diagram")
    monkeypatch.setattr(live, "windows", lambda: [win])
    monkeypatch.setattr(live, "identify", lambda _: win)
    monkeypatch.setattr(live, "grab", lambda _: b"triangle")

    class Model:
        model = "test"

        def stream(self, question, history, image, stopped, *, plan):
            assert image == b"triangle"
            assert plan.request == question
            yield "Three sides."

    root = tk.Toplevel(desktop)
    root.withdraw()

    def wait_for(done):
        deadline = time.monotonic() + 3
        while not done():
            root.update()
            time.sleep(0.01)
            assert time.monotonic() < deadline

    try:
        service = MemoryService(tmp_path / "vault", tmp_path / "test.db")
        client = live.Client(root, service, Model(), [])
        client.list_windows()
        client.picker.current(0)
        client.snapshot(True)
        wait_for(lambda: client.frame_ids)
        client.frame.current(1)
        client.editor.insert("end", "What is this?")
        client.send("Discuss")
        wait_for(lambda: client.reply == "Three sides.")
        client.kind.set("idea")
        client.send("Save")
        wait_for(lambda: client.reply.startswith("Saved "))
        record = service.read_memory(client.reply.removeprefix("Saved "))
        assert record["kind"] == "idea" and record["body"] == "What is this?"
        service.capture_memory("Explore optics", kind="interest")
        client.briefing()
        wait_for(lambda: "Explore optics" in client.reply)
        service.capture_memory("John Searle and the Chinese Room", kind="discussion")
        service.capture_memory("Puzzle game prototype", kind="project")
        client.briefing()
        wait_for(lambda: client.offer_id and "rulebook" in client.reply)
        client.feedback("dismissed")
        wait_for(lambda: "Experiment dismissed" in client.reply)
        assert service.suggest_experiment("Searle") is None
        task = service.capture_memory("Plan a playtest", kind="task")
        service.revise_memory(task["ref"], "defer", until="2020-01-01T00:00:00+00:00")
        client.briefing()
        wait_for(lambda: client.weekly_id and "Plan a playtest" in client.reply)
        client.weekly("drop")
        wait_for(lambda: "Weekly reminder dropped" in client.reply)
        assert service.read_memory(task["ref"])["body"] == "Plan a playtest"
        assert not service.get_briefing()["weekly"]
        service.close()
        client.pause()
        assert not client.session.frames and not client.session.history
        assert not client.next_sample
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
def test_conversation_controls_without_buttons(desktop, tmp_path, monkeypatch):
    import tkinter as tk

    from brain.live import Client

    root = tk.Toplevel(desktop)
    root.withdraw()
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    service = MemoryService(tmp_path / "vault", tmp_path / "store.db", {})
    chat = LocalChat("fixture")
    calls = []

    def generate(question, history, image, stopped, style):
        if "solar wind" in question:
            yield '@suggest{"answer":"Charged particles stream from the Sun.","actions":['
            yield '{"name":"capture_memory","args":{"kind":"note","body":"solar wind"}},'
            yield '{"name":"recall","args":{"query":"auroras"}}]}'
            return
        if "KV cache" in question:
            assert "@suggest" in style
            yield "The cache can reuse earlier computations."
            return
        assert "@suggest" in style
        calls.append((question, history))
        if "bike" in question:
            yield "@sug"
            yield 'gest{"name":"capture_memory","args":{"kind":"idea","body":"build a bike"}}'
        else:
            yield "Let's explore that."

    monkeypatch.setattr(chat, "_stream", generate)
    client = Client(root, service, chat, [])

    def ask(text, typed=False):
        if typed:
            client.editor.delete("1.0", "end")
            client.editor.insert("end", text)
        client.send(spoken=None if typed else text)
        deadline = time.monotonic() + 3
        while client.status.get() != "Ready":
            assert time.monotonic() < deadline, client.status.get()
            root.update()
            time.sleep(0.005)
        return client.reply

    try:
        assert client.advanced.state() == "withdrawn"
        assert "Save that" in ask("What can you do right now?")
        assert "Saved" in ask("Remember this video idea: Travel home", typed=True)
        assert "Travel home" in ask("Find my notes about home")
        assert "0.9" in ask("Speak slower")
        assert client.speaker.speed == 0.9
        assert "Delete" in ask("Forget that idea")
        assert "Cancelled" in ask("Cancel")
        assert not calls
        assert "Save this" in ask("I'd like to build a bike")
        assert service.reindex_memories()["documents"] == 1
        assert "Saved" in ask("Yes")
        assert service.reindex_memories()["documents"] == 2
        assert "explore" in ask("Any thoughts about the moon?")
        assert calls[-1][1] == ()
        mixed_answer = ask(
            "Save a note: solar wind. Explain it and find my notes about auroras.",
            typed=True,
        )
        assert "Charged particles" in mixed_answer and "1 more" in mixed_answer
        assert "@suggest" not in mixed_answer
        assert "auroras" in ask("skip")
        assert "Cancelled" in ask("cancel all")
        assert service.reindex_memories()["documents"] == 2
        mixed = (
            "How do models process prompts? "
            * 60
            + "\n\nAnyways, I want to learn about KV cache tomorrow, can you add "
            "that to my vault as something to do tomorrow. Also, if I made any "
            "mistakes anywhere, let me know."
        )
        answer = ask(mixed, typed=True)
        assert "reuse earlier computations" in answer
        assert (
            client.session.history[-1]["content"]
            == "The cache can reuse earlier computations."
        )
        assert "learn about KV cache" in answer and "tomorrow" in answer
        assert "Cancelled" in ask("Cancel")
        assert service.reindex_memories()["documents"] == 2
        assert "tomorrow" in ask(mixed, typed=True)
        assert "Saved" in ask("Yes")
        assert service.reindex_memories()["documents"] == 3
        assert (
            service.read_memory(client.actions.focus["ref"])["body"]
            == "learn about KV cache"
        )
        assert "Save this" in ask("I'd like to build a bike")
        assert client.actions.pending
        stop = next(
            w
            for w in client.activity_bar.winfo_children()
            if w.cget("text") == "Stop mic & work"
        )
        stop.invoke()
        assert client.status.get() == "Stopped"
        assert not client.actions.pending
        assert "Saved" not in ask("Yes")
        assert service.reindex_memories()["documents"] == 3
        for phrase in ("Stop listening.", "Microphone off!", "Athena, stop listening."):
            assert "Save this" in ask("I'd like to build a bike")
            assert client.actions.pending
            client.mode.current(2)
            tag = client.listener.stop = Event()
            client.voice_event(tag, "voice", phrase)
            assert tag.is_set() and client.mode.current() == 0
            assert not client.actions.pending
            assert "Saved" not in ask("Yes", typed=True)
            assert service.reindex_memories()["documents"] == 3
        transcript = client.output.get("1.0", "end")
        assert "Travel home" in transcript and "moon" in transcript
        client.pause()
        assert "Travel home" not in client.output.get("1.0", "end")
        assert client.speaker.speed == 1 and not client.actions.focus
    finally:
        client.close()
        service.close()


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
@pytest.mark.parametrize("scale", [96 / 72, 144 / 72])
def test_conversation_layout_and_recovery(desktop, monkeypatch, scale):
    import tkinter as tk

    from brain.live import Client

    previous = desktop.tk.call("tk", "scaling")
    desktop.tk.call("tk", "scaling", scale)
    root = tk.Toplevel(desktop)
    try:
        root.geometry("+10000+10000")
        client = Client(root, None, None, [])
        root.update()
        assert client.output.winfo_height() > client.editor.winfo_height()
        client.editor.insert("1.0", "Separate draft")
        client.start_message("A question")
        client.write("One ")
        client.write("reply.")
        assert "You\tA question\nAssistant\tOne reply." in client.output.get(
            "1.0", "end"
        )
        client.start_message("Another question")
        client.write("A long answer. " * 150)
        client.cancel_request()
        assert client.status.get() == "Interrupted"
        root.update()
        client.review_bar.grid()
        client.heard.insert(0, "Review me")
        client.messages.put((client.session.turn, "Discuss", ValueError("Offline")))
        client.tick()
        root.geometry("780x400")
        root.update()
        assert client.status.get() == "Offline"
        assert client.output.dlineinfo("end-1c")
        assert client.output["state"] == "disabled"
        right = root.winfo_rootx() + root.winfo_width()
        bottom = root.winfo_rooty() + root.winfo_height()
        for widget in (client.editor, client.mode, *client.review_bar.winfo_children()):
            assert widget.winfo_ismapped()
            assert widget.winfo_rootx() + widget.winfo_width() <= right
            assert widget.winfo_rooty() + widget.winfo_height() <= bottom
        client.output.yview_moveto(0)
        root.update()
        root.geometry("900x600")
        root.update()
        assert client.output.dlineinfo("1.0")
        client.discard_review()
        client.context.pending = object()
        client.send(spoken="cancel")
        assert client.context.pending is None
        assert client.status.get() == "Review cancelled."
        sent = []
        monkeypatch.setattr(
            client, "send", lambda: sent.append(client.editor.get("1.0", "end-1c"))
        )
        client.submit_text()
        assert sent == ["Separate draft"]
        client.pause()
        assert "A question" not in client.output.get("1.0", "end")
    finally:
        root.destroy()
        desktop.tk.call("tk", "scaling", previous)


@pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")
@pytest.mark.parametrize("scale", [96 / 72, 144 / 72])
def test_busy_window_keeps_controls_and_transcript_readable(desktop, scale):
    import tkinter as tk
    from tkinter import font

    from brain.live import Client

    previous = desktop.tk.call("tk", "scaling")
    desktop.tk.call("tk", "scaling", scale)
    root = tk.Toplevel(desktop)
    try:
        root.geometry("+10000+10000")
        client = Client(root, None, None, [])
        client.start_message("A question")
        client.write("A long answer. " * 120)
        root.update()
        for size in ("900x600", "780x400"):
            root.geometry(size)
            root.update()
            for row in (0, 1, 5):
                bar = root.grid_slaves(row=row)[0]
                for widget in bar.winfo_children():
                    if widget.winfo_manager():
                        assert widget.winfo_ismapped()
                        assert widget.winfo_width() >= widget.winfo_reqwidth(), widget
        client.mic_label.set("Mic on · follow-ups (30s)")
        client.mic_name.set("Synthetic test microphone")
        client.playback_status.set("Replay paused · say go on to continue")
        client.work_status.set("Background task in progress")
        client.task("side", "Can you hear me?")
        root.update()
        answer = client.side_text.search("Yes, I'm here.", "1.0", exact=True)
        assert answer and client.side_text.dlineinfo(answer)
        assert client.side_text.dlineinfo(answer)[3] >= font.Font(
            root=root, font=client.side_text["font"]
        ).metrics("linespace")
        line = font.Font(root=root, font=client.output["font"]).metrics("linespace")
        assert client.output.winfo_height() - 2 * int(client.output["pady"]) >= 3 * line
        assert client.output.dlineinfo("end-1c")[3] >= line
        for widget in client.side_bar.winfo_children():
            assert widget.winfo_ismapped()
            assert widget.winfo_width() >= widget.winfo_reqwidth()
    finally:
        root.destroy()
        desktop.tk.call("tk", "scaling", previous)
