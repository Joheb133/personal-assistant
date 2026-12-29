"""The Windows client with a recording transport, synthetic tools and no devices."""

import json
import os
import time
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from statistics import median
from threading import Event
from types import SimpleNamespace

import pytest

from brain import client_actions, coordinator, desktop_turn, voice, workspace
from brain.agent_memory import MemoryAdapter, SelectedMemory
from brain.agent_policy import ClientGrant, ContextSource, Permission, Scope, compact
from brain.agent_types import Call, Reply
from brain.capabilities import PlayerChoice
from brain.client_context import Clarification, Origin, Passage, select_context
from brain.desktop_turn import Binding
from brain.intents import intent, isolated_control, review_reply
from brain.inventory import CAPABILITIES, TOOLS
from brain.live_session import Chat
from brain.memory import MemoryService
from brain.playback import playback_command
from brain.provider_budget import ProviderBudget, encode

pytestmark = pytest.mark.skipif(os.name != "nt", reason="optional Windows desktop")

PROMPT = "Which project uses a centreboard?"
SECRET = "never display or send this field"
SEARCH = Call("one", "search", {"query": "boat"})
READ = Call("two", "read", {"ref": "private-row-id"})
SAVE = Call(
    "three",
    "save_record",
    {
        "title": "Hull",
        "body": "Fold a paper hull",
        "due": "2027-01-03",
    },
)


def allow(call, *, share=True, reuse="once"):
    tool = TOOLS[call.name]
    fields = {
        "read": {"body"},
        "search": {"results.ref", "results.title"},
        "recent": {"results.title"},
        "save_record": {"status", "due"},
    }[call.name]
    return Permission(
        operation=CAPABILITIES[tool.operation].id,
        projection=tool.id,
        arguments=call.arguments,
        observe=frozenset() if tool.review else frozenset(fields),
        disclose=frozenset(fields) if share else frozenset(),
        retain=tool.review,
        act=tool.review,
        reuse=reuse,
    )


def batch(*calls, text=""):
    return Reply(
        text,
        calls,
        tuple(
            {
                "type": "function_call",
                "call_id": c.call_id,
                "name": c.name,
                "arguments": compact(c.arguments),
            }
            for c in calls
        ),
    )


class Fixture:
    """Trusted composition for one submission. Recording is for assertions only."""

    def __init__(self, *steps, permissions=(), purpose="direct", idle_seconds=900):
        self.steps = iter(steps)
        self.permissions = permissions
        self.purpose = purpose
        self.idle_seconds = idle_seconds
        self.recipient = "synthetic/offline"
        self.sent = []
        self.invoked = []
        self.records = {}
        self.rows = [{"ref": READ.arguments["ref"], "title": "Dinghy", "path": SECRET}]

    def prepare(self, note, stop):
        source = ContextSource(ref="lesson", revision="v2")
        self.scope = Scope(
            client="desktop",
            mode="standalone",
            owner="synthetic",
            task="lesson",
            recipient=self.recipient,
            submission=note.turn_id,
            activation=note.session_id,
            object_id="paper models",
            revision="version 2",
            available=frozenset(p.operation for p in self.permissions),
            context_sources=(source,),
        )

        def passages():
            for kind, text in (("exchange", "Old spelling"), ("correction", "Dinghy")):
                yield Passage(
                    origin=Origin.of(self.scope),
                    source=source,
                    at=note.timestamp,
                    activation=note.session_id,
                    text=text,
                    kind=kind,
                    key="boat",
                    speaker="user",
                )

        selected = select_context(
            self.scope,
            note.text,
            passages(),
            now=datetime.now(UTC),
            purpose=self.purpose,
            task_ref=self.scope.task,
            source_ref=source.ref,
            idle_seconds=self.idle_seconds,
            clock=desktop_turn.monotonic,
        )
        if isinstance(selected, Clarification):
            return selected
        self.grant = ClientGrant(
            scope=self.scope,
            prompt=note.text,
            expires=desktop_turn.monotonic() + 180,
            permissions=self.permissions,
            context=selected.permission(reuse="turn"),
        )
        return Binding(self, self, lambda: self.grant, selected)

    def active(self):
        return self.scope

    def invoke(self, scope, action, tool, args, fields, stopped):
        if stopped() or self.scope != scope:
            raise RuntimeError(SECRET)
        self.invoked.append((tool.name, args, fields))
        if tool.review:
            self.records.setdefault(args["operation_id"], args)
            return {
                "status": "verified",
                "ref": SECRET,
                "due": args["due"],
                "receipt_revision": scope.revision,
            }
        if tool.name == "read":
            return {"ref": args["ref"], "body": "Pivoting foil", "path": SECRET}
        return {"results": self.rows, "private": SECRET}

    def complete(self, request, stopped):
        if stopped():
            raise RuntimeError(SECRET)
        self.sent.append(request)
        item = next(self.steps)
        return item(request, stopped) if callable(item) else item


class Legacy(Chat):
    model = "offline"
    answer = "Ordinary answer."

    def __init__(self):
        self.sent = []
        self.budget = ProviderBudget(plan=False)

    def prepare(self, question, history, image, style):
        body = [question, history, style]
        self.budget.check_context(encode(body), image)
        return body

    def _stream(self, question, history, image, stopped, style, *, reservation=None):
        with reservation or self.budget.reserve(stopped=stopped) as slot:
            body = self.prepare(question, history, image, style)
            self.budget.dispatch(slot, encode(body))
            self.sent.append((question, history, style))
            yield self.answer


def controller(monkeypatch, service=None):
    monkeypatch.setattr(voice, "preferences", dict)
    monkeypatch.setattr(workspace.Workspace, "connect", lambda _: None)
    events = []
    monkeypatch.setattr(
        workspace, "publish", lambda event, **fields: events.append((event, fields))
    )
    client = workspace.Workspace(service, Legacy(), [])
    client.events = events
    client.speaker._start = lambda: None
    client.speak.set(True)
    try:
        yield client
    finally:
        client.close()


@pytest.fixture
def ui(monkeypatch):
    yield from controller(monkeypatch)


@pytest.fixture
def stored_ui(monkeypatch, tmp_path):
    service = MemoryService(tmp_path / "vault", tmp_path / "brain.db", {})
    try:
        yield from controller(monkeypatch, service)
    finally:
        service.close()


@pytest.fixture
def worker(ui):
    """Run both real speech threads. Replace only synthesis and device output."""
    speaker = ui.speaker
    heard, errors = [], []
    model = SimpleNamespace(create=lambda phrase, *a, **k: (phrase, 24000))
    speaker.factory = lambda: model
    speaker.output = lambda phrase, rate, stop: heard.append(phrase)
    speaker.error = errors.append
    del speaker._start
    yield model, heard
    assert not errors


def wait(ui, check):
    deadline = time.monotonic() + 3
    while not check():
        assert time.monotonic() < deadline, ui.status.get()
        time.sleep(0.002)
        ui.tick()


def finished(ui):
    wait(ui, lambda: ui.native and ui.native.delivered)
    return ui.reply


def transcript(ui):
    # Reconstruct only text retained by the renderer, never hidden IPC fields.
    parts = []
    for event, fields in ui.events:
        if event == "reset" or fields.get("clear"):
            parts.clear()
        if event == "retireNative":
            parts = [item for item in parts if not item.get("native")]
        if event in ("answer", "question"):
            parts.append(fields)
    return "".join(item["text"] for item in parts)


def output(request):
    return json.loads(request.items[-1]["output"])


def unavailable(*args):
    raise OSError(SECRET)


def legacy_preview(ui):
    """Use two session-only speed changes to exercise the ordinary preview."""
    ui.send(spoken="Speak slower and speak normally.")
    wait(ui, lambda: ui.status.get() == "Ready")
    assert "0.9" in ui.reply and ui.actions.pending
    assert ui.current_review() is ui.actions.pending
    return ui.actions.pending


def deletion_preview(ui):
    note = ui.service.capture_memory("Disposable paper boat")
    ui.actions.focus = note
    ui.send(spoken="Forget that note.")
    wait(ui, lambda: ui.pending_display)
    ui.dispatch("shown", {"id": ui.pending_display, "kind": "answer"})
    assert ui.actions.pending and ui.displayed_review[2]
    return note["ref"]


@pytest.mark.parametrize(
    "timing",
    ["blurred", "refocused", "queued", "unseen", "buffered", "backlog", "held"],
)
def test_late_yes_cannot_delete_a_note_after_blur(stored_ui, timing):
    ui = stored_ui
    ref = deletion_preview(ui)
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    if timing not in ("unseen", "buffered"):
        ui.listener.emit(tag, "onset", "")
        if timing == "held":
            ui.listener.emit(tag, "holding", "")
        if timing != "queued":
            ui.tick()
    if timing == "backlog":
        for _ in range(13):
            ui.inbox.put(("review", {"on": False}))
        ui.inbox.put(("toolsBlur", {}))
        ui.receive()
    else:
        ui.dispatch("toolsBlur", {})
    if timing == "unseen":
        ui.listener.emit(tag, "onset", "")
    if timing not in ("blurred", "backlog"):
        ui.dispatch("shown", {"id": ui.pending_display, "kind": "answer"})
    if timing == "buffered":
        ui.listener.onset_at = ui.displayed_review[2]
        ui.listener.emit(tag, "onset", "")
    if timing == "held":
        ui.listener.emit(tag, "resumed", "")
    ui.listener.emit(tag, "voice", "Yes.")
    ui.tick()
    wait(ui, lambda: ui.running_turn is None)
    assert ui.service.read_memory(ref)
    assert "review changed" in ui.status.get() and not ui.chat.sent


@pytest.mark.parametrize("typed", [False, True])
def test_fresh_reply_after_refocus_can_delete_only_the_reviewed_note(stored_ui, typed):
    ui = stored_ui
    ref = deletion_preview(ui)
    old = ui.review_version
    ui.dispatch("answerHidden" if typed else "toolsBlur", {"id": old})
    ui.push_state()
    assert ui.previous_state["reviewId"] is None and ui.pending_display > old
    yes = {"mode": "Discuss", "text": "Yes"}
    ui.editor.set("Yes")
    ui.submit_text()
    assert ui.actions.pending and "fresh reply" in ui.status.get()
    with pytest.raises(ValueError):
        ui.dispatch("send", {**yes, "reviewId": ui.pending_display})
    ui.dispatch("shown", {"id": ui.pending_display, "kind": "answer"})
    ui.dispatch("answerHidden", {"id": old})
    ui.push_state()
    version = ui.previous_state["reviewId"]
    assert version > old
    for stale in (old, None, True):
        with pytest.raises(ValueError):
            ui.dispatch("send", {**yes, "reviewId": stale})
    assert ui.service.read_memory(ref)
    if typed:
        ui.dispatch("send", {**yes, "reviewId": version})
    else:
        ui.mode.current(2)
        tag = ui.listener.stop = Event()
        ui.listener.emit(tag, "onset", "")
        ui.listener.emit(tag, "voice", "Yes.")
        ui.tick()
    wait(ui, lambda: ui.running_turn is None)
    with pytest.raises(KeyError):
        ui.service.read_memory(ref)
    assert not ui.current_review() and not ui.chat.sent


@pytest.mark.parametrize(
    "words", ["No", "No, thank you.", "Skip this.", "Yes, please."]
)
def test_stale_typed_reply_cannot_advance_a_multi_action_review(ui, words):
    first = legacy_preview(ui)
    ui.acknowledge(ui.pending_display)
    old = ui.review_version
    ui.dispatch("toolsBlur", {})
    ui.acknowledge(ui.pending_display)
    packet = {"mode": "Discuss", "text": words, "reviewId": old}
    with pytest.raises(ValueError, match="fresh reply"):
        ui.dispatch("send", packet)
    assert ui.actions.pending is first and ui.speaker.speed == 1
    ui.dispatch("send", {**packet, "reviewId": ui.review_version})
    wait(ui, lambda: ui.status.get() == "Ready")
    assert ui.actions.pending and ui.actions.pending is not first
    assert ui.speaker.speed == (0.9 if words.startswith("Yes") else 1)
    assert not ui.chat.sent


def test_replacing_a_mixed_draft_retires_only_the_displayed_dictation(
    stored_ui, monkeypatch
):
    ui = stored_ui
    ref = deletion_preview(ui)
    old = ui.review_version
    ui.dispatch("toolsBlur", {})
    ui.acknowledge(ui.pending_display)
    monkeypatch.setattr(ui.listener, "start", lambda mode: None)
    ui.dispatch("dictate", {"text": "Yes"})
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", "please")
    ui.tick()
    assert ui.dictated == "Yes please"
    with pytest.raises(ValueError, match="fresh reply"):
        ui.dispatch("send", {"mode": "Discuss", "text": ui.dictated, "reviewId": old})
    assert ui.service.read_memory(ref)
    version = next(data["id"] for event, data in ui.events if event == "dictated")
    for stale in (version - 1, True, None):
        ui.dispatch("discardDictation", {"id": stale})
        assert ui.dictated and ui.dictated_origin and ui.dictated_review
    ui.dispatch("discardDictation", {"id": version})
    assert not ui.dictated and not ui.dictated_review and not ui.dictated_origin
    ui.dispatch(
        "send", {"mode": "Discuss", "text": "Yes", "reviewId": ui.review_version}
    )
    wait(ui, lambda: ui.running_turn is None)
    with pytest.raises(KeyError):
        ui.service.read_memory(ref)
    assert not ui.chat.sent


@pytest.mark.parametrize("stale_onset", [False, True])
def test_clear_during_second_dictation_keeps_only_its_own_onset(
    stored_ui, monkeypatch, stale_onset
):
    ui = stored_ui
    ref = deletion_preview(ui)
    monkeypatch.setattr(ui.listener, "start", lambda mode: None)
    ui.dispatch("dictate", {"text": ""})
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", "Yesterday")
    ui.tick()
    old = ui.dictation_version
    assert ui.dictated == "Yesterday"

    ui.dispatch("toolsBlur", {})
    ui.acknowledge(ui.pending_display)
    ui.dispatch("dictate", {"text": ui.dictated})
    tag = ui.listener.stop = Event()
    if stale_onset:
        ui.listener.emit(tag, "onset", "")
        ui.tick()
        ui.dispatch("toolsBlur", {})
        ui.acknowledge(ui.pending_display)
    ui.dispatch("discardDictation", {"id": old})
    if not stale_onset:
        ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", "Yes")
    ui.tick()
    ui.dispatch("discardDictation", {"id": old})
    assert ui.dictated == "Yes" and ui.dictated_origin
    ui.dispatch(
        "send", {"mode": "Discuss", "text": "Yes", "reviewId": ui.review_version}
    )
    wait(ui, lambda: ui.running_turn is None)
    if stale_onset:
        assert ui.service.read_memory(ref)
        assert "review changed" in ui.status.get()
    else:
        with pytest.raises(KeyError):
            ui.service.read_memory(ref)
    assert not ui.chat.sent


@pytest.mark.parametrize(
    "words",
    ["Cancel all.", "Stop listening.", "Privacy pause.", "No, explain the keel."],
)
def test_old_typed_receipt_does_not_block_stops_or_discussion(ui, words):
    legacy_preview(ui)
    ui.acknowledge(ui.pending_display)
    old = ui.review_version
    session = ui.session.id
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    ui.dispatch("toolsBlur", {})
    ui.acknowledge(ui.pending_display)
    ui.dispatch("send", {"mode": "Discuss", "text": words, "reviewId": old})
    wait(ui, lambda: ui.running_turn is None)
    assert not ui.current_review() and ui.speaker.speed == 1
    if words == "No, explain the keel.":
        assert len(ui.chat.sent) == 1 and ui.chat.sent[0][0] == words
    else:
        assert not ui.chat.sent
        if words != "Cancel all.":
            assert tag.is_set() and ui.mode.current() == 0
        assert (session != ui.session.id) == (words == "Privacy pause.")


@pytest.mark.parametrize("route", ["reviewed", "dictated", "continued"])
def test_speech_edit_cannot_recover_approval_after_refocus(
    stored_ui, monkeypatch, route
):
    ui = stored_ui
    ref = deletion_preview(ui)
    ui.mode.current(0 if route == "dictated" else 2)
    ui.review.set(True)
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", "Yesterday")
    ui.tick()
    ui.dispatch("toolsBlur", {})
    ui.acknowledge(ui.pending_display)
    if route == "dictated":
        ui.dispatch(
            "send", {"mode": "Discuss", "text": "Yes", "reviewId": ui.review_version}
        )
    else:
        if route == "continued":
            monkeypatch.setattr(ui.listener, "start", lambda mode: None)
            ui.append_heard()
            tag = ui.listener.stop = Event()
            ui.listener.emit(tag, "onset", "")
            ui.listener.emit(tag, "voice", "please")
            ui.tick()
            assert ui.heard.get() == "Yesterday please"
        ui.dispatch("draft", {"choice": "send", "id": ui.draft_version, "text": "Yes"})
    assert "review changed" in ui.status.get() and not ui.chat.sent
    assert ui.service.read_memory(ref)


@pytest.mark.parametrize(
    "words",
    ["Second", "Explain the keel.", "Stop listening.", "Privacy pause.", "Cancel."],
)
def test_focus_loss_keeps_player_choice_local_and_allows_other_speech(
    ui, words, monkeypatch
):
    monkeypatch.setattr("brain.windows.media_result", unavailable)
    ui.actions.players = PlayerChoice(time.monotonic() + 30, "pause", ("Second",))
    ui.display_review()
    ui.acknowledge(ui.pending_display)
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    session = ui.session.id
    ui.listener.emit(tag, "onset", "")
    ui.tick()
    ui.dispatch("toolsBlur", {})
    ui.acknowledge(ui.pending_display)
    ui.listener.emit(tag, "voice", words)
    ui.tick()
    wait(ui, lambda: ui.running_turn is None)
    assert not ui.current_review()
    if words == "Explain the keel.":
        assert len(ui.chat.sent) == 1 and ui.chat.sent[0][0] == words
    else:
        assert not ui.chat.sent
        if words == "Second":
            assert "review changed" in ui.status.get()
        if words in ("Stop listening.", "Privacy pause."):
            assert tag.is_set() and ui.mode.current() == 0
        assert (session != ui.session.id) == (words == "Privacy pause.")


def native_preview(ui):
    fixture = Fixture(batch(SAVE), permissions=(allow(SAVE),))
    ui.send(spoken=PROMPT, native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    ui.acknowledge(
        ui.pending_display
    )  # Display the prompt before accepting fresh speech.
    assert ui.current_review() is ui.native_dialog
    return fixture


@pytest.mark.parametrize(
    "route",
    [
        "typed",
        "selected",
        "spoken",
        "reviewed",
        "dictation",
        "Save",
        "Find",
        "think",
        "stale",
        "ordinary",
    ],
)
def test_save_once_label_never_writes_a_task_or_a_markdown_note(
    stored_ui, tmp_path, route
):
    ui = stored_ui
    fixture = native_preview(ui)
    old = ui.native
    if route in ("spoken", "reviewed", "dictation"):
        ui.review.set(route == "reviewed")
        ui.mode.current(0 if route == "dictation" else 2)
        tag = ui.listener.stop = Event()
        ui.listener.emit(tag, "onset", "")
        ui.listener.emit(tag, "voice", "Save once.")
        ui.tick()
        assert not ui.native and not ui.heard.get() and not ui.editor.get().strip()
    else:
        if route in ("stale", "ordinary"):
            ui.cancel_request()
            if route == "ordinary":
                legacy_preview(ui)
        ui.editor.set("Save once")
        if route in ("Save", "Find"):
            ui.send(route)
        elif route == "think":
            ui.task("think")
        elif route == "selected":
            ui.send(native=fixture.prepare)
        else:
            ui.submit_text()
        if route in ("typed", "selected"):
            assert (
                ui.native is old and ui.native_dialog and not old.review.ready.is_set()
            )
            choose(ui, "Skip")
            finished(ui)
        elif ui.status.get().startswith("Working"):
            wait(ui, lambda: ui.status.get() == "Ready")
    assert (
        "verified" not in old.outcomes and not fixture.records and not fixture.invoked
    )
    assert not ui.current_review() and not ui.coordinator.work
    assert not ui.service.recall()["results"] and not list(
        (tmp_path / "vault").rglob("*.md")
    )
    assert len(fixture.sent) == 1 and not ui.chat.sent and ui.chat.budget.requests == 1


@pytest.mark.parametrize("new_prompt", [False, True])
def test_one_off_save_once_draft_cannot_become_a_note_or_approve_a_later_preview(
    stored_ui, tmp_path, new_prompt
):
    ui = stored_ui
    words = "Please save once."
    assert isolated_control(words) and not review_reply(words) and not intent(words)
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", words)
    ui.tick()
    assert ui.dictated == words
    if new_prompt:
        fixture = native_preview(ui)
    ui.submit_text()
    if new_prompt:
        assert not ui.native and not fixture.records and not fixture.invoked
    else:
        wait(ui, lambda: ui.status.get() == "Ready")
    assert not ui.chat.sent and not ui.service.recall()["results"]
    assert not list((tmp_path / "vault").rglob("*.md"))


def test_actual_save_button_writes_only_the_reviewed_synthetic_task(
    stored_ui, tmp_path
):
    ui = stored_ui
    fixture = Fixture(
        batch(SAVE), Reply("The hull is ready."), permissions=(allow(SAVE),)
    )
    ui.send(spoken=PROMPT, native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    choose(ui, "Save once")
    assert finished(ui) == "The hull is ready."
    assert ui.native.outcomes == ("verified",) and len(fixture.records) == 1
    assert not ui.service.recall()["results"] and not list(
        (tmp_path / "vault").rglob("*.md")
    )
    ui.send("Save", spoken="A separate ordinary note.")
    wait(ui, lambda: ui.status.get() == "Ready")
    assert len(list((tmp_path / "vault").rglob("*.md"))) == 1
    assert (
        ui.service.read_memory(ui.actions.focus["ref"])["body"].strip()
        == "A separate ordinary note."
    )


@pytest.mark.parametrize("review_speech", [False, True])
@pytest.mark.parametrize(
    "words", ["Please pause all.", "Could you cancel background task?"]
)
def test_polite_local_stops_after_native_interruption_never_disclose_history(
    ui, review_speech, words
):
    ui.send(spoken="Explain buoyancy.")
    wait(ui, lambda: ui.status.get() == "Ready")
    session = ui.session.id
    history = tuple(ui.session.history)
    assert history
    work = ui.coordinator.work = coordinator.Job("think", "An unrelated job.")
    fixture = native_preview(ui)
    ui.mode.current(2)
    ui.review.set(review_speech)
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.tick()
    assert not ui.native
    ui.listener.emit(tag, "voice", words)
    ui.tick()
    assert work.stop.is_set() and not ui.coordinator.work
    assert not ui.heard.get() and len(fixture.sent) == 1 and not fixture.invoked
    assert len(ui.chat.sent) == 1 and ui.chat.budget.requests == 2
    if words == "Please pause all.":
        assert (
            ui.session.id != session
            and not ui.session.history
            and not ui.mode.current()
        )
        assert "Explain buoyancy." not in transcript(ui) and tag.is_set()
    else:
        assert coordinator.command(words) == ("cancel_work", "")
        assert (
            ui.mode.current() == 2
            and not tag.is_set()
            and tuple(ui.session.history) == history
        )
        assert "cleared" in ui.playback_status.get()


@pytest.mark.parametrize(
    "words",
    [
        "Yes, please!",
        "Jarvis, please confirm.",
        "Can you confirm?",
        "No, thank you.",
        "Cancel, please.",
        "Skip this.",
        "Save it.",
        "Save once",
        "Approve",
        "Approve this search.",
        "Please, share this once.",
        "Cancel the search",
        "Please stop listening.",
    ],
)
def test_native_selection_cannot_reuse_or_forward_an_ordinary_decision(ui, words):
    legacy_preview(ui)
    fixture = Fixture(Reply(SECRET))
    ui.editor.set(words)
    ui.send(native=fixture.prepare)
    assert not ui.current_review() and not ui.native
    # Submitting the stale decision again, even as a transcript, stays local.
    ui.send(spoken=words, native=fixture.prepare)
    assert not ui.native and not fixture.sent and not ui.chat.sent
    assert ui.speaker.speed == 1 and not ui.chat.budget.requests
    assert not ui.session.history and SECRET not in transcript(ui)


@pytest.mark.parametrize("draft", [False, True])
def test_legacy_voice_decision_cannot_cross_to_a_native_preview(ui, draft):
    legacy_preview(ui)
    ui.acknowledge(ui.pending_display)
    receipt = ui.displayed_review[0]
    ui.review.set(draft)
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    ui.voice_event(tag, "onset", "")
    assert ui.recording_review is receipt
    if draft:
        ui.voice_event(tag, "voice", "Yes, please.")
        assert ui.heard_review is receipt
    fixture = native_preview(ui)
    old, review = ui.native, ui.native.review
    if draft:
        ui.submit_heard()
    else:
        ui.voice_event(tag, "voice", "Yes, please.")
    assert "review changed" in ui.status.get()
    assert not ui.native and not ui.current_review() and old.turn.stopped.is_set()
    old.choose(review, "yes")
    assert review.choice == "cancel" and not fixture.invoked
    assert len(fixture.sent) == 1 and ui.speaker.speed == 1 and not ui.chat.sent


def test_interrupted_native_decision_cannot_approve_a_later_legacy_prompt(ui):
    fixture = native_preview(ui)
    old, receipt = ui.native, ui.displayed_review[0]
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    ui.voice_event(tag, "onset", "")
    assert old.turn.stopped.is_set() and not ui.native_dialog
    assert ui.recording_review is receipt
    legacy_preview(ui)
    ui.voice_event(tag, "voice", "Yes, do it.")
    assert not ui.actions.pending and ui.speaker.speed == 1
    assert not fixture.invoked and not ui.chat.sent
    # A fresh reply to the same visible ordinary preview can still approve it.
    legacy_preview(ui)
    ui.acknowledge(ui.pending_display)
    receipt = ui.displayed_review[0]
    ui.voice_event(tag, "onset", "")
    assert ui.recording_review is receipt
    ui.voice_event(tag, "voice", "Yes, do it.")
    wait(ui, lambda: ui.status.get() == "Ready")
    assert ui.speaker.speed == 0.9 and not fixture.invoked and not ui.chat.sent
    assert ui.chat.budget.requests == 1


@pytest.mark.parametrize("queued", [False, True])
@pytest.mark.parametrize(
    "words", ["Explain buoyancy.", "Yes, please.", "Cancel, please."]
)
def test_native_onset_keeps_the_replacement_utterance_and_consumes_decisions(
    ui, queued, words
):
    fixture = native_preview(ui)
    old, receipt, epoch = ui.native, ui.displayed_review[0], ui.voice_epoch
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    if not queued:
        ui.tick()
        assert old.turn.stopped.is_set() and ui.recording_review is receipt
        assert ui.voice_epoch is ui.recording_epoch is epoch
    ui.listener.emit(tag, "decoding", "")
    ui.listener.emit(tag, "voice", words)
    ui.tick()
    assert old.turn.stopped.is_set() and not ui.native and not ui.native_dialog
    assert not fixture.invoked and ui.mode.current() == 2 and not tag.is_set()
    if words == "Explain buoyancy.":
        wait(ui, lambda: ui.status.get() == "Ready")
        assert ui.reply == "Ordinary answer."
        assert len(ui.chat.sent) == 1 and ui.chat.sent[0][:2] == (words, ())
    else:
        assert not ui.chat.sent and ui.chat.budget.requests == 1


@pytest.mark.parametrize("during", [False, True])
def test_manual_interrupt_retires_queued_speech_even_during_a_native_onset(ui, during):
    fixture = native_preview(ui)
    old = ui.native
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    if during:
        ui.tick()
    ui.listener.emit(tag, "voice", SECRET)
    ui.cancel_request()
    ui.listener.emit(tag, "voice", "Also stale.")
    ui.tick()
    assert not ui.native and old.turn.stopped.is_set() and not ui.native_onset
    assert not ui.current_review() and not ui.recording_review
    assert not ui.chat.sent and not fixture.invoked and ui.status.get() == "Interrupted"
    assert ui.mode.current() == 2 and not tag.is_set()
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", "Explain the keel.")
    wait(ui, lambda: ui.status.get() == "Ready")
    assert len(ui.chat.sent) == 1 and ui.chat.sent[0][0] == "Explain the keel."
    assert SECRET not in transcript(ui) and "Also stale" not in transcript(ui)


@pytest.mark.parametrize("dictated", [False, True])
def test_selected_trial_cannot_receive_an_existing_or_replaced_player_choice(
    ui, dictated
):
    ui.actions.players = PlayerChoice(time.monotonic() + 30, "pause", ("Second",))
    if dictated:
        tag = ui.listener.stop = Event()
        ui.voice_event(tag, "onset", "")
        ui.voice_event(tag, "voice", "Second.")
        ui.actions.players = PlayerChoice(time.monotonic() + 30, "skip", ("Other",))
    else:
        ui.editor.set("Second.")
    fixture = Fixture(Reply(SECRET))
    ui.send(native=fixture.prepare)
    assert not ui.native and not ui.actions.players
    assert not fixture.sent and not ui.chat.sent and not ui.chat.budget.requests


@pytest.mark.parametrize(
    "route", ["side", "think", "review", "pair", "research", "send", "reviewed"]
)
@pytest.mark.parametrize("early", [False, True])
def test_player_draft_stays_local_after_native_replacement(
    ui, monkeypatch, route, early
):
    ui.send(spoken="Explain buoyancy.")
    wait(ui, lambda: ui.status.get() == "Ready")
    history = tuple(ui.session.history)
    assert history and len(ui.chat.sent) == 1
    ui.actions.players = PlayerChoice(time.monotonic() + 30, "pause", ("Second",))
    ui.display_review()
    if not early:
        ui.acknowledge(ui.pending_display)
    ui.review.set(route == "reviewed")
    ui.mode.current(2 if route == "reviewed" else 0)
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.acknowledge(ui.pending_display)
    ui.listener.emit(tag, "decoding", "")
    ui.listener.emit(tag, "voice", "Second.")
    ui.tick()
    assert (ui.heard.get() if route == "reviewed" else ui.dictated) == "Second."
    captured = ui.heard_review if route == "reviewed" else ui.dictated_review
    assert (captured is ui.displayed_review[0]) == (not early)
    fixture = native_preview(ui)
    old = ui.native

    def unexpected_task(*args, **kwargs):
        pytest.fail("A player choice reached an independent task")

    monkeypatch.setattr(ui.coordinator, "begin", unexpected_task)
    monkeypatch.setattr(ui, "review_lookup", pytest.fail)
    if route == "reviewed":
        ui.submit_heard()
    elif route == "send":
        ui.submit_text()
    else:
        ui.task(route)
    assert old.turn.stopped.is_set() and not ui.native and not ui.current_review()
    assert len(ui.chat.sent) == 1 and tuple(ui.session.history) == history
    assert (
        not fixture.invoked and len(fixture.sent) == 1 and ui.chat.budget.requests == 2
    )


def test_damaged_recording_interrupts_trial_without_forwarding(
    ui, interrupted_confirmation
):
    fixture = native_preview(ui)
    old = ui.native
    ui.mode.current(2)
    events = interrupted_confirmation(ui.listener)
    ui.tick()
    assert "empty" in events and "voice" not in events
    assert old.turn.stopped.is_set() and not ui.current_review()
    assert not ui.native and not ui.native_onset and not ui.dictated
    assert not ui.chat.sent and not fixture.invoked
    assert len(fixture.sent) == ui.chat.budget.requests == 1
    assert ui.mode.current() == 2 and not ui.listener.stop.is_set()


def test_buffered_player_choice_does_not_cross_a_native_preview(ui):
    ui.actions.players = PlayerChoice(time.monotonic() + 30, "pause", ("Second",))
    ui.display_review()
    ui.acknowledge(ui.pending_display)
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    captured = time.monotonic()
    fixture = native_preview(ui)
    old = ui.native
    ui.listener.onset_at = captured
    ui.listener.emit(tag, "onset", "")
    ui.listener.onset_at = None
    ui.listener.emit(tag, "decoding", "")
    ui.listener.emit(tag, "voice", "Second.")
    ui.tick()
    assert old.turn.stopped.is_set() and not ui.current_review()
    assert not ui.native and not ui.chat.sent and not fixture.invoked
    assert len(fixture.sent) == ui.chat.budget.requests == 1


@pytest.mark.parametrize("words", ["Save once.", "Could you cancel background task?"])
def test_one_shot_dictation_releases_mic_when_a_control_ends_native_review(ui, words):
    fixture = native_preview(ui)
    ui.mode.current(0)
    tag = ui.listener.stop = Event()
    for key in ("onset", "decoding", "voice"):
        ui.listener.emit(tag, key, words if key == "voice" else "")
    ui.tick()
    assert ui.mic_label.get() == "Microphone off" and tag.is_set()
    assert not ui.native and not ui.current_review() and not ui.dictated
    assert not ui.chat.sent and not fixture.invoked and len(fixture.sent) == 1


@pytest.mark.parametrize(
    "route", ["Save", "Find", "side", "think", "review", "pair", "research", "playback"]
)
def test_other_desktop_entries_retire_a_native_preview_without_using_the_reply(
    ui, monkeypatch, route
):
    fixture = native_preview(ui)
    old, review = ui.native, ui.native.review
    monkeypatch.setattr(ui.coordinator, "begin", pytest.fail)
    monkeypatch.setattr(client_actions, "run_action", pytest.fail)
    ui.editor.set("Yes, please.")
    if route in ("Save", "Find"):
        ui.send(route)
    elif route == "playback":
        ui.playback("pause")
    else:
        ui.task(route)
    assert old.turn.stopped.is_set() and not ui.current_review() and not ui.native
    old.choose(review, "yes")
    assert review.choice == "cancel" and not fixture.invoked and not ui.chat.sent
    assert len(fixture.sent) == 1 and ui.chat.budget.requests == 1


@pytest.mark.parametrize(
    "prompt",
    [
        "Yes, please. Explain why hulls float.",
        "Cancel, please. What else can I do?",
        "Share this once and describe the model.",
        "Stop listening, then compare the boats.",
        "Please pause all. Explain what happens next.",
        "Could you cancel background task and explain why it started?",
        "Save it and explain why it floats.",
    ],
)
def test_a_mixed_submission_replaces_the_preview_and_keeps_all_words(ui, prompt):
    legacy_preview(ui)
    fixture = Fixture(Reply("Buoyancy pushes up."))
    ui.send(spoken=prompt, native=fixture.prepare)
    assert finished(ui) == "Buoyancy pushes up."
    assert not ui.current_review() and ui.speaker.speed == 1
    assert len(fixture.sent) == 1 and fixture.sent[0].items[-1]["content"] == prompt
    assert not ui.chat.sent and ui.chat.budget.requests == 1


def test_direct_full_submission_local_replay_and_switch_off(ui, monkeypatch):
    fixture = Fixture(Reply("A centreboard pivots."))
    prompt = "Save a note: paper boats. Explain why.\nActually, use a dinghy instead."
    ui.editor.set(prompt)
    with monkeypatch.context() as m:
        for name in ("model_turn", "contextual_turn"):
            m.setattr(client_actions, name, pytest.fail)
        m.setattr(ui.actions, "prepare", pytest.fail)
        m.setattr(ui.conversation, "plan", pytest.fail)
        ui.send(native=fixture.prepare)
        assert finished(ui) == "A centreboard pivots."
    assert len(fixture.sent) == 1
    assert fixture.sent[0].items == ({"role": "user", "content": prompt},)
    assert not fixture.sent[0].tools and not ui.chat.sent and not fixture.invoked
    assert not ui.actions.outcome and not ui.actions.pending and not ui.last_user
    assert not ui.session.history and not ui.coordinator.context(ui.speaker)
    assert "A centreboard" in transcript(ui)
    ui.speaker.progress.append(ui.reply)
    ui.send(spoken="Repeat that.", native=pytest.fail)
    assert ui.playback_status.get() == "Local playback."
    assert ui.speaker.text.get_nowait()[1] == "A centreboard pivots."
    assert ui.chat.budget.requests == 1
    ui.speaker.progress.append(ui.reply)
    ui.send(spoken="Continue the example, please.")
    wait(ui, lambda: ui.status.get() == "Ready")
    assert ui.chat.sent[0][:2] == ("Continue the example, please.", ())
    assert "@suggest" in ui.chat.sent[0][2]
    assert ui.chat.budget.requests == 2 and ui.reply == "Ordinary answer."
    assert not ui.native and len(ui.session.history) == 2
    assert "A centreboard" not in transcript(ui) and not ui.speaker.marker


def test_native_answer_never_becomes_a_legacy_save_or_playback_hint(ui):
    prompt = "Pause the video on Player and explain the last sentence."
    fixture = Fixture(Reply("Save a note about the sail."))
    ui.send(spoken=prompt, native=fixture.prepare)
    assert finished(ui) == "Save a note about the sail."
    assert fixture.sent[0].items[-1]["content"] == prompt
    assert not fixture.invoked and not ui.actions.outcome and not ui.actions.pending
    ui.speaker.progress.append(ui.reply)
    ui.send(spoken="Save that discussion")
    wait(ui, lambda: ui.status.get() == "Ready")
    assert "isn't a completed discussion" in ui.reply
    assert "about the sail" not in transcript(ui) and not ui.speaker.marker
    assert not ui.chat.sent and not ui.session.history


@pytest.mark.parametrize(
    "topic", ["hulls and keels", "1.5 times speed", "a wide, flat hull"]
)
def test_topic_replay_stays_local_for_compounds_decimals_and_descriptions(ui, topic):
    answer = f"This section is about {topic}."
    fixture = Fixture(Reply(answer))
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert finished(ui) == answer
    old = ui.native
    prompt = f"Repeat the part about {topic}."
    assert playback_command(prompt, desktop=True) == "about " + topic
    for selected in (None, fixture.prepare):
        ui.send(spoken=prompt, native=selected)
        assert (
            ui.native is old
            and ui.playback_status.get() == "Local repeat. Resume to continue."
        )
        assert ui.speaker.text.get_nowait()[1] == answer
    assert len(fixture.sent) == 1 and not ui.chat.sent and ui.chat.budget.requests == 1


@pytest.mark.parametrize("route", ["trial", "ordinary", "ordinary_after_trial"])
@pytest.mark.parametrize(
    "prompt",
    [
        "Repeat the part about hulls. Explain why they float.",
        "Repeat the part about hulls and explain why they float.",
        "Repeat the part about hulls, then can I build one?",
        "Repeat the part about hulls and could I build one?",
        "Repeat the part about hulls, is one enough?",
        "Repeat the part about hulls but isn't one enough?",
        "Repeat the part about hulls, then sketch one.",
    ],
)
def test_mixed_playback_request_keeps_the_whole_goal(ui, monkeypatch, route, prompt):
    answer = "Hulls displace water."
    if route == "ordinary":
        ui.chat.answer = answer
        ui.send(spoken=PROMPT)
        wait(ui, lambda: ui.status.get() == "Ready")
    else:
        ui.send(spoken=PROMPT, native=Fixture(Reply(answer)).prepare)
        assert finished(ui) == answer
    ui.send(
        spoken="Repeat the part about hulls.",
        native=pytest.fail if route == "trial" else None,
    )
    assert ui.speaker.text.get_nowait()[1] == answer
    monkeypatch.setattr(ui, "playback", pytest.fail)
    monkeypatch.setattr(client_actions, "run_action", pytest.fail)
    if route == "trial":
        fixture = Fixture(Reply("A hollow hull displaces water."))
        ui.send(spoken=prompt, native=fixture.prepare)
        assert finished(ui) == "A hollow hull displaces water."
        assert len(fixture.sent) == 1 and not ui.chat.sent
        assert fixture.sent[0].items[-1]["content"] == prompt
    else:
        ui.send(spoken=prompt)
        wait(ui, lambda: ui.status.get() == "Ready")
        assert len(ui.chat.sent) == (2 if route == "ordinary" else 1)
        submitted = ui.chat.sent[-1][0]
        if route == "ordinary":
            # Only an ordinary reply can supply a playback hint.
            submitted = submitted.splitlines()[-1]
        assert submitted == prompt
        assert ui.session.history[-2]["content"] == prompt
    assert playback_command(prompt, desktop=True) is None
    assert ui.chat.budget.requests == 2


@contextmanager
def blocked_background(ui, monkeypatch):
    entered, release, returned = Event(), Event(), Event()

    def blocked(*args, **kwargs):
        entered.set()
        release.wait(3)
        returned.set()
        yield SECRET

    try:
        with monkeypatch.context() as patch:
            patch.setattr(ui.chat, "stream", blocked)
            ui.task("think", "Compare two hulls.")
            job = ui.coordinator.work
            assert entered.wait(2)
        yield job
        assert job.stop.is_set() and not ui.coordinator.work
    finally:
        release.set()
    assert returned.wait(2)
    ui.results.put(coordinator.Result(job, SECRET))
    ui.tick()
    assert not job.answer and not job.finished
    assert SECRET not in transcript(ui) + ui.playback_status.get()


def test_background_controls_remain_local_and_reject_late_results(ui, monkeypatch):
    with blocked_background(ui, monkeypatch) as job:
        ui.send(spoken="Are you still working?", native=pytest.fail)
        assert "still working" in ui.playback_status.get()
        assert ui.coordinator.work is job
        ui.send(spoken="Cancel background task.", native=pytest.fail)
        assert not ui.native and not ui.chat.budget.requests
    assert not ui.work_status.get()
    prompt = "Cancel background task and explain why hulls float."
    fixture = Fixture(Reply("Water pushes up."))
    ui.send(spoken=prompt, native=fixture.prepare)
    assert finished(ui) == "Water pushes up."
    assert len(fixture.sent) == 1 and fixture.sent[0].items[-1]["content"] == prompt


def discuss_correction(ui, words):
    fixture = native_preview(ui)
    dialog = ui.native_dialog
    ui.mode.current(2)
    ui.review.set(True)
    tag = ui.listener.stop = Event()
    ui.listener.emit(tag, "onset", "")
    ui.listener.emit(tag, "voice", "Please paws all.")
    ui.tick()
    assert not ui.native and not ui.native_dialog and dialog.ready.is_set()
    # The revoked prompt cannot authorise corrections to the replacement speech.
    assert ui.heard_review is not ui.displayed_review[0]
    assert ui.heard.get() == "Please paws all."
    ui.dispatch("draft", {"id": ui.draft_version, "text": words, "choice": "send"})
    assert not ui.heard.get() and not ui.heard_origin
    assert len(fixture.sent) == 1 and not fixture.invoked


@pytest.mark.parametrize(
    "words",
    [
        "Please pause all.",
        "Could you cancel background task?",
        "Please stop listening.",
    ],
)
def test_corrected_stop_after_interruption_rejects_late_work(ui, monkeypatch, words):
    ui.send(spoken="Explain buoyancy.")
    wait(ui, lambda: ui.status.get() == "Ready")
    session, history = ui.session.id, tuple(ui.session.history)
    assert history
    with blocked_background(ui, monkeypatch):
        discuss_correction(ui, words)
    assert len(ui.chat.sent) == 1 and ui.chat.budget.requests == 2
    if words == "Please pause all.":
        assert ui.session.id != session and not ui.session.history
        assert "Explain buoyancy." not in transcript(ui)
    else:
        assert ui.session.id == session and tuple(ui.session.history) == history
        if words == "Please stop listening.":
            assert ui.status.get() == "Stopped" and not ui.mode.current()
        else:
            assert "cleared" in ui.playback_status.get()


@pytest.mark.parametrize("words", ["Yes, please.", "Save once.", "Skip this."])
def test_corrected_decision_still_belongs_to_the_interrupted_review(ui, words):
    discuss_correction(ui, words)
    assert "review changed" in ui.status.get()
    assert not ui.chat.sent and ui.chat.budget.requests == 1


@pytest.mark.parametrize(
    "words",
    [
        "Could you cancel background task and explain why it started?",
        "Please pause all. Can I keep this draft?",
        "Please stop listening and explain why you heard that.",
    ],
)
def test_corrected_mixed_stop_is_a_complete_question(ui, words):
    work = ui.coordinator.work = coordinator.Job("think", "An unrelated job.")
    discuss_correction(ui, words)
    wait(ui, lambda: ui.status.get() == "Ready")
    assert ui.coordinator.work is work and not work.stop.is_set()
    assert len(ui.chat.sent) == 1 and ui.chat.sent[0][0] == words
    assert ui.chat.budget.requests == 2


def test_desktop_search_and_read_use_only_the_selected_study_passage(stored_ui):
    ui = stored_ui
    record = ui.service.capture_memory("Boat design: a centreboard pivots. " + SECRET)
    selected = SelectedMemory(
        ui.service.root,
        record["ref"],
        record["revision"],
        record["kind"],
        record["status"],
        (0, len("Boat design: a centreboard pivots.")),
    )
    # The auto-generated title also contains SECRET. Approve only the excerpt.
    fields = frozenset({"results.ref", "results.excerpt"})
    search = replace(
        allow(SEARCH, reuse="turn"),
        arguments=SEARCH.arguments,
        observe=fields,
        disclose=fields,
    )
    read = replace(READ, arguments={"ref": record["ref"]})

    def follow(request, stopped):
        ref = output(request)["evidence"]["results"][0]["ref"]
        return batch(replace(read, arguments={"ref": ref}))

    fixture = Fixture(
        batch(SEARCH),
        follow,
        Reply("The boat project uses a pivoting centreboard."),
        permissions=(search, allow(read)),
    )

    def prepare(note, stop):
        fixture.prepare(note, stop)
        adapter = MemoryAdapter(
            ui.service,
            owner=fixture.scope.owner,
            selected=(selected,),
            current=fixture.active,
        )
        fixture.scope = replace(
            fixture.scope,
            object_id=adapter.object_id,
            revision=adapter.revision,
            context_sources=(),
        )
        context = select_context(fixture.scope, note.text, now=datetime.now(UTC))
        fixture.grant = ClientGrant(
            scope=fixture.scope,
            prompt=note.text,
            expires=time.monotonic() + 180,
            permissions=fixture.permissions,
        )
        return Binding(fixture, adapter, lambda: fixture.grant, context)

    ui.send(spoken=PROMPT, native=prepare)
    assert finished(ui) == "The boat project uses a pivoting centreboard."
    assert ui.native.outcomes == ("ok", "ok") and len(fixture.sent) == 3
    assert "centreboard pivots" in output(fixture.sent[-1])["evidence"]["body"]
    for request in fixture.sent:
        wire = compact(request.items)
        assert SECRET not in wire and record["ref"] not in wire
    assert not ui.chat.sent and not ui.session.history


def test_linked_reads_use_a_scoped_reference_and_selected_correction(ui):
    def follow(request, stopped):
        ref = output(request)["evidence"]["results"][0]["ref"]
        return batch(replace(READ, arguments={"ref": ref}))

    fixture = Fixture(
        batch(SEARCH),
        follow,
        Reply("The dinghy uses a pivoting foil."),
        permissions=(allow(SEARCH, reuse="turn"), allow(READ)),
        purpose="follow_up",
    )
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert finished(ui) == "The dinghy uses a pivoting foil."
    assert [a[:2] for a in fixture.invoked] == [
        ("search", SEARCH.arguments),
        ("read", READ.arguments),
    ]
    assert len(fixture.sent) == 3 and ui.chat.budget.requests == 3
    assert output(fixture.sent[-1])["evidence"] == {"body": "Pivoting foil"}
    wires = []
    for request in fixture.sent:
        assert "correction" in request.items[0]["content"]
        assert request.items[1]["content"] == PROMPT
        wire = encode(
            {
                "instructions": request.instructions,
                "input": request.items,
                "tools": request.tools,
            }
        )
        assert b"Old spelling" not in wire and SECRET.encode() not in wire
        assert b"private-row-id" not in wire
        wires.append(wire)
    assert sum(map(len, wires)) == ui.chat.budget.input_bytes
    assert "Pivoting foil" not in transcript(ui) and not ui.session.history
    assert not ui.actions.outcome and not ui.actions.pending
    ref = output(fixture.sent[1])["evidence"]["results"][0]["ref"]
    stale = Fixture(
        batch(replace(READ, arguments={"ref": ref})), permissions=(allow(READ),)
    )
    ui.send(spoken=PROMPT, native=stale.prepare)
    assert not finished(ui) and not stale.invoked and len(stale.sent) == 1
    assert "declined" in ui.status.get()


def test_missing_fact_provider_clarification_and_local_resume_question(ui):
    missing = Fixture(
        batch(SEARCH), Reply("I couldn't find that fact."), permissions=(allow(SEARCH),)
    )
    missing.rows = []
    ui.send(spoken=PROMPT, native=missing.prepare)
    assert finished(ui) == "I couldn't find that fact."
    assert output(missing.sent[-1])["evidence"]["results"] == []
    question = Fixture(Reply("Which model do you mean?"))
    ui.send(spoken="Which one?", native=question.prepare)
    assert finished(ui) == "Which model do you mean?" and len(question.sent) == 1
    resume = Fixture(purpose="resume")
    ui.send(spoken="Continue", native=resume.prepare)
    assert "no current checkpoint" in finished(ui)
    assert not resume.sent and not ui.chat.sent and ui.chat.budget.requests == 3


def test_partial_failure_then_provider_down_keeps_independent_answer(ui, caplog):
    recent = Call("two", "recent", {"limit": 1})
    fixture = Fixture(
        batch(SEARCH, recent, text="A keel is fixed."),
        unavailable,
        permissions=(allow(SEARCH), allow(recent)),
    )
    invoke = fixture.invoke

    def partial(scope, action, tool, *args):
        if tool.name == "recent":
            raise OSError(SECRET)
        return invoke(scope, action, tool, *args)

    fixture.invoke = partial
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert finished(ui) == "A keel is fixed."
    assert "source was unavailable" in ui.status.get()
    assert len(fixture.sent) == 2 and len(fixture.invoked) == 1
    assert output(fixture.sent[-1]) == {"status": "unavailable", "evidence": {}}
    assert "Dinghy" not in transcript(ui) and SECRET not in caplog.text
    assert SECRET not in transcript(ui) + ui.status.get() + str(ui.speaker.reply)
    assert not ui.chat.sent and not ui.session.history


@pytest.mark.parametrize(
    "reply",
    [
        unavailable,
        None,
        Reply(SECRET, replay=({"type": "reasoning"},)),
        Reply("I saved it."),
        Reply("Task saved."),
        Reply("Task save verified."),
        Reply("All done!"),
        Reply("Your task is now complete."),
        Reply("The operation was successful."),
        Reply('{"status":"ok","evidence":{"title":"Private"}}'),
        Reply('{"name":"search","arguments":{},"type":"function_call"}'),
        Reply('{"name":"search","type":"function_call"}'),
        Reply('{"type": "tool_calls", "data": "private"}'),
        Reply("Please see `function_call_output` below."),
        Reply('{"type":"function_call_output","output":"should not be spoken"}'),
        Reply('@suggest{"name":"capture_memory"}'),
        Reply('{"call_id":"untrusted"}'),
        Reply("a" * 32769),
        Reply("", (SEARCH,), ({"call_id": "one"},)),
        replace(
            batch(SEARCH), replay=({**batch(SEARCH).replay[0], "namespace": "extra"},)
        ),
        batch(SEARCH, SEARCH),
        batch(replace(SEARCH, arguments={"query": 7})),
        batch(replace(SEARCH, arguments={"query": "q" * 8193})),
        batch(replace(SEARCH, name="run_host_command")),
    ],
)
def test_malformed_provider_failure_and_prose_never_fall_back(ui, reply):
    fixture = Fixture(reply, permissions=(allow(SEARCH),))
    ui.send(
        spoken="Save a note: if permitted. Explain my options.", native=fixture.prepare
    )
    assert not finished(ui) and not fixture.invoked and len(fixture.sent) == 1
    assert ui.chat.budget.requests == 1 and not ui.chat.sent
    assert not ui.actions.pending and not ui.session.history
    assert SECRET not in transcript(ui) + ui.status.get()
    assert ui.speaker.text.empty() and ui.status.get() != "Ready"


def test_no_disclosure_no_replay_and_no_duplicate_dispatch(ui):
    local = Fixture(batch(SEARCH), permissions=(allow(SEARCH, share=False),))
    ui.send(spoken=PROMPT, native=local.prepare)
    assert not finished(ui) and not local.invoked and not local.sent[0].tools
    for reuse in ("once", "turn"):
        second = replace(SEARCH, call_id="another")
        fixture = Fixture(
            batch(SEARCH, text="Independent answer."),
            batch(second),
            permissions=(allow(SEARCH, reuse=reuse),),
        )
        ui.send(spoken=PROMPT, native=fixture.prepare)
        assert finished(ui) == "Independent answer."
        assert len(fixture.invoked) == 1 and len(fixture.sent) == 2
        assert ui.status.get() != "Ready"
    assert "Repeated" in ui.status.get()


def choose(ui, label):
    ui.push_state()
    task = ui.previous_state["taskReview"]
    assert task and ui.native.review.preview.token not in task["text"]
    assert ui.native.review.preview.title in task["text"]
    ui.dispatch("shown", {"id": task["id"], "kind": "native"})
    action = {"Save once": "yes", "Skip": "skip", "Cancel all": "cancel"}[label]
    ui.dispatch("taskDecision", {"id": task["id"], "choice": action})


def test_stale_or_unseen_task_decision_cannot_approve(ui):
    fixture = Fixture(batch(SAVE), permissions=(allow(SAVE),))
    ui.send(spoken=PROMPT, native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    ui.push_state()
    version = ui.previous_state["taskReview"]["id"]
    assert ui.previous_state["displayKind"] == "native"
    for stale in (version, version + 1, True):
        with pytest.raises(ValueError):
            ui.dispatch("taskDecision", {"id": stale, "choice": "yes"})
    ui.dispatch("shown", {"id": version, "kind": "answer"})
    assert ui.pending_display == version
    ui.dispatch("shown", {"id": version, "kind": "native"})
    assert ui.pending_display is None
    ui.dispatch("toolsBlur", {})
    replacement = ui.pending_display
    assert replacement > version
    with pytest.raises(ValueError):
        ui.dispatch("taskDecision", {"id": replacement, "choice": "yes"})
    ui.dispatch("shown", {"id": replacement, "kind": "native"})
    with pytest.raises(ValueError):
        ui.dispatch("taskDecision", {"id": version, "choice": "yes"})
    ui.cancel_request()
    with pytest.raises(ValueError):
        ui.dispatch("taskDecision", {"id": version, "choice": "yes"})
    assert not fixture.invoked


@pytest.mark.parametrize("decision", ["Save once", "Skip", "Cancel all"])
def test_exact_review_requires_the_current_button_and_uses_receipts(ui, decision):
    fixture = Fixture(
        batch(SAVE, text="Here is the draft."),
        Reply("The hull needs two folds."),
        permissions=(allow(SAVE),),
    )
    ui.actions.pending = (time.monotonic() + 60, "capture_memory", {"body": SECRET}, ())
    ui.send(spoken="Please save that task.", native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    assert not ui.actions.pending
    preview = ui.native.review.preview
    assert (preview.title, preview.body, preview.due) == tuple(SAVE.arguments.values())
    assert preview.object_id == fixture.scope.object_id
    assert preview.recipient == fixture.recipient
    assert preview.token not in transcript(ui) and ui.speaker.text.empty()
    ui.send(spoken="Yes")
    assert ui.native_dialog and not fixture.invoked and not ui.chat.sent
    choose(ui, decision)
    answer = finished(ui)
    assert not ui.native_dialog
    if decision == "Save once":
        assert answer == "The hull needs two folds."
        assert ui.status.get() == "Task save verified."
        assert len(fixture.invoked) == len(fixture.records) == 1
        assert len(fixture.sent) == 2
        receipt = output(fixture.sent[1])
        assert receipt["status"] == "verified" and "receipt_revision" not in str(
            receipt
        )
    else:
        assert not fixture.invoked and len(fixture.sent) == 1
        assert answer == ("Here is the draft." if decision == "Skip" else "")
        assert "verified" not in ui.status.get()
    assert SECRET not in transcript(ui) + ui.status.get()
    assert not ui.actions.outcome and not ui.session.history


@pytest.mark.parametrize("independent", ["", "A keel offers added stability."])
def test_skip_never_displays_or_queues_a_speculative_receipt(ui, worker, independent):
    _, heard = worker
    fixture = Fixture(
        batch(SAVE, text=(independent + " Task save verified.").strip()),
        permissions=(allow(SAVE),),
    )
    ui.send(spoken="Describe the keel and save a task.", native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    choose(ui, "Skip")
    assert finished(ui) == independent
    if independent:
        wait(ui, lambda: heard)
    assert heard == ([independent] if independent else [])
    assert "verified" not in transcript(ui) + ui.status.get() + str(ui.speaker.reply)
    assert "declined" in ui.status.get() and not ui.reconciliation
    assert not fixture.invoked and not fixture.records and len(fixture.sent) == 1
    assert not ui.chat.sent and not ui.session.history


@pytest.mark.parametrize(
    "target", ["https://[2001:db8::1]/tool", 'https://example.invalid/tool "title )"']
)
def test_linked_protocol_never_reaches_display_speech_or_replay(ui, worker, target):
    _, heard = worker
    fixture = Fixture(
        Reply(f'[search]({target})({{"query":"boat"}})'), permissions=(allow(SEARCH),)
    )
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert not finished(ui)
    ui.playback("restart")
    assert "query" not in transcript(ui) and not heard and not ui.speaker.reply
    assert not fixture.invoked and not fixture.records and len(fixture.sent) == 1
    assert not ui.chat.sent and not ui.session.history


def test_ordinary_link_stays_visible_but_url_stays_out_of_replay(ui, worker):
    _, heard = worker
    text = "A [search](https://[2001:db8::1]/a[b]) can help."
    fixture = Fixture(Reply(text))
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert finished(ui) == text and text in transcript(ui)
    wait(ui, lambda: heard)
    ui.playback("restart")
    wait(ui, lambda: len(heard) == 2)
    assert heard == ["A search can help."] * 2
    assert not fixture.invoked and len(fixture.sent) == 1


@pytest.mark.parametrize("subject", ["It", "[It](https://example.invalid/task)"])
@pytest.mark.parametrize("answer", ["", "A keel offers added stability."])
def test_skipped_save_cannot_leave_a_new_receipt_in_replay(ui, worker, subject, answer):
    _, heard = worker
    text = f"It's\n{subject}'s on your list.\non your list. {answer}".strip()
    fixture = Fixture(batch(SAVE, text=text), permissions=(allow(SAVE),))
    ui.send(spoken="Describe the keel and save a task.", native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    choose(ui, "Skip")
    assert finished(ui) == answer
    assert "your list" not in transcript(ui) and "declined" in ui.status.get()
    if answer:
        wait(ui, lambda: heard)
    ui.playback("restart")
    if answer:
        wait(ui, lambda: len(heard) == 2)
        assert heard == [answer, answer] and ui.speaker.reply.pieces == [answer]
    else:
        assert not heard and not ui.speaker.reply
    assert not fixture.invoked and not fixture.records and len(fixture.sent) == 1
    assert not ui.chat.sent and not ui.session.history


def test_verified_write_cannot_authorise_provider_status_or_protocol(ui, worker):
    _, heard = worker
    fixture = Fixture(
        batch(SAVE, text="Here is the draft."),
        Reply('Task save verified. {"name":"search","type":"function_call"}'),
        permissions=(allow(SAVE),),
    )
    ui.send(spoken="Save a task.", native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    choose(ui, "Save once")
    assert finished(ui) == "Here is the draft."
    wait(ui, lambda: heard)
    assert heard == ["Here is the draft."] and len(fixture.records) == 1
    assert ui.status.get().count("Task save verified.") == 1
    assert "verified" not in transcript(ui) and "function_call" not in transcript(ui)
    assert len(fixture.sent) == 2 and not ui.chat.sent


def test_lost_write_receipt_and_stale_review_cannot_repeat_an_effect(ui):
    other = replace(SAVE, call_id="four", arguments={**SAVE.arguments, "title": "Sail"})
    fixture = Fixture(
        batch(SAVE, other, text="Two paper shapes."),
        permissions=(allow(SAVE), allow(other)),
    )
    invoke = fixture.invoke

    def lose_receipt(*args):
        data = invoke(*args)
        if len(fixture.invoked) == 2:
            raise TimeoutError(SECRET)
        return data

    fixture.invoke = lose_receipt
    ui.send(spoken="Save both tasks.", native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    old = ui.native.review
    choose(ui, "Save once")
    wait(ui, lambda: ui.native_dialog)
    ui.native.choose(old, "yes")
    assert not ui.native.review.ready.is_set()
    assert len(fixture.invoked) == 1
    choose(ui, "Save once")
    assert finished(ui) == "Two paper shapes."
    assert "verified" in ui.status.get() and "unconfirmed" in ui.status.get()
    assert len(fixture.sent) == 1 and len(fixture.invoked) == len(fixture.records) == 2
    assert SECRET not in transcript(ui) + ui.status.get()


@pytest.mark.parametrize("replacement", ["stop", "trial", "ordinary"])
def test_stop_after_a_verified_save_keeps_only_a_reconciliation_notice(ui, replacement):
    entered, release = Event(), Event()
    other = replace(SAVE, call_id="four", arguments={**SAVE.arguments, "title": "Sail"})
    fixture = Fixture(
        batch(SAVE, other, SEARCH, text=SECRET),
        permissions=(allow(SAVE), allow(other), allow(SEARCH)),
    )
    invoke = fixture.invoke

    def late_receipt(*args):
        receipt = invoke(*args)
        if len(fixture.invoked) == 2:
            entered.set()
            release.wait(3)
        return receipt

    fixture.invoke = late_receipt
    ui.send(spoken="Save both tasks and check the project.", native=fixture.prepare)
    old = ui.native
    try:
        for _ in range(2):
            wait(ui, lambda: ui.native_dialog)
            choose(ui, "Save once")
        assert entered.wait(2)
        if replacement == "stop":
            ui.cancel_request()
            assert "verified" in ui.status.get() and "unconfirmed" in ui.status.get()
        elif replacement == "trial":
            ui.send(spoken=PROMPT, native=Fixture(Reply("New answer.")).prepare)
            assert finished(ui) == "New answer."
        else:
            ui.send(spoken="Explain buoyancy.")
            wait(ui, lambda: ui.status.get() == "Ready")
            assert ui.reply == "Ordinary answer."
        notice = ui.reconciliation
        ui.status.set("A long status message. " * 5)
        ui.push_state()
        assert ui.previous_state["reconciliation"] == notice
        assert ui.previous_state["status"] == ui.status.get()
        assert "verified" in notice and "unconfirmed" in notice
        assert "Hull" not in notice and "Sail" not in notice and SECRET not in notice
        release.set()
        wait(ui, lambda: old.outcomes)
        assert old.outcomes == ("verified", "unknown")
        assert ui.native is not old and not old.answer
        assert len(fixture.invoked) == len(fixture.records) == 2
        assert len(fixture.sent) == 1 and len(ui.chat.sent) == (
            replacement == "ordinary"
        )
        assert ui.reconciliation == notice
        for hidden in (SECRET, "verified", "unconfirmed"):
            assert hidden not in transcript(ui) + str(ui.speaker.reply) + str(
                ui.chat.sent
            )
        ui.send(spoken=PROMPT, native=Fixture(Reply("Still current.")).prepare)
        assert finished(ui) == "Still current." and ui.reconciliation == notice
        ui.pause()
        ui.push_state()
        assert not ui.previous_state["reconciliation"]
        assert not ui.previous_unknown and not ui.previous_verified
    finally:
        release.set()


@pytest.mark.parametrize("stage", ["prepare", "stream", "read", "review"])
def test_stop_preempts_a_blocked_turn_then_accepts_a_correction(ui, stage):
    entered, release, saw_stop = Event(), Event(), Event()
    fixture = Fixture(
        batch(SAVE) if stage == "review" else batch(SEARCH),
        Reply(SECRET),
        permissions=(allow(SAVE), allow(SEARCH)),
    )

    def block(stopped):
        entered.set()
        release.wait(3)
        if stopped():
            saw_stop.set()

    def prepare(note, stop):
        if stage == "prepare":
            block(stop.is_set)
        return fixture.prepare(note, stop)

    def late(request, stopped):
        block(stopped)
        return batch(SEARCH, text=SECRET)

    def slow_read(*args):
        block(args[-1])
        return {"results": [{"title": SECRET}]}

    if stage == "stream":
        fixture.steps = iter([late])
    if stage == "read":
        fixture.invoke = slow_read
    ui.send(spoken=PROMPT, native=prepare)
    try:
        if stage == "review":
            wait(ui, lambda: ui.native_dialog)
            review = ui.native.review
        else:
            assert entered.wait(2)
        old = ui.native
        ui.send(spoken="Stop.")
        assert not ui.native and old.turn.stopped.is_set()
        assert not ui.native_dialog and ui.speaker.text.empty()
        if stage == "review":
            old.choose(review, "yes")
            assert review.choice == "cancel"
        elif stage == "prepare":
            assert ui.chat.budget.requests == 0
        corrected = Fixture(Reply("The corrected answer."))
        ui.send(spoken="Actually, the second one.", native=corrected.prepare)
        ui.messages.put((old.turn, "Discuss", SECRET))
        ui.messages.put((ui.session.turn, "Discuss", SECRET))
        release.set()
        if stage != "review":
            assert saw_stop.wait(2)
        assert finished(ui) == "The corrected answer."
        assert len(fixture.sent) == (0 if stage == "prepare" else 1)
        assert not fixture.invoked and not fixture.records and not ui.chat.sent
        assert SECRET not in transcript(ui) + str(ui.speaker.reply)
        assert not ui.session.history
    finally:
        release.set()


def test_withdrawal_inside_source_check_stops_the_first_playback_poll(ui):
    fixture = Fixture(Reply(SECRET))
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert finished(ui) == SECRET
    grant = fixture.grant

    def withdraw():
        fixture.grant = None
        return fixture.scope

    fixture.active = withdraw
    assert not ui.native.can_play()
    fixture.grant = grant
    fixture.active = lambda: fixture.scope
    assert not ui.native.can_play()


@pytest.mark.parametrize("when", ["queued", "playing", "replay", "review"])
def test_recheck_before_render_speech_review_and_replay(ui, when):
    fixture = Fixture(
        batch(SAVE) if when == "review" else Reply(SECRET), permissions=(allow(SAVE),)
    )
    ui.send(spoken=PROMPT, native=fixture.prepare)
    if when == "queued":
        deadline = time.monotonic() + 2
        while ui.native.answer is None:
            assert time.monotonic() < deadline
            time.sleep(0.001)
        fixture.recipient = "different account"
    elif when == "review":
        wait(ui, lambda: ui.native_dialog)
        fixture.scope = replace(fixture.scope, revision="changed")
        choose(ui, "Save once")
    else:
        assert finished(ui) == SECRET and SECRET in transcript(ui)
        assert not ui.speaker.text.empty()
        fixture.grant = None
        if when == "replay":
            ui.playback("restart")
    ui.tick()
    assert not ui.native and not fixture.invoked and not ui.native_dialog
    assert not ui.speaker.reply and ui.speaker.text.empty() and not ui.speaker.marker
    assert SECRET not in transcript(ui) and not ui.reply and not ui.session.history


@pytest.mark.parametrize("when", ["review", "queued", "playing", "stream"])
def test_temporary_context_expires_during_client_work(ui, monkeypatch, when):
    now = [10.0]
    monkeypatch.setattr(desktop_turn, "monotonic", lambda: now[0])

    def too_late(request, stopped):
        now[0] += 3
        return batch(SAVE, text=SECRET)

    fixture = Fixture(
        {"review": batch(SAVE), "stream": too_late}.get(when, Reply(SECRET)),
        permissions=(allow(SAVE),),
        purpose="follow_up",
        idle_seconds=2,
    )
    ui.send(spoken=PROMPT, native=fixture.prepare)
    if when == "review":
        wait(ui, lambda: ui.native_dialog)
        assert ui.native.review.preview.expires == fixture.grant.expires
    elif when == "queued":
        deadline = time.monotonic() + 2
        while ui.native.answer is None:
            assert time.monotonic() < deadline
            time.sleep(0.001)
    elif when == "playing":
        assert finished(ui) == SECRET and not ui.speaker.text.empty()
    else:
        wait(ui, lambda: ui.native is None)
    assert 10 < fixture.grant.expires <= 12
    assert fixture.grant.expires == fixture.grant.context.expires
    now[0] = fixture.grant.expires
    if when == "review":
        choose(ui, "Save once")
    ui.tick()
    assert not ui.native and not ui.native_dialog and not ui.reply
    assert not fixture.invoked and len(fixture.sent) == 1
    assert not ui.speaker.reply and ui.speaker.text.empty()
    assert SECRET not in transcript(ui) and not ui.chat.sent


@pytest.mark.parametrize(
    "path", ["initial", "restart", "last 1", "about hulls", "back", "empty"]
)
def test_withdrawal_inside_synthesis_stops_every_return_to_speech(ui, worker, path):
    model, heard = worker
    phrase = "Private hulls float."
    fixture = Fixture(Reply(phrase))
    entered, release = Event(), Event()
    attempts = []

    def create(piece, *args, **kwargs):
        attempts.append(piece)
        if len(attempts) == 1 and path != "initial":
            entered.set()
            release.wait(3)
        else:
            fixture.grant = None
        return piece, 24000

    model.create = create
    ui.send(spoken=PROMPT, native=fixture.prepare)
    try:
        assert finished(ui) == phrase
        if path != "initial":
            assert entered.wait(2)
            if path == "back":
                ui.task("side", "Can you hear me?")
                assert ui.coordinator.side.finished
                ui.task("continue")
            elif path == "empty":
                tag = ui.listener.stop = Event()
                ui.voice_event(tag, "onset", "")
                ui.voice_event(tag, "empty", "")
            else:
                ui.playback(path)
        # Do not let the controller's regular checks mask a stale worker dispatch.
        stop = ui.speaker.stop
        grant = fixture.grant
        release.set()
        assert stop.wait(2)
        assert attempts == [phrase] * (1 if path == "initial" else 2)
        assert not heard
        if path != "initial":
            fixture.grant = grant  # A fleeting withdrawal still ends ownership.
        ui.tick()
        assert not ui.native and not ui.speaker.reply and not ui.speaker.marker
        assert phrase not in transcript(ui) and not ui.reply and not ui.session.history
        assert len(fixture.sent) == 1 and not ui.chat.sent
    finally:
        release.set()


@pytest.mark.parametrize("when", ["queued", "retry", "buffer"])
def test_live_output_checks_the_same_grant_before_retry_and_each_buffer(
    ui, worker, when
):
    _, heard = worker
    fixture = Fixture(Reply(SECRET))
    ui.speaker._OUTPUT_RETRY = (0, 0)
    attempts = []
    done = Event()

    if when == "queued":
        get = ui.speaker.audio.get

        def withdraw_on_dequeue(*args, **kwargs):
            item = get(*args, **kwargs)
            fixture.grant = None
            return item

        ui.speaker.audio.get = withdraw_on_dequeue

    def output(phrase, rate, stop):
        attempts.append(phrase)
        fixture.grant = None
        if when == "retry":
            raise OSError("Disconnected")
        if not stop.is_set():  # Same cooperative check as voice.play on each block.
            heard.append(phrase)
        done.set()

    ui.speaker.output = output
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert finished(ui) == SECRET
    assert ui.speaker.stop.wait(2)
    if when == "buffer":
        assert done.wait(2)
    assert attempts == ([] if when == "queued" else [SECRET]) and not heard
    ui.tick()
    assert not ui.native and not ui.speaker.reply and SECRET not in transcript(ui)


def test_stale_synthesis_cannot_stop_or_speak_over_the_next_owner(ui, worker):
    model, heard = worker
    entered, release = Event(), Event()
    first = Fixture(Reply(SECRET))

    def create(piece, *args, **kwargs):
        if piece == SECRET:
            entered.set()
            release.wait(3)
            first.grant = None
        return piece, 24000

    model.create = create
    try:
        ui.send(spoken=PROMPT, native=first.prepare)
        assert finished(ui) == SECRET and entered.wait(2)
        ui.send(spoken="Correction.", native=Fixture(Reply("New owner.")).prepare)
        assert finished(ui) == "New owner."
        release.set()
        wait(ui, lambda: heard)
        assert heard == ["New owner."] and not ui.speaker.stop.is_set()
        assert not ui.speaker.playback_context()
        assert SECRET not in transcript(ui)
    finally:
        release.set()


@pytest.mark.parametrize("control", ["continue", "discard", "repeat"])
def test_withdrawal_before_an_aside_return_immediately_drops_the_answer(
    ui, worker, control
):
    model, heard = worker
    entered, release = Event(), Event()
    fixture = Fixture(Reply(SECRET))

    def create(piece, *args, **kwargs):
        entered.set()
        release.wait(3)
        return piece, 24000

    model.create = create
    try:
        ui.send(spoken=PROMPT, native=fixture.prepare)
        assert finished(ui) == SECRET and entered.wait(2)
        ui.coordinator.interrupt(ui.speaker)
        fixture.grant = None
        if control == "continue":
            ui.task("continue")
        elif control == "discard":
            ui.discard_review()
        else:
            ui.send(spoken="Repeat that.", native=pytest.fail)
        assert not ui.native and not ui.speaker.reply and not ui.reply
        assert not heard and ui.speaker.text.empty() and SECRET not in transcript(ui)
    finally:
        release.set()


def test_muting_stops_synthesis_and_a_silent_trial_still_owns_replay(ui, worker):
    model, heard = worker
    entered, release = Event(), Event()

    def create(piece, *args, **kwargs):
        entered.set()
        release.wait(3)
        return piece, 24000

    model.create = create
    ui.send(spoken=PROMPT, native=Fixture(Reply(SECRET)).prepare)
    try:
        assert finished(ui) == SECRET and entered.wait(2)
        stop = ui.speaker.stop
        ui.send(spoken="Mute yourself.", native=pytest.fail)
        assert stop.is_set()
        release.set()
        wait(ui, lambda: ui.status.get() == "Ready")
        assert not ui.speak.get()
        fixture = Fixture(Reply("A silent answer."))
        ui.send(spoken=PROMPT, native=fixture.prepare)
        assert finished(ui) == "A silent answer."
        assert ui.speaker.reply.pieces == [ui.reply] and ui.speaker.text.empty()
        fixture.grant = None
        ui.send(spoken="Repeat that.", native=pytest.fail)
        assert not ui.native and not heard and not ui.speaker.reply and not ui.chat.sent
    finally:
        release.set()


@pytest.mark.parametrize("failure", ["provider", "notes"])
def test_failed_trial_cannot_repeat_an_old_ordinary_answer(ui, worker, failure):
    _, heard = worker
    ui.send(spoken="Explain buoyancy.")
    wait(ui, lambda: heard and ui.speaker.reply.cursor)
    assert heard == ["Ordinary answer."]
    ui.add_memories.set(failure == "notes")
    ui.send(spoken=PROMPT, native=Fixture(unavailable).prepare)
    if failure == "notes":
        assert "Detach" in ui.status.get() and not ui.native
    else:
        assert not finished(ui)
    assert not ui.speaker.marker and not ui.speaker.reply
    ui.send(spoken="Repeat that.", native=pytest.fail)
    assert ui.playback_status.get() == "No answer to replay yet."
    assert heard == ["Ordinary answer."] and ui.speaker.text.empty()
    assert len(ui.chat.sent) == 1 and ui.chat.budget.requests == 1 + (
        failure == "provider"
    )


@pytest.mark.parametrize(
    "reply",
    [
        "Yes, please.",
        "Yes, do it!",
        "Skip this.",
        "No thanks.",
        "Go ahead",
        "Please stop.",
    ],
)
def test_typed_and_interrupted_review_decisions_stay_local(ui, reply):
    for spoken in (False, True):
        fixture = Fixture(batch(SAVE), permissions=(allow(SAVE),))
        ui.send(spoken=PROMPT, native=fixture.prepare)
        wait(ui, lambda: ui.native_dialog)
        review = ui.native.review
        if spoken:
            ui.mode.current(2)
            tag = ui.listener.stop = Event()
            ui.voice_event(tag, "onset", "")
            ui.voice_event(tag, "voice", reply)
        else:
            ui.editor.set(reply)
            ui.send()
            if reply != "Please stop.":
                assert ui.native_dialog and not review.ready.is_set()
                ui.cancel_request()
        assert not ui.native and not ui.native_dialog and review.choice == "cancel"
        assert not fixture.invoked and not ui.chat.sent and len(fixture.sent) == 1
        assert not ui.session.history and not ui.actions.pending
    assert ui.chat.budget.requests == 2


def test_synthetic_speech_onset_rejects_stale_approval_and_keeps_replay_local(ui):
    fixture = Fixture(batch(SAVE), permissions=(allow(SAVE),))
    ui.send(spoken=PROMPT, native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    ui.mode.current(2)
    tag = ui.listener.stop = Event()
    ui.voice_event(tag, "onset", "")
    assert not ui.native and not ui.native_dialog
    ui.voice_event(tag, "voice", "Yes.")
    assert not fixture.invoked and not ui.chat.sent
    ui.send(spoken=PROMPT, native=Fixture(Reply("A paper model.")).prepare)
    assert finished(ui) == "A paper model."
    ui.voice_event(tag, "onset", "")
    ui.voice_event(tag, "voice", "Repeat that.")
    assert ui.speaker.text.get_nowait()[1] == "A paper model."
    ui.voice_event(tag, "onset", "")
    ui.voice_event(tag, "voice", "Stop.")
    assert not ui.native and ui.speaker.text.empty()
    assert not ui.chat.sent and ui.chat.budget.requests == 2


@pytest.mark.parametrize("stop", ["Privacy pause.", "Hey Athena, privacy pause."])
def test_privacy_pause_with_review_pending_clears_the_session(ui, stop):
    fixture = Fixture(batch(SAVE, text=SECRET), permissions=(allow(SAVE),))
    ui.send(spoken="Save this task.", native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    old = ui.native
    original = ui.session.id
    ui.send(spoken=stop)
    assert not ui.native and not ui.native_dialog and old.turn.stopped.is_set()
    assert ui.session.id != original and not ui.session.history
    assert "Save this task" not in transcript(ui) and SECRET not in transcript(ui)
    assert not ui.speaker.reply and ui.speaker.text.empty() and not ui.speaker.marker
    assert not fixture.invoked and not ui.chat.sent


@pytest.mark.parametrize("seconds", [35, 60])
def test_active_clock_pauses_only_for_a_live_review(ui, monkeypatch, seconds):
    now = [1]
    monkeypatch.setattr(desktop_turn, "monotonic", lambda: now[0])
    fixture = Fixture(batch(SAVE), Reply("Draft ready."), permissions=(allow(SAVE),))
    ui.send(spoken="Save one task.", native=fixture.prepare)
    wait(ui, lambda: ui.native_dialog)
    now[0] += seconds
    choose(ui, "Save once")
    if seconds < 60:
        assert finished(ui) == "Draft ready."
        assert len(fixture.records) == 1
    else:
        ui.tick()
        assert not fixture.invoked and not ui.native_dialog
        assert len(fixture.sent) == 1


def test_deadline_prevents_a_late_dispatch_and_counts_setup(ui, monkeypatch):
    now = [0]
    monkeypatch.setattr(desktop_turn, "monotonic", lambda: now[0])

    def delayed(request, stopped):
        now[0] += 30
        return batch(SEARCH, text=SECRET)

    fixture = Fixture(delayed, permissions=(allow(SEARCH),))
    ui.send(spoken=PROMPT, native=fixture.prepare)
    wait(ui, lambda: "Time limit" in ui.status.get())
    assert len(fixture.sent) == 1 and not fixture.invoked and not ui.reply
    assert SECRET not in transcript(ui) and not ui.chat.sent

    def prepare(note, stop):
        now[0] += 30
        return fixture.prepare(note, stop)

    ui.send(spoken=PROMPT, native=prepare)
    wait(ui, lambda: not ui.native or ui.native.delivered)
    assert len(fixture.sent) == 1 and not fixture.invoked


def test_budget_reserved_by_other_work_and_continuation_exhaustion(ui):
    budget = ui.chat.budget
    ui.send(spoken="Tell me about weather.")
    wait(ui, lambda: ui.status.get() == "Ready")
    assert budget.requests == 1 and budget is ui.coordinator.budget
    reserved = budget.reserve_many(budget.remaining - 1)
    fixture = Fixture(
        batch(SEARCH, text="This part is independent."),
        Reply(SECRET),
        permissions=(allow(SEARCH),),
    )
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert finished(ui) == "This part is independent."
    assert "request limit" in ui.status.get()
    assert len(fixture.sent) == 1 and budget.remaining == 0 and budget.requests == 2
    ui.send(spoken="Repeat that.", native=pytest.fail)
    assert ui.playback_status.get() == "Local playback."
    ui.send(spoken="Mute yourself", native=pytest.fail)
    wait(ui, lambda: ui.status.get() == "Ready")
    assert not ui.speak.get() and len(ui.chat.sent) == 1
    for slot in reserved:
        slot.release()


def test_multibyte_draft_and_tighter_session_wire_limit_are_checked_before_send(
    ui, monkeypatch
):
    for size, limit in ((12000, 32768), (500, 1400)):
        monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", str(limit))
        ui.chat.budget = ui.coordinator.budget = ProviderBudget(plan=False)
        text = "界" * size
        ui.editor.set(text)
        fixture = Fixture(Reply(SECRET))
        ui.send(native=fixture.prepare)
        assert not finished(ui) and "limit" in ui.status.get()
        assert ui.editor.get() == text
        assert not fixture.sent and not ui.chat.budget.requests and not ui.chat.sent


def test_four_requests_six_calls_and_required_replay_limit(ui):
    calls = [Call(str(i), "search", {"query": str(i)}) for i in range(7)]
    permissions = tuple(allow(c, reuse="turn") for c in calls)
    for steps, dispatches, requests in (
        ([batch(c) for c in calls], 3, 4),
        ([batch(*calls[:6]), batch(calls[-1])], 6, 2),
        ([batch(*calls)], 0, 1),
    ):
        fixture = Fixture(*steps, permissions=permissions)
        ui.send(spoken=PROMPT, native=fixture.prepare)
        assert not finished(ui)
        assert len(fixture.sent) == requests and len(fixture.invoked) == dispatches
        if dispatches:
            assert "No more operations" in fixture.sent[-1].instructions

    fields = frozenset(
        {
            "results." + name
            for name in ("ref", "title", "excerpt", "date", "origin", "kind")
        }
    )
    large = Fixture(
        batch(*calls[:6], text="A usable fact."),
        Reply(SECRET),
        permissions=tuple(
            replace(p, arguments=c.arguments, observe=fields, disclose=fields)
            for p, c in zip(permissions, calls)
        ),
    )
    large.rows = [
        {
            "ref": str(i),
            "title": "a" * 70,
            "excerpt": "e" * 180,
            "date": "2026-03-01",
            "origin": "assistant",
            "kind": "activity",
        }
        for i in range(3)
    ]
    ui.send(spoken=PROMPT, native=large.prepare)
    assert finished(ui) == "A usable fact." and "Input limit" in ui.status.get()
    assert len(large.invoked) == 6 and len(large.sent) == 1
    assert not ui.chat.sent


@pytest.mark.parametrize(
    "mode", ["notes", "frame", "different_client", "stale_id", "stale_grant"]
)
def test_incompatible_inputs_or_issuer_never_reach_a_provider(ui, mode):
    fixture = Fixture(Reply(SECRET))
    issued = []

    def prepare(note, stop):
        issued.append(note.turn_id)
        binding = fixture.prepare(note, stop)
        if mode == "stale_grant":

            def rotate():
                previous = fixture.grant
                fixture.grant = ClientGrant(
                    scope=fixture.scope, prompt=note.text, expires=previous.expires
                )
                return previous

            return replace(binding, current=rotate)
        if mode == "different_client":
            scope = replace(fixture.scope, client="study")
        else:
            scope = replace(fixture.scope, submission="another")
        fixture.scope = scope
        fixture.grant = ClientGrant(
            scope=scope, prompt=note.text, expires=fixture.grant.expires
        )
        return replace(binding, context=replace(binding.context, scope=scope))

    if mode == "notes":
        ui.add_memories.set(True)
    if mode == "frame":
        ui.frame.current(1)
    ui.send(spoken=PROMPT, native=prepare)
    if mode in ("notes", "frame"):
        assert not issued and "Detach" in ui.status.get()
    else:
        wait(ui, lambda: not ui.native or ui.native.delivered)
        assert issued
    assert not fixture.sent and not ui.chat.sent and not ui.chat.budget.requests
    assert SECRET not in transcript(ui) and ui.speaker.text.empty()


def test_legacy_proposal_and_local_controls_continue_after_disabling(ui):
    fixture = Fixture(unavailable)
    ui.send(spoken=PROMPT, native=fixture.prepare)
    assert not finished(ui) and not ui.chat.sent
    ui.send(spoken="Speak slower.", native=pytest.fail)
    wait(ui, lambda: ui.status.get() == "Ready")
    assert ui.speaker.speed == 0.9 and not ui.native
    ui.send(spoken="List capabilities.", native=pytest.fail)
    wait(ui, lambda: ui.status.get() == "Ready")
    assert "Available here" in ui.reply and not ui.chat.sent
    ui.send(spoken="Tell me about boats.")
    wait(ui, lambda: ui.status.get() == "Ready")
    assert ui.reply == "Ordinary answer." and len(ui.chat.sent) == 1
    assert "@suggest" in ui.chat.sent[0][2]
    ui.send(spoken="Privacy pause", native=pytest.fail)
    assert not ui.native and not ui.speaker.reply and not ui.session.history
    assert not ui.speaker.marker and "Ordinary answer." not in transcript(ui)


def test_direct_and_progress_timing_at_the_desktop_speech_queue(ui):
    """Measure controller delivery, excluding synthesis, hardware and model latency."""
    measurements = {"direct": [], "progress": [], "after_read": []}
    for _ in range(21):
        for path in ("direct", "after_read"):
            release = Event()

            def blocked(request, stopped, release=release):
                if release.wait(2):
                    return Reply("The model floats.")
                raise TimeoutError

            fixture = (
                Fixture(Reply("The model floats."))
                if path == "direct"
                else Fixture(batch(SEARCH), blocked, permissions=(allow(SEARCH),))
            )
            # Start just after the normal 50 ms poll. Only release the second
            # answer when the progress update has reached the IPC channel.
            ui.tick()
            started = time.perf_counter()
            ui.send(spoken=PROMPT, native=fixture.prepare)
            deadline = started + 3
            while ui.speaker.text.empty():
                ui.receive(0.05)
                ui.tick()
                ui.push_state()
                if (
                    not release.is_set()
                    and ui.previous_state["status"] == "Checking the tool result…"
                ):
                    assert (
                        path == "after_read"
                        and not ui.reply
                        and ui.speaker.text.empty()
                    )
                    measurements["progress"].append(
                        1000 * (time.perf_counter() - started)
                    )
                    release.set()
                assert time.perf_counter() < deadline
                time.sleep(0.001)
            measurements[path].append(1000 * (time.perf_counter() - started))
            assert ui.speaker.text.get_nowait()[1] == "The model floats."
            assert len(fixture.sent) == (1 if path == "direct" else 2)
    assert len(measurements["progress"]) == 21
    assert all(
        p < a for p, a in zip(measurements["progress"], measurements["after_read"])
    )
    for name, (first, *warm) in measurements.items():
        print(
            f"{name} first {first:.1f} ms, 20 repeats median {median(warm):.1f} ms, "
            f"p95 {sorted(warm)[18]:.1f} ms"
        )
