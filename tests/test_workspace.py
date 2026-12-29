"""Study room lifecycle, with a disposable vault and no real devices or provider."""

import io
import json
import time
from queue import Queue
from unittest.mock import Mock

import pytest

from brain import voice, workspace
from brain.live import _SpeechOrigin
from brain.live_session import LocalChat
from brain.memory import MemoryService
from brain.provider_budget import ProviderBudget
from brain.spoken_draft import QUESTION_CHARS
from brain.usage import Usage


@pytest.fixture
def room(tmp_path, desktop, monkeypatch, request):
    import tkinter as tk

    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.setenv("AI_TEACHER_PRACTICE", "1")
    monkeypatch.setattr(voice, "ROOT", tmp_path)
    if phrase := getattr(request, "param", None):
        voice.save_wake(phrase)
        monkeypatch.setenv("AI_TEACHER_PRACTICE", "0")
    monkeypatch.setattr(workspace.Workspace, "connect", lambda _: None)
    events = []
    monkeypatch.setattr(
        workspace, "publish", lambda event, **data: events.append((event, data))
    )
    window = tk.Toplevel(desktop)
    window.withdraw()
    service = MemoryService(tmp_path / "vault", tmp_path / "index.db", {})
    chat = LocalChat("fake")
    monkeypatch.setattr(chat, "_stream", Mock(return_value=iter(["An eclipse."])))
    client = workspace.Workspace(window, service, chat, [])
    client.preload.set(False)
    monkeypatch.setattr(client.speaker, "output", Mock())
    monkeypatch.setattr(client.warmup, "start", Mock())
    monkeypatch.setattr(client.listener, "start", Mock())
    try:
        yield client, events
    finally:
        client.close()
        service.close()


@pytest.mark.parametrize(
    "invalid",
    [
        b"not JSON\n",
        b"[]\n",
        b'{"action":"pause"}\n',
        b'{"data":[]}\n',
        b'{"action":"pause","data":{}}',
        b"x" * 400001 + b"\n",
    ],
)
def test_bad_command_closes_the_channel(invalid):
    inbox = Queue()
    line = b'{"action":"review","data":{"on":true}}\n'
    workspace.read_commands(io.BytesIO(line + invalid + line), inbox)
    assert inbox.get_nowait() == ("review", {"on": True})
    assert inbox.get_nowait() is None
    assert inbox.empty()


@pytest.mark.parametrize("room", ["Blue Moon"], indirect=True)
def test_room_opens_with_saved_phrase_and_classic_can_change_it(room, monkeypatch):
    import tkinter as tk
    from tkinter import ttk

    import sounddevice as sd

    client, events = room
    assert events[1][1]["wakePhrase"] == "Blue Moon"
    assert client.mode.current() == 0
    monkeypatch.setattr(sd, "query_hostapis", list)
    monkeypatch.setattr(sd, "query_devices", list)
    monkeypatch.setattr(sd, "check_input_settings", Mock())
    monkeypatch.setattr(sd, "check_output_settings", Mock())
    client.audio_settings()
    dialog = next(
        w
        for w in client.root.winfo_children()
        if isinstance(w, tk.Toplevel) and w.title() == "Audio settings"
    )
    controls = dialog.winfo_children()[0].winfo_children()
    field = next(
        w for w in controls if isinstance(w, ttk.Combobox) and w.get() == "Blue Moon"
    )
    field.set("Luna")
    next(
        w for w in controls if isinstance(w, ttk.Button) and w["text"] == "Save"
    ).invoke()
    assert voice.configured_wake() == client.listener.wake_phrase == "Luna"
    assert (
        client.mode.current() == 0 and client.mode["values"][3] == "Luna + follow-ups"
    )


def test_room_wake_setting_is_shared_only_outside_practice(room):
    client, events = room
    client.dispatch("wakePhrase", {"phrase": "Athena"})
    assert "Athena" in client.mode["values"][1]
    assert voice.configured_wake() == "Hey Jarvis"
    client.practice = False
    client.mode.current(3)
    client.mic_mode = "conversation"
    with pytest.raises(ValueError):
        client.dispatch("wakePhrase", {"phrase": "!"})
    assert client.mic_mode == "conversation"
    client.dispatch("wakePhrase", {"phrase": "Blue Moon"})
    client.listener.start.assert_called_once_with("off")
    client.push_state()
    assert events[-1][1]["wakePhrase"] == "Blue Moon"
    assert events[-1][1]["mode"] == "off"
    assert voice.configured_wake() == "Blue Moon"


def test_room_rejects_bad_commands_and_never_opens_the_microphone_on_load(room):
    client, events = room
    assert events[0][1]["practice"] and events[1][1]["mode"] == "off"
    assert client.root.state() == "withdrawn"
    for action, data in [
        ("microphone", {"mode": "always"}),
        ("review", {"on": "yes"}),
        ("send", {"mode": "Save", "text": "moon", "kind": "other"}),
        ("send", {"mode": "Discuss", "text": "x" * (QUESTION_CHARS + 1)}),
        ("send", {"mode": "Discuss", "text": "hello\0there"}),
    ]:
        with pytest.raises(ValueError):
            client.dispatch(action, data)
    client.dispatch("microphone", {"mode": "chat"})
    client.listener.start.assert_called_once_with("chat")
    client.dispatch("pause", {})
    client.push_state()
    assert events[-1][1]["mode"] == "off"
    assert events[-2][0] == "reset"
    client.chat._stream.assert_not_called()


def test_lesson_is_local_until_explicit_one_use_choice(room, monkeypatch):
    client, events = room
    client.service.capture_memory("Learn about solar eclipses", kind="task")
    client.library({"query": "solar", "kind": "task", "request": 3})
    item = events[-1][1]["items"][0]
    assert set(item) == {"id", "title", "date"}
    with pytest.raises(ValueError):
        client.select_subject({"id": "personal:guess"})
    client.select_subject(item)
    key = events[-1][1]["id"]
    opening = Mock()
    monkeypatch.setattr(client, "start_lesson", opening)
    data = {"id": key, "questions": True, "share": False}
    with pytest.raises(ValueError):
        client.begin({**data, "share": "false"})
    opening.assert_not_called()
    client.begin(data)
    assert opening.call_args.args[1:] == (False, True)
    with pytest.raises(ValueError):
        client.begin(data)
    opening.assert_called_once()
    client.chat._stream.assert_not_called()


def test_pause_revokes_previews_and_clears_drafts(room):
    client, events = room
    client.service.capture_memory("Why is the sky blue?", kind="interest")
    client.library({"query": "", "kind": "interest"})
    item = events[-1][1]["items"][0]
    client.select_subject(item)
    key = events[-1][1]["id"]
    origin = _SpeechOrigin(time.monotonic(), client.speech_source(), True)
    client.review_voice("How does this work?", origin, None, "Check it")
    client.push_state()
    draft_id = events[-1][1]["draftId"]
    assert events[-1][1]["draft"]
    with pytest.raises(ValueError):
        client.handle_draft({"choice": "send", "id": draft_id + 1, "text": "edited"})
    with pytest.raises(ValueError):
        client.send_text({"mode": "Discuss", "text": "ignore draft"})
    client.pause()
    client.push_state()
    assert not events[-1][1]["draft"]
    with pytest.raises(ValueError):
        client.begin({"id": key, "questions": True, "share": True})
    with pytest.raises(ValueError):
        client.select_subject(item)
    with pytest.raises(ValueError):
        client.handle_draft({"choice": "send", "id": draft_id, "text": "edited"})
    client.chat._stream.assert_not_called()


def test_only_the_current_rendered_prompt_can_enable_a_spoken_answer(room, monkeypatch):
    client, _ = room
    current = Mock(return_value=object())
    monkeypatch.setattr(client, "current_review", current)
    client.display_review()
    first = client.pending_display
    assert first and client.displayed_review[2] is None
    current.return_value = object()
    client.acknowledge(first)
    assert client.displayed_review[2] is None
    client.display_review()
    for stale in (first, True, None, "2"):
        client.acknowledge(stale)
        assert client.displayed_review[2] is None
    client.acknowledge(client.pending_display)
    assert client.displayed_review[2] and not client.pending_display
    current.return_value = None
    client.display_review()
    assert client.displayed_review == (None, None, 0)


def test_native_tools_return_to_same_session_without_hidden_capture(room, monkeypatch):
    client, events = room
    monkeypatch.setattr(client.root, "deiconify", Mock())
    monkeypatch.setattr(client.root, "lift", Mock())
    session = client.session
    client.open_classic()
    assert events[-1] == ("classic", {"visible": True})
    client.dispatch("microphone", {"mode": "chat"})
    client.listener.start.assert_not_called()
    client.return_to_room()
    assert events[-1] == ("classic", {"visible": False})
    assert client.session is session and client.mic_mode == "off"
    assert not client.shortcuts.get() and not client.session.window


def test_usage_publishes_changes_and_is_independent_of_pause(room):
    client, events = room
    meter = client.plan_usage = Usage(20)
    call = meter.start("example")
    client.push_state()
    assert events[-1][0] == "usage" and events[-1][1]["calls"][0]["running"]
    meter.update(
        call,
        running=False,
        input_tokens=17,
        cached_tokens=3,
        output_tokens=2,
        elapsed_ms=55,
    )
    client.push_state()
    client.push_state()
    client.pause()
    client.push_state()
    counts = [data for event, data in events if event == "usage"]
    assert len(counts) == 2 and counts[-1] == meter.snapshot()


@pytest.mark.parametrize(
    "installed,cloud", [(True, True), (True, False), (False, True), (False, False)]
)
def test_launcher_can_open_with_or_without_electron_or_ollama(
    tmp_path, monkeypatch, installed, cloud
):
    import json
    import sys

    from brain import desktop, plan_chat

    monkeypatch.setattr(desktop, "PORTABLE", tmp_path / "empty")
    monkeypatch.setattr(desktop, "WORKSPACE", tmp_path)
    monkeypatch.setattr(plan_chat, "selected", lambda: cloud)
    monkeypatch.setattr(
        sys, "argv", ["brain.desktop", "--workspace", "--exclude", "demo.exe"]
    )
    monkeypatch.setenv("ELECTRON_RUN_AS_NODE", "1")
    monkeypatch.setenv("AI_TEACHER_LOCAL_MODEL", "unexpected")
    launch = Mock()
    monkeypatch.setattr(desktop.subprocess, "run", launch)
    shell = tmp_path / "node_modules" / "electron" / "dist" / "electron.exe"
    if installed:
        shell.parent.mkdir(parents=True)
        shell.touch()
    desktop.main()
    env = launch.call_args.kwargs["env"]
    command = launch.call_args.args[0]
    assert env["AI_TEACHER_OUTLINES_ONLY"] == "1"
    assert "AI_TEACHER_LOCAL_MODEL" not in env
    if installed:
        assert command == [str(shell), str(tmp_path)]
        assert (
            "ELECTRON_RUN_AS_NODE" not in env
            and env["AI_TEACHER_UI_PYTHON"] == sys.executable
        )
        flags = json.loads(env["AI_TEACHER_UI_ARGS"])
    else:
        assert command[:3] == [sys.executable, "-m", "brain.live"]
        flags = command[3:]
    assert "demo.exe" in flags and "KeePass.exe" in flags and "1Password.exe" in flags
    assert ("--plan" in flags) is cloud
    assert "--model" not in flags


def test_room_guide_reads_current_settings_without_starting_discussion(room):
    client, events = room
    # Leave only one call for the subsequent subject question.
    client.chat.budget = ProviderBudget(plan=False, max_requests=1)

    def ask(question):
        events.clear()
        client.dispatch("send", {"id": 42, "text": question, "mode": "Discuss"})
        deadline = time.monotonic() + 4
        while client.running_turn:
            client.root.update()
            time.sleep(0.01)
            assert time.monotonic() < deadline, client.status.get()
        return "".join(item["text"] for kind, item in events if kind == "answer")

    assert "local guide" in ask("How do you work?")
    assert "My lessons" in ask("How do I start a lesson?")
    assert "fake" in ask("Which model are you using?")
    assert "don't automatically" in ask("How do you decide what to remember?")
    assert "Review speech is off" in ask("What are your settings?")
    client.dispatch("review", {"on": True})
    client.dispatch("notes", {"on": True})
    text = ask("What are your settings?")
    assert "Review speech is on" in text and "related notes is on" in text
    assert "can't verify" in ask("Search your docs for teleportation")
    assert not client.session.history
    client.chat._stream.assert_not_called()
    assert ask("How does human memory work?") == "An eclipse."
    client.chat._stream.assert_called_once()


def test_spoken_question_uses_model_selected_evidence_and_no_lesson_material(room):
    client, events = room
    client.session.history.append({"role": "user", "content": "private prior turn"})
    client.dispatch("notes", {"on": True})
    client.chat._stream.side_effect = [
        iter(['["stream', 'ing","latency"]']),
        iter(["I queue each sentence ", "while the model is still writing."]),
    ]
    question = (
        "Do you stream um your TTS as soon as I guess the chats, the L L M, Luna's "
        "output comes through or do you wait for the whole output to finish?"
    )
    client.send(spoken=question)
    deadline = time.monotonic() + 4
    while client.running_turn:
        client.root.update()
        time.sleep(0.01)
        assert time.monotonic() < deadline
    select, answer = client.chat._stream.call_args_list
    assert select.args[0] == question and "170 characters" not in select.args[4]
    for call in (select, answer):
        assert call.args[1:3] == ((), None)
        assert "private prior turn" not in str(call)
    packet = json.loads(answer.args[0])
    assert packet["question"] == question
    assert set(packet["reference"]) == {"streaming", "latency"}
    assert "170 characters" in packet["reference"]["streaming"]
    assert "related notes" not in answer.args[0]
    assert not packet["session"]
    assert len(client.session.history) == 1
    assert not client.actions.pending and not client.lesson_exchange
    reply = "".join(item["text"] for kind, item in events if kind == "answer")
    assert reply == "I queue each sentence while the model is still writing."


def test_discussion_stream_uses_the_existing_session_and_can_be_cleared(room):
    client, events = room
    client.dispatch(
        "send", {"id": 42, "text": "What causes a lunar eclipse?", "mode": "Discuss"}
    )
    client.push_state()
    assert events[-1][1]["busy"]
    deadline = time.monotonic() + 4
    while client.running_turn:
        client.root.update()
        time.sleep(0.01)
        assert time.monotonic() < deadline, client.status.get()
    client.push_state()
    assert not events[-1][1]["busy"]
    assert ("submitted", {"id": 42}) in events
    assert ("question", {"text": "What causes a lunar eclipse?"}) in events
    assert (
        "".join(item["text"] for kind, item in events if kind == "answer")
        == "An eclipse."
    )
    assert len(client.session.history) == 2
    client.pause()
    assert not client.session.history
