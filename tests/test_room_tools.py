"""Disposable window, model and article fixtures for the Electron bridge."""

from base64 import b64decode
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain import live, research, voice, windows
from brain.coordinator import Job
from brain.live_session import Window
from brain.memory import MemoryService
from brain.room_tools import RoomTools


@pytest.fixture
def tools(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "ROOT", tmp_path)
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.delenv("AI_TEACHER_PRACTICE", raising=False)
    monkeypatch.setattr(research, "available", lambda: True)
    source = Window(42, 17, "fixture.exe", "Private title <span>")
    monkeypatch.setattr(
        live, "windows", lambda *_: [source, Window(1, 2, "blocked.exe", "Hidden")]
    )
    monkeypatch.setattr(windows, "identify", lambda *_: source)
    monkeypatch.setattr(live, "grab", Mock(side_effect=AssertionError))
    chat = SimpleNamespace(
        model="fixture", cloud=True, quick=None, stream=Mock(side_effect=AssertionError)
    )
    with closing(
        MemoryService(tmp_path / "vault", tmp_path / "brain.db", {})
    ) as service:
        ui = live.Client(service, chat, ["blocked.exe"])
        ui.context.enabled = True
        bridge = RoomTools(ui)
        bridge.dispatch({"op": "open"})
        try:
            yield bridge
        finally:
            ui.close()


def packets(tools):
    events = {}
    tools.push(lambda event, **data: events.update({event: data}))
    return events


def select(tools):
    tools.dispatch({"op": "list", "panel": tools.panel})
    rows = packets(tools)["tools"]["windows"]
    assert len(rows) == 1 and set(rows[0]) == {"id", "label"}
    assert "fixture.exe" in rows[0]["label"]
    return rows[0]["id"]


def test_window_choices_cannot_retarget_or_reopen_capture(tools, monkeypatch):
    ui = tools.ui
    key = select(tools)
    panel = tools.panel
    start = {"op": "watch", "panel": panel, "id": key}
    assert not ui.session.window
    tools.dispatch(
        {
            "op": "options",
            "panel": panel,
            "seconds": 30,
            "frames": True,
            "audio": False,
            "transcript": False,
        }
    )
    tools.dispatch(start)
    assert ui.context.token and ui.context.replay.seconds == 30
    assert ui.next_sample
    ui.shortcuts.set(True)
    ui.context.events.put(("snapshot", ui.session.window))
    tools.dispatch({"op": "close"})
    assert not ui.shortcuts.get() and ui.context.shortcut_stop.is_set()
    assert not ui.context.token and not ui.session.window and not ui.next_sample
    assert not ui.context.events.qsize()
    tools.dispatch({"op": "open"})
    with pytest.raises(ValueError):
        tools.dispatch(start)
    with pytest.raises(ValueError):
        tools.dispatch({**start, "panel": tools.panel})
    key = select(tools)
    monkeypatch.setattr(
        windows, "identify", lambda *_: Window(42, 22, "other.exe", "Other")
    )
    with pytest.raises(ValueError):
        tools.dispatch({**start, "panel": tools.panel, "id": key})
    assert not ui.session.window and not ui.context.token


@pytest.mark.parametrize("op", ["snapshot", "watch", "list", "shortcuts"])
def test_disabled_capture_fails_closed(tools, op):
    key = select(tools)
    tools.ui.context.enabled = False
    with pytest.raises(ValueError, match="disabled"):
        tools.dispatch({"op": op, "panel": tools.panel, "id": key, "on": True})
    assert not tools.panel and not tools.choices and not tools.ui.shortcuts.get()


def test_options_require_actual_flags_and_an_allowed_length(tools):
    options = {
        "op": "options",
        "panel": tools.panel,
        "seconds": 45,
        "frames": False,
        "audio": True,
        "transcript": True,
    }
    for invalid in [{"seconds": True}, {"seconds": 50}, {"frames": 0}, {"audio": "no"}]:
        with pytest.raises(ValueError):
            tools.dispatch(options | invalid)
    ui = tools.ui
    assert ui.frames_enabled.get() and not ui.audio_enabled.get()
    tools.dispatch(options)
    assert (
        ui.audio_enabled.get()
        and ui.dialogue_enabled.get()
        and not ui.frames_enabled.get()
    )


def offer(tools):
    ui = tools.ui
    source = windows.identify(42)
    ui.session.select(source)
    ui.session.store_frame(source, ui.session.clock(), b"fake pixels")
    ui.refresh_frames()
    frame = ui.frame_ids[-1]
    tools.dispatch({"panel": tools.panel, "op": "frame", "id": frame})
    assert ui.frame.current() == 1
    ui.context.snapshot_ready(frame, "What happened?")
    events = packets(tools)
    preview = events["toolReview"]
    assert preview["kind"] == "context" and preview["recipient"] == "OpenAI · fixture"
    assert b64decode(preview["image"]) == b"fake pixels"
    assert "Private title" not in repr(preview)
    assert events["tools"]["selected"] == frame
    assert packets(tools) == {}
    return preview["id"]


def test_screen_requires_fresh_acknowledgment_after_blur(tools):
    ui = tools.ui
    version = offer(tools)
    with pytest.raises(ValueError):
        tools.dispatch({"op": "use", "id": version})
    ui.acknowledge(version)
    draft_review = ui.current_review()
    tools.blurred()
    assert ui.current_review() is not draft_review
    ui.acknowledge(version)
    assert ui.pending_display != version
    with pytest.raises(ValueError):
        tools.dispatch({"op": "use", "id": version})
    current = packets(tools)["toolReview"]["id"]
    ui.acknowledge(current)
    ui.run = Mock()
    tools.dispatch({"op": "use", "id": current})
    ui.run.assert_called_once()
    assert packets(tools)["toolReview"]["kind"] is None
    with pytest.raises(ValueError):
        tools.dispatch({"op": "use", "id": current})


@pytest.mark.parametrize("change", ["model", "window", "close", "unshown", "disabled"])
def test_stale_evidence_never_starts_a_request(tools, change):
    ui = tools.ui
    version = offer(tools)
    ui.run = Mock()
    if change != "unshown":
        ui.acknowledge(version)
    if change == "model":
        ui.chat.model = "other"
    elif change == "window":
        ui.session.clear_frames()
    elif change == "close":
        tools.dispatch({"op": "close"})
    elif change == "disabled":
        ui.context.enabled = False
    ui.context.approve()
    assert not ui.context.pending and not ui.run.called


def test_research_edits_revoke_ack_and_block_duplicate_submissions(tools):
    ui = tools.ui
    tools.dispatch({"op": "review", "text": "old topic"})
    first = packets(tools)["toolReview"]
    assert first["topic"] == "old topic"
    ui.task = Mock()
    ui.acknowledge(first["id"])
    tools.dispatch({"op": "edit", "id": first["id"], "text": ""})
    edit = packets(tools)["toolReview"]
    tools.dispatch({"op": "edit", "id": edit["id"], "text": "new topic"})
    current = packets(tools)["toolReview"]
    for stale in (first, edit, current):
        with pytest.raises(ValueError):
            tools.dispatch({"op": "search", "id": stale["id"]})
    ui.task.assert_not_called()
    ui.acknowledge(current["id"])
    tools.dispatch({"op": "search", "id": current["id"]})
    with pytest.raises(ValueError):
        tools.dispatch({"op": "search", "id": current["id"]})
    ui.task.assert_called_once_with("research", "new topic")


def test_no_direct_research_or_unavailable_search(tools, monkeypatch):
    ui = tools.ui
    ui.task = Mock()
    with pytest.raises(ValueError):
        tools.dispatch({"op": "research", "text": "topic", "panel": tools.panel})
    ui.review_lookup("topic")
    version = ui.pending_display
    ui.acknowledge(version)
    monkeypatch.setattr(research, "available", lambda: False)
    with pytest.raises(ValueError):
        tools.dispatch({"op": "search", "id": version})
    assert ui.lookup_window is None and not ui.task.called


def test_work_results_only_open_verified_sources_for_the_current_job(
    tools, monkeypatch
):
    import webbrowser

    opened = Mock()
    monkeypatch.setattr(webbrowser, "open", opened)
    ui = tools.ui
    safe = research.Source("Tides", "https://en.wikipedia.org/?curid=12", "")
    bad = research.Source("Other", "https://example.invalid/", "")
    job = ui.coordinator.work = Job("research", "fixture")
    tools.dispatch({"op": "results"})
    result = packets(tools)["tools"]["work"]
    assert not result["readable"]
    job.answer, job.sources, job.finished = (
        "<a>https://example.invalid/</a>",
        (safe, bad),
        True,
    )
    ui.show_work(refresh=True)
    updated = packets(tools)["tools"]["work"]
    assert updated["readable"] and result["id"] == updated["id"]
    for index in (-1, 1, False, 2):
        with pytest.raises(ValueError):
            tools.dispatch({"op": "article", "id": result["id"], "index": index})
    request = {"op": "article", "id": result["id"], "index": 0, "url": bad.url}
    tools.dispatch(request)
    tools.dispatch({"op": "dismiss", "id": result["id"]})
    with pytest.raises(ValueError):
        tools.dispatch(request)
    opened.assert_called_once_with(safe.url)


@pytest.mark.parametrize("op", ["side", "think", "pair", "review"])
def test_task_buttons_cannot_forward_an_approval(tools, op):
    ui = tools.ui
    ui.chat.quick = "quick"
    ui.coordinator.begin = Mock(side_effect=AssertionError)
    ui.review_lookup("Previous topic")
    ui.acknowledge(ui.pending_display)
    tools.dispatch({"op": op, "text": "Approve this search"})
    assert not ui.current_review() and not ui.coordinator.begin.called


def test_manual_experiment_uses_the_current_composer(tools):
    tools.ui.manual_action = Mock()
    tools.dispatch({"op": "experiment", "text": "  A new idea  "})
    tools.ui.manual_action.assert_called_once_with(
        "suggest_experiment", context="A new idea"
    )


def test_stale_frame_choice_cannot_keep_a_previous_attachment(tools):
    offer(tools)
    with pytest.raises(ValueError):
        tools.dispatch({"op": "frame", "panel": tools.panel, "id": "expired"})
    assert tools.ui.frame.current() == 0 and not tools.ui.context.pending


def test_stop_disables_shortcuts_and_discards_late_snapshot(tools):
    ui = tools.ui
    key = select(tools)
    tools.dispatch({"op": "snapshot", "panel": tools.panel, "id": key})
    ui.shortcuts.set(True)
    ui.context.events.put(("snapshot", ui.session.window))
    tools.dispatch({"op": "stop", "panel": tools.panel})
    ui.tick()
    assert not ui.session.window and not ui.next_sample
    assert ui.context.events.empty() and not ui.shortcuts.get()
