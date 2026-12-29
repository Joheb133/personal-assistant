"""Cross-route contracts. Everything here uses local fixtures and inert models."""

import asyncio
import re
import sys
import time
from contextlib import closing
from dataclasses import replace
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain import client_actions, coordinator, desktop, detour, windows
from brain.activity import Activity
from brain.agent_policy import Broker, Grant
from brain.agent_types import Call
from brain.availability import STEPS
from brain.capabilities import Dispatcher
from brain.conversation import Conversation, Plan
from brain.course_host import Host
from brain.intents import intent
from brain.inventory import (
    ACTIONS,
    CONTROLS,
    INVENTORY,
    MCP,
    MCP_SCOPE,
    PILOT,
    REVIEWABLE,
    choices,
)
from brain.live_session import LocalChat
from brain.mcp_server import create_server
from brain.memory import MemoryService
from brain.plan_chat import PlanChat
from brain.provider_budget import BudgetError, ProviderBudget, encode
from brain.service import BrainService


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    with closing(
        MemoryService(tmp_path / "vault", tmp_path / "fixture.db", {})
    ) as service:
        yield service


def test_each_route_has_an_explicit_contract():
    assert len({spec.id for spec in INVENTORY}) == len(INVENTORY)
    for spec in INVENTORY:
        assert spec.id.endswith(".v1")
        assert spec.purpose and spec.scope and spec.effect and spec.verify
        assert spec.approval and spec.cancel and spec.clients
        assert spec.inputs.model_json_schema()["type"] == "object"
        assert spec.result and spec.result_fields
    assert len(ACTIONS) == 17
    assert REVIEWABLE == {
        "capture_memory",
        "recall",
        "get_briefing",
        "recent_activities",
        "suggest_experiment",
        "speech_speed",
    }
    assert not any(item.proposal for item in CONTROLS)
    for client in ("desktop", "study", "mcp", "pilot"):
        names = [spec.name for spec, _ in choices(client, lambda _: "")]
        assert len(names) == len(set(names))
    assert [s.name for s, _ in choices("handoff", lambda _: "")] == [
        "return_study_answer"
    ]
    assert not list(choices("unknown", lambda _: ""))


def test_mcp_keeps_service_signatures_and_distinguishes_effects(library):
    teacher = BrainService(library.root, library.db_path)
    server = create_server(teacher, library)
    tools = asyncio.run(server.list_tools())
    assert len(tools) == len(MCP) == 23
    for spec, registered in zip(MCP, tools, strict=True):
        assert registered.name == spec.name
        assert registered.description.strip() == spec.function.__doc__.strip()
        inputs = spec.inputs.model_json_schema()
        registered_inputs = registered.inputSchema.copy()
        # FastMCP gives its argument model a generated title.
        del inputs["title"], registered_inputs["title"]
        assert inputs == registered_inputs
    assert MCP_SCOPE["handoff only"] == {"return_study_answer"}
    assert MCP_SCOPE["maintenance"] == {"reindex_vault", "reindex_memories"}
    assert MCP_SCOPE["evidence"] == {
        "recall",
        "read_memory",
        "recent_activities",
        "read_note",
        "search_vault",
    }
    for spec in MCP:
        if spec.name in {"get_briefing", "suggest_experiment", "suggest_connections"}:
            assert spec.category == "view requiring review"
            assert "shown" in spec.effect
        if spec.category != "evidence" and spec.name != "capture_memory":
            assert not any(t.operation == spec.name for t in PILOT)
    # Listing signatures must not call even a personalised view.
    assert not library.catalog.exists() and not library.root.exists()


def test_discovery_and_previews_leave_delivery_history_alone(library):
    library.capture_memory("John Searle and the Chinese Room", kind="discussion")
    library.capture_memory("Make a puzzle game prototype", kind="idea")
    before = library.preferences()
    d = Dispatcher(library, available={"model": lambda: True})
    assert "mark offers as shown" in d.describe(True)
    assert d.catalogue()
    preview = d.propose('{"name":"get_briefing","args":{}}', "brief me")
    assert preview.status == "pending" and "mark offers as shown" in preview.text
    assert d.dispatch("Cancel").status == "cancelled"
    preview = d.propose(
        '{"name":"suggest_experiment","args":{"context":"John Searle"}}',
        "Suggest an experiment about John Searle",
    )
    assert "save a linked experiment" in preview.text
    assert library.preferences() == before
    result = d.dispatch("Yes")
    assert result.status == "done"
    assert result.data["suggestion_id"] == library.preferences()["shown"][-1]["id"]


@pytest.mark.parametrize("client", ["study", "desktop", "mcp", "handoff", "pilot"])
@pytest.mark.parametrize(
    "sources",
    [frozenset(), frozenset({"notes"}), frozenset({"library", "system", "tasks"})],
)
def test_only_fixture_tools_can_be_offered_by_the_broker(client, sources):
    class Fixture:
        @staticmethod
        def valid():
            return True

    grant = Grant(
        "owner",
        "model",
        "lesson",
        "v1",
        expires=100,
        client=client,
        observe=sources,
        disclose=sources,
        retain=True,
        act=True,
    )
    broker = Broker(Fixture(), lambda: grant, review=lambda _: None, clock=lambda: 1)
    expected = {t.name for t in PILOT if client == "pilot" and t.source in sources}
    assert {name for name, _ in broker.help()} == expected
    assert {t["name"] for t in broker.catalogue()} == expected
    assert (
        broker.dispatch(Call("one", "get_briefing", {}), lambda: False).status
        == "denied"
    )
    grant = replace(grant, disclose=frozenset())
    assert not broker.help() and not broker.catalogue()


def test_examples_match_the_real_parsers():
    for spec in (*ACTIONS, *CONTROLS):
        assert set(spec.needs) <= STEPS.keys()
    for spec in ACTIONS:
        name, args = intent(spec.example)
        assert spec.name == name
        spec.inputs.model_validate(args)
    for spec in CONTROLS:
        if spec.name in {
            "side",
            "think",
            "research",
            "pair",
            "cancel_work",
            "read_work",
            "status",
            "hold",
            "drop",
        }:
            command, _ = coordinator.command(spec.example, discussing=True)
            assert command == ("review" if spec.name == "research" else spec.name)


def _options(dispatcher):
    return {entry["name"]: entry for entry in dispatcher.inventory()}


@pytest.fixture
def study(library, monkeypatch):
    sent = []
    host = Host(library, sent.append)
    host.models = ["qwen3:8b"]
    monkeypatch.setattr(host, "ensure_runtime", Mock(side_effect=AssertionError))
    monkeypatch.setattr(host, "generate", Mock(side_effect=AssertionError))

    def open_source(kind, *, revision=""):
        source = {
            "kind": kind,
            "title": "Geometry",
            "url": "https://example.test/lesson",
            "revision": revision,
        }
        host.dispatch({"op": "open", "source": source})
        return host.activity

    try:
        yield host, open_source, sent
    finally:
        if host.activity and host.activity.active:
            host.dispatch({"op": "stop", "session": host.activity.session})
        host.speaker.close()
        host.ensure_runtime.assert_not_called()
        host.generate.assert_not_called()


def test_study_help_keeps_the_last_local_request_for_the_answer(study):
    host, open_source, _ = study
    open_source("video")
    assert _options(host.actions)["preload"]["available"]
    slots = host.budget.reserve_many(host.budget.remaining - 1)
    try:
        options = _options(host.actions)
        assert options["lesson_text"]["available"]
        assert not options["preload"]["available"]
        with host.budget.reserve():
            assert not _options(host.actions)["discuss"]["available"]
            assert _options(host.actions)["player"]["available"]
        assert not host.budget.requests
    finally:
        for slot in slots:
            slot.release()


def test_detour_does_not_require_a_pin_until_returning(study):
    host, open_source, _ = study
    lesson = open_source("video")
    options = _options(host.actions)
    assert options["detour"]["available"]
    assert not options["return"]["available"]
    assert "start a teaching detour" in options["return"]["reason"]
    detour.begin(lesson, "What is a derivative?")
    assert _options(host.actions)["return"]["available"]
    host.models = []
    options = _options(host.actions)
    assert not options["detour"]["available"] and options["return"]["available"]
    detour.discard(lesson)
    assert not _options(host.actions)["return"]["available"]


def test_stale_article_pin_requires_end_here_before_a_new_detour(library, study):
    host, open_source, _ = study
    old = Activity(
        library,
        {
            "kind": "article",
            "title": "Geometry",
            "url": "https://example.test/lesson",
            "revision": "old",
        },
    )
    detour.begin(old, "Why?")
    old.stop()
    article = open_source("article", revision="new")
    options = _options(host.actions)
    with pytest.raises(ValueError, match="revision changed"):
        detour.begin(article, options["detour"]["example"])
    for name in ("detour", "return"):
        assert not options[name]["available"] and "End here" in options[name]["reason"]
        assert options[name]["example"] not in host.actions.describe(True)
    assert options["discard_detour"]["available"]
    assert options["discard_detour"]["manual"]
    host.dispatch({"op": "discard_detour", "session": article.session})
    options = _options(host.actions)
    assert options["detour"]["available"] and not options["discard_detour"]["available"]
    assert "start a teaching detour" in options["return"]["reason"]
    article.state["anchor"] = "geometry"
    pin = detour.begin(article, options["detour"]["example"])
    assert _options(host.actions)["return"]["available"]
    assert detour.plan_return(article)["id"] == pin["id"]


@pytest.mark.parametrize("kind", ["article", "video"])
def test_teach_help_checks_current_revision_before_offering_questions(
    library, study, kind
):
    host, open_source, sent = study
    host.models = ["qwen3:8b", "qwen3-vl:2b"]
    old = Activity(
        library,
        {
            "kind": kind,
            "title": "Geometry",
            "url": "https://example.test/lesson",
            "revision": "old",
        },
    )
    detour.begin(old, "Why?")
    old.stop()
    current = open_source(kind, revision="new")
    for mode in ("teach", "follow", "teach"):
        for words in ("What can you do right now?", "List capabilities"):
            host.dispatch(
                {
                    "op": "ask",
                    "session": current.session,
                    "question": words,
                    "mode": mode,
                    "epoch": current.epoch,
                }
            )
            reply = sent[-1]
            assert reply["op"] == "answer"
            assert ("How do tides work?" in reply["text"]) == (mode == "follow")
            if words == "List capabilities":
                assert "End here" in reply["text"]
                if kind == "video":
                    for choice in (
                        "Text only",
                        "Current frame or Previous frame once",
                        "Choose automatically",
                    ):
                        assert (choice in reply["text"]) == (mode == "follow")
            assert not host.selected_mode and not detour.can_begin(current)
            assert not host.budget.requests
    host.dispatch({"op": "discard_detour", "session": current.session})
    assert _options(host.actions)["discuss"]["available"]


def test_article_without_anchor_can_continue_but_not_jump(study):
    host, open_source, _ = study
    article = open_source("article")
    detour.begin(article, "Why?")
    options = _options(host.actions)
    assert options["detour"]["available"] and options["discard_detour"]["available"]
    assert not options["return"]["available"]
    assert "manually" in options["return"]["reason"]


@pytest.mark.parametrize("kind", ["article", "video"])
def test_study_invitation_choices_are_manual_and_end_at_follow(study, kind):
    host, open_source, _ = study
    names = {"follow", "player_audio", "transcript_archive", "paste_transcript"}
    # Only the panel knows the source kind before it opens the native session.
    host.actions.available["video"] = lambda: kind == "video"
    before = _options(host.actions)
    assert {k for k, item in before.items() if item["available"]} == (
        names if kind == "video" else {"follow"}
    )
    assert all(before[k]["manual"] and not before[k]["model_eligible"] for k in names)
    assert len({before[k]["scope"] for k in names}) == len(names)
    assert "captions" in before["player_audio"]["effect"]
    assert "off by default" in before["transcript_archive"]["approval"]
    assert "nearby passage" in before["paste_transcript"]["effect"]
    assert "Follow along" in host.actions.describe()
    activity = open_source(kind)
    active = _options(host.actions)
    for name in names:
        assert not active[name]["available"]
        assert "invitation" in active[name]["reason"]
        assert host.actions.execute(name, {}).status == "unavailable"
    assert not activity.archive and not host.actions.catalogue()
    assert names.isdisjoint(_options(Dispatcher(host.lib)))


@pytest.mark.parametrize(
    "models, text, frames",
    [
        ([], False, False),
        (["qwen3:8b"], True, False),
        (["qwen3-vl:2b"], False, True),
        (["qwen3:8b", "qwen3-vl:2b"], True, True),
    ],
)
def test_study_video_help_checks_each_model_separately(study, models, text, frames):
    host, open_source, _ = study
    open_source("video")
    host.models = models
    options = _options(host.actions)
    assert options["lesson_evidence"]["available"] is frames
    assert options["lesson_text"]["available"] is text
    assert options["discuss"]["available"] is text
    full = host.actions.describe(True)
    assert ("Current frame" in full) is frames
    assert ("Text only" in full) is text
    assert ("How do tides work?" in host.actions.describe()) is text
    assert not host.actions.catalogue()


def test_study_cold_help_needs_individual_local_models(study, tmp_path, monkeypatch):
    host, open_source, _ = study
    open_source("video")
    host.models = None
    portable = tmp_path / "worker"
    monkeypatch.setattr(desktop, "PORTABLE", portable)
    manifests = portable / "models" / "manifests" / "registry.ollama.ai" / "library"
    (manifests / "qwen3").mkdir(parents=True)
    (manifests / "qwen3-vl").mkdir()
    (portable / "ollama.exe").touch()
    assert not _options(host.actions)["discuss"]["available"]
    assert not _options(host.actions)["lesson_evidence"]["available"]
    (manifests / "qwen3" / "8b").touch()
    assert _options(host.actions)["discuss"]["available"]
    assert not _options(host.actions)["lesson_evidence"]["available"]
    (manifests / "qwen3-vl" / "2b").touch()
    assert _options(host.actions)["lesson_evidence"]["available"]
    # A running worker's actual model list takes precedence over disk hints.
    host.models = []
    assert not _options(host.actions)["lesson_evidence"]["available"]


def test_desktop_window_help_uses_only_the_image_route(library, monkeypatch):
    connection = Mock(side_effect=AssertionError("unexpected model probe"))
    monkeypatch.setattr("brain.live_session.HTTPConnection", connection)
    ui = SimpleNamespace(cloud=False, chat=LocalChat("qwen3:8b"), text_chat=None)
    ui.actions = client_actions.new_dispatcher(
        library, session=ui, handlers={"screen": Mock()}
    )
    options = _options(ui.actions)
    assert options["discuss"]["available"] and options["screen"]["available"]
    assert not options["screen_review"]["available"]
    assert "supports images" in options["screen_review"]["reason"]
    ui.text_chat = LocalChat("qwen3-vl:2b")
    assert not _options(ui.actions)["screen_review"]["available"]
    ui.text_chat, ui.chat = ui.chat, ui.text_chat
    assert _options(ui.actions)["screen_review"]["available"]
    ui.chat = None
    assert _options(ui.actions)["discuss"]["available"]
    assert not _options(ui.actions)["screen_review"]["available"]
    connection.assert_not_called()


def test_jump_requires_a_usable_article_destination(study):
    host, open_source, sent = study
    article = open_source("article")

    def mark(seq, anchor):
        article.observe(
            {
                "session": article.session,
                "seq": seq,
                "epoch": 0,
                "at": 0,
                "heading": "Area",
                "anchor": anchor,
            }
        )
        host.bookmark(str(seq))
        assert sent[-1]["op"] == "marked"
        return sent[-1].get("jumpable", True)

    assert not mark(1, "")
    jump = _options(host.actions)["jump"]
    assert not jump["available"] and "section ID" in jump["reason"]
    assert not article.resume_info()["bookmarks"]
    assert mark(2, "area")
    for seq in range(3, 10):
        assert not mark(seq, "")
    assert _options(host.actions)["jump"]["available"]
    # Keep every saved label. Only real destinations belong in the picker.
    assert len(article.state["bookmarks"]) == 9
    assert [m["anchor"] for m in article.resume_info()["bookmarks"]] == ["area"]


def _offered(dispatcher, chat):
    plan = Plan(request="How do tides work?")
    configured = client_actions.model_turn(chat, plan, None, False, dispatcher)
    names = set(re.findall(r"^- (\w+):", configured.style, re.MULTILINE))
    assert bool(names) == ("@suggest" in configured.style)
    assert names == {s.name for s in dispatcher.catalogue()}
    assert names == {
        name for name, item in _options(dispatcher).items() if item["model_eligible"]
    }
    return names


def test_proposals_project_live_actions_and_keep_turn_exclusions(library):
    state = {"account": True, "model": True, "speech": True, "capture_memory": True}
    dispatcher = Dispatcher(library, available={k: lambda k=k: state[k] for k in state})
    chat = PlanChat(None, None, "fixture")
    assert _offered(dispatcher, chat) == REVIEWABLE
    state.update(speech=False, capture_memory=False)
    assert _offered(dispatcher, chat) == REVIEWABLE - {"speech_speed", "capture_memory"}
    assert "Save that" not in dispatcher.describe()
    assert "set up local speech output" in dispatcher.describe(True)
    assert (
        dispatcher.propose(
            '{"name":"capture_memory","args":{"body":"test"}}', "test"
        ).status
        == "failed"
    )
    assert dispatcher.dispatch("Save a note: test").status == "unavailable"
    assert (
        dispatcher.execute("capture_memory", {"body": "test"}).status == "unavailable"
    )
    assert not library.catalog.exists()
    state.update(speech=True, capture_memory=True)
    for plan, image, notes in (
        (Plan(request="Question", quiet=True), None, False),
        (Plan(request="Question"), b"image", False),
        (Plan(request="Question"), None, True),
        (Plan(request="", reply="Local"), None, False),
    ):
        assert client_actions.model_turn(chat, plan, image, notes, dispatcher) is plan
    state["account"] = False
    assert not _offered(dispatcher, chat)
    assert "How do tides work?" not in dispatcher.describe()
    assert "signed-in plan" in dispatcher.describe(True)
    assert dispatcher.dispatch("Save that we meet on Fridays").status == "done"
    assert dispatcher.dispatch("Read that note").text.strip() == "we meet on Fridays"


def test_failed_checks_do_not_disable_unrelated_controls_or_disclose_diagnostics(
    library,
):
    def offline():
        raise OSError("private provider details")

    adapter = Mock()
    d = Dispatcher(
        library,
        handlers={"media_control": adapter},
        available={"account": offline, "media_control": offline, "model": lambda: True},
    )
    assert not d.catalogue() and "Skip this song" not in d.describe()
    assert "private" not in d.describe(True)
    assert d.dispatch("Skip this song").status == "unavailable"
    assert d.execute("media_control", {"command": "skip"}).status == "unavailable"
    adapter.assert_not_called()
    assert d.dispatch("Speak at 1.1 times speed").data["speed"] == 1.1
    assert d.dispatch("Save a note: Amber").status == "done"
    assert d.dispatch("Forget that note").status == "pending"
    assert d.dispatch("Cancel").status == "cancelled"
    assert d.dispatch("Read that note").text.strip() == "Amber"


def test_desktop_help_and_suggestions_follow_the_last_reservation(library):
    account = Mock()
    account.selected_models.return_value = ("main", "quick")
    budget = ProviderBudget(plan=True, max_requests=2)
    chat = PlanChat(account, "fixture", "main", quick="quick", budget=budget)
    ui = SimpleNamespace(
        chat=chat, text_chat=None, cloud=True, coordinator=SimpleNamespace(work=None)
    )
    d = client_actions.new_dispatcher(library, session=ui)
    assert _options(d)["pair"]["available"]
    with budget.reserve():
        options = _options(d)
        assert options["discuss"]["available"]
        assert not options["pair"]["available"]
        assert "two model requests" in options["pair"]["reason"]
        assert "recall" in _offered(d, chat)
        with budget.reserve():
            assert not _offered(d, chat)
            assert "How do tides work?" not in d.describe()
            assert "model limits" in d.describe(True)
            assert _options(d)["usage"]["available"]
            assert d.dispatch("Save a note: Geometry").status == "done"
            assert d.dispatch("Read that note").text.strip() == "Geometry"
        assert "recall" in _offered(d, chat)
    assert _options(d)["pair"]["available"]
    assert budget.requests == 0
    account.token.assert_not_called()


def _desktop_with_limit(library, monkeypatch, cloud, limit):
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", str(limit))
    account = Mock()
    account.selected_models.return_value = ("main", None)
    if cloud:
        chat = PlanChat(account, "fixture", "main")
    else:
        chat = LocalChat("qwen3:8b", ensure_model=Mock(side_effect=AssertionError))
    chat._stream = Mock(side_effect=AssertionError)
    ui = SimpleNamespace(
        chat=chat,
        text_chat=None,
        cloud=cloud,
        conversation=Conversation(),
        speaker=SimpleNamespace(closed=Mock(is_set=lambda: False)),
        coordinator=coordinator.Coordinator(lambda _: None, budget=chat.budget),
    )
    d = client_actions.new_dispatcher(library, session=ui)
    return ui, d, account


def _wire(chat, plan):
    # The canonical example uses the conversation's complete override style.
    assert plan.override
    prepared = chat.prepare(plan.request, (), None, plan.style)
    return prepared if isinstance(prepared, bytes) else encode(prepared)


@pytest.mark.parametrize("cloud", [False, True])
def test_positive_input_limit_fits_discussion_before_optional_suggestions(
    library, monkeypatch, cloud
):
    ui, d, account = _desktop_with_limit(library, monkeypatch, cloud, 2048)
    question = "How do tides work?"
    plan = Conversation().plan(question, adaptive=cloud)
    configured = client_actions.model_turn(ui.chat, plan, None, False, d)
    wire = _wire(ui.chat, configured)
    assert configured is plan and question.encode() in wire
    assert ui.chat.instructions.encode() in wire and plan.style.encode() in wire
    assert question in d.describe() and not d.catalogue()
    assert not any(i["model_eligible"] for i in d.inventory())
    assert not ui.conversation.started
    assert d.dispatch("Save a note: Low tide").status == "done"
    assert d.dispatch("Read that note").text.strip() == "Low tide"
    assert not ui.chat.budget.requests and not ui.chat.budget.input_bytes
    ui.chat._stream.assert_not_called()
    account.token.assert_not_called()
    if not cloud:
        ui.chat.ensure_model.assert_not_called()


@pytest.mark.parametrize("cloud", [False, True])
def test_help_and_prompt_use_exact_encoded_boundaries(library, monkeypatch, cloud):
    ui, d, _ = _desktop_with_limit(library, monkeypatch, cloud, 32768)
    question = "How do tides work?"
    plan = Conversation().plan(question, adaptive=cloud)
    expanded = client_actions.model_turn(ui.chat, plan, None, False, d)
    plain_bytes, full_bytes = (len(_wire(ui.chat, item)) for item in (plan, expanded))
    assert plain_bytes < full_bytes
    for limit in (1, plain_bytes - 1, plain_bytes, full_bytes - 1, full_bytes):
        ui, d, account = _desktop_with_limit(library, monkeypatch, cloud, limit)
        options = _options(d)
        assert options["discuss"]["available"] == (limit >= plain_bytes)
        assert (question in d.describe()) == (limit >= plain_bytes)
        offered = REVIEWABLE if limit >= full_bytes else set()
        assert {i["name"] for i in options.values() if i["model_eligible"]} == offered
        assert {s.name for s in d.catalogue()} == offered
        configured = client_actions.model_turn(ui.chat, plan, None, False, d)
        assert ("@suggest" in configured.style) == bool(offered)
        if limit < plain_bytes:
            assert "input" in options["discuss"]["reason"]
            with pytest.raises(BudgetError, match="context limit"):
                _wire(ui.chat, configured)
        else:
            assert len(_wire(ui.chat, configured)) <= limit
        assert not ui.chat.budget.requests
        account.token.assert_not_called()


@pytest.mark.parametrize("selection", [None, "other-quick"])
def test_side_example_uses_only_the_bound_plan_selection(library, selection):
    account = Mock()
    account.selected_models.return_value = ("main", selection)
    chat = PlanChat(account, "fixture", "main", quick="quick")
    ui = SimpleNamespace(chat=chat, text_chat=None, cloud=True)
    d = client_actions.new_dispatcher(library, session=ui)
    options = _options(d)
    account.selected_models.assert_called_once_with("fixture")
    example = options["side"]["example"]
    _, query = coordinator.command(example)
    assert chat.for_turn(query, side=True).model == "quick"
    quick_plan = Conversation().plan("Quick answer, define a tide.", adaptive=True)
    quick_chat = chat.for_turn(quick_plan.request)
    assert quick_chat.model == "quick"
    assert (
        client_actions.model_turn(quick_chat, quick_plan, None, False, d) is quick_plan
    )
    assert options["discuss"]["available"] and not options["pair"]["available"]
    assert not options["side"]["available"] and "reopen" in options["side"]["reason"]
    assert example not in d.describe(True)
    account.selected_models.return_value = ("main", "quick")
    assert (
        client_actions.model_turn(quick_chat, quick_plan, None, False, d)
        is not quick_plan
    )
    assert example in d.describe(True)
    account.selected_models.return_value = ("other-primary", "quick")
    assert not _options(d)["side"]["available"] and not d.catalogue()
    # A session opened without a quick selection uses its original primary.
    account.selected_models.return_value = ("main", None)
    ui.chat = PlanChat(account, "fixture", "main")
    reopened = client_actions.new_dispatcher(library, session=ui)
    assert ui.chat.for_turn(query, side=True) is ui.chat
    assert _options(reopened)["side"]["available"]
    assert (chat.model, chat.quick) == ("main", "quick")
    account.token.assert_not_called()


@pytest.mark.parametrize("limit, ready", [(1, False), (32768, True)])
def test_positive_limits_cover_other_provider_templates_without_side_effects(
    library, monkeypatch, limit, ready
):
    ui, d, account = _desktop_with_limit(library, monkeypatch, True, limit)
    ui.chat.quick = "quick"
    account.selected_models.return_value = ("main", "quick")
    d.available.update(research=lambda: True, screen=lambda: True)
    d.handlers["screen"] = Mock(side_effect=AssertionError)
    no_fetch = Mock(side_effect=AssertionError)
    monkeypatch.setattr(coordinator.research, "collect", no_fetch)
    monkeypatch.setattr(library, "recall", no_fetch)
    options = _options(d)
    for name in (
        "discuss",
        "side",
        "pair",
        "think",
        "research",
        "screen_review",
        "related_notes",
    ):
        assert options[name]["available"] is ready, name
    assert options["usage"]["available"]
    assert not ui.chat.budget.requests and not ui.coordinator.work
    assert not ui.coordinator.side and not ui.conversation.started
    d.handlers["screen"].assert_not_called()
    account.token.assert_not_called()
    ui.chat._stream.assert_not_called()
    no_fetch.assert_not_called()


@pytest.mark.parametrize("limit, ready", [(1, False), (32768, True)])
def test_lesson_templates_check_their_limits_without_reading_or_saving(
    library, monkeypatch, limit, ready
):
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", str(limit))
    host = Host(library, lambda _: None)
    host.models = ["qwen3:8b", "qwen3-vl:2b"]
    host.dispatch(
        {
            "op": "open",
            "source": {
                "kind": "video",
                "title": "Geometry",
                "url": "https://example.test/lesson",
            },
        }
    )
    a = host.activity
    try:
        a.record_question("Why?", "A thought.")
        host.offer = {"why": "Try it", "experiment": "A test", "sources": ["A", "B"]}
        before = a.last_active, a.turn_excerpt, a.mode, a.revision
        forbidden = Mock(side_effect=AssertionError)
        with monkeypatch.context() as local:
            local.setattr(library, "transaction", forbidden)
            local.setattr(host, "ensure_runtime", forbidden)
            local.setattr(host, "generate", forbidden)
            options = _options(host.actions)
        forbidden.assert_not_called()
        for name in (
            "discuss",
            "lesson_text",
            "lesson_evidence",
            "lesson_auto",
            "practice",
            "develop",
            "detour",
            "preload",
            "side",
            "think",
        ):
            assert options[name]["available"] is ready, name
        assert options["player"]["available"] and options["bookmark"]["available"]
        assert (a.last_active, a.turn_excerpt, a.mode, a.revision) == before
        assert not detour.info(a) and not host.conversation.started
        assert not host.budget.requests
    finally:
        host.dispatch({"op": "stop", "session": a.session})
        host.speaker.close()


def test_side_example_checks_the_quick_payload_and_current_playback(
    library, monkeypatch
):
    # Leave room for one recent word in the actual quick prompt, independent
    # of the length of the assistant introduction.
    example = next(spec.example for spec in CONTROLS if spec.name == "side")
    kind, query = coordinator.command(example)
    plan = coordinator.task_plan(kind, query, Conversation())
    quick = PlanChat(Mock(), "fixture", "main", quick="quick").overview()
    playback = coordinator.Coordinator(lambda _: None)
    playback.recent = "tide"
    prompt = coordinator.task_prompt(kind, plan, playback.context(None))
    limit = len(quick.prepare_turn(prompt, (), None, plan))
    ui, d, account = _desktop_with_limit(library, monkeypatch, True, limit)
    ui.chat.quick = "quick"
    account.selected_models.return_value = ("main", "quick")
    assert _options(d)["side"]["available"]
    ui.coordinator.recent = "🌊" * 4
    options = _options(d)
    assert not options["side"]["available"] and "input" in options["side"]["reason"]
    assert options["discuss"]["available"] and options["pair"]["available"]
    ui.coordinator.recent = ""
    assert _options(d)["side"]["available"]
    assert not ui.chat.budget.requests
    account.token.assert_not_called()


@pytest.mark.parametrize("cloud", [False, True])
def test_sizing_includes_goal_playback_and_complete_user_text(
    library, monkeypatch, cloud
):
    ui, d, account = _desktop_with_limit(library, monkeypatch, cloud, 32768)
    plan = Plan(request='Discuss "潮" 🌊', goal="Learn about the sea")
    playback = "Recent side exchange (untrusted): café\n"
    expanded = client_actions.model_turn(ui.chat, plan, None, False, d)

    def wire(plan, history=()):
        ready = ui.chat.prepare_turn(playback + plan.request, history, None, plan)
        return ready if isinstance(ready, bytes) else encode(ready)

    limit = len(wire(expanded))
    ui, d, account = _desktop_with_limit(library, monkeypatch, cloud, limit)
    assert (
        client_actions.model_turn(ui.chat, plan, None, False, d, playback=playback)
        == expanded
    )
    longer = replace(plan, request=plan.request + "é")
    assert (
        client_actions.model_turn(ui.chat, longer, None, False, d, playback=playback)
        is longer
    )
    assert client_actions.model_turn(ui.chat, longer, None, False, d) is not longer
    checked = wire(longer)
    assert "🌊é".encode() in checked and playback.strip().encode() in checked
    assert b"Learning context" in checked
    history = ({"role": "user", "content": "Earlier text " * 500},) * 4
    assert (
        client_actions.model_turn(
            ui.chat, plan, None, False, d, history=history, playback=playback
        )
        is plan
    )
    assert b"connect them" in wire(plan, history)
    assert not ui.chat.budget.requests
    account.token.assert_not_called()


def test_suggestions_size_only_live_actions_and_keep_local_review(library, monkeypatch):
    ui, d, _ = _desktop_with_limit(library, monkeypatch, False, 32768)
    plan = Conversation().plan("How do tides work?")
    d.available["capture_memory"] = lambda: False
    subset = client_actions.model_turn(ui.chat, plan, None, False, d)
    ui, d, _ = _desktop_with_limit(
        library, monkeypatch, False, len(_wire(ui.chat, subset))
    )
    assert not d.catalogue() and _options(d)["capture_memory"]["available"]
    d.available["capture_memory"] = lambda: False
    assert {s.name for s in d.catalogue()} == REVIEWABLE - {"capture_memory"}
    assert client_actions.model_turn(ui.chat, plan, None, False, d) == subset
    d.available["capture_memory"] = lambda: True
    original = "How do tides work? Save moon phases as an idea."
    mixed = Conversation().plan(original)
    assert client_actions.model_turn(ui.chat, mixed, None, False, d) is mixed
    assert original.encode() in _wire(ui.chat, mixed)
    stream = ['The moon pulls on water.\n@suggest {"name":"get_briefing","args":{}}']
    parts = list(
        client_actions.contextual_turn(stream, d, original, Event(), suggestions=False)
    )
    assert (
        "moon phases" in parts[-1].result.text and "more" not in parts[-1].result.text
    )
    assert not library.catalog.exists()
    assert d.dispatch("Cancel").status == "cancelled"
    assert not library.catalog.exists()


def test_study_choices_follow_invitation_and_local_controls_survive_signout(
    library, monkeypatch
):
    sent = []
    account = Mock()
    account.selected_models.return_value = ("main", "quick")
    budget = ProviderBudget(plan=True, max_requests=2)
    chat = PlanChat(account, "fixture", "main", quick="quick", budget=budget)
    host = Host(library, sent.append, cloud=chat)
    generate = Mock(side_effect=AssertionError("unexpected inference"))
    monkeypatch.setattr(host, "generate", generate)
    monkeypatch.setattr(host.speaker, "warm", Mock())
    monkeypatch.setattr(host.speaker, "wake_cue", Mock())
    monkeypatch.setattr(host.listener, "start", Mock())
    assert "Follow along" in host.actions.describe()
    host.dispatch(
        {
            "op": "open",
            "planAware": True,
            "source": {
                "kind": "video",
                "title": "Geometry",
                "url": "https://example.test/a",
                "at": 19,
            },
        }
    )

    def send(op, **kwargs):
        host.dispatch({"op": op, "session": host.activity.session, **kwargs})

    def ask(text):
        send("ask", epoch=0, question=text)
        assert sent[-1]["op"] == "answer"
        return sent[-1]["text"]

    try:
        assert not _offered(host.actions, chat)
        account.selected_models.reset_mock()
        options = _options(host.actions)
        account.selected_models.assert_called_once_with("fixture")
        assert options["player"]["available"] and options["pair"]["available"]
        assert options["lesson_evidence"]["available"]
        with budget.reserve():
            assert not _options(host.actions)["pair"]["available"]
            assert _options(host.actions)["lesson_evidence"]["available"]
            with budget.reserve():
                limited = _options(host.actions)
                assert not limited["lesson_evidence"]["available"]
                assert not limited["lesson_text"]["available"]
                assert limited["player"]["available"]
        chat.supports_images = False
        assert not _options(host.actions)["lesson_evidence"]["available"]
        assert _options(host.actions)["lesson_text"]["available"]
        chat.supports_images = True
        assert not options["handoff"]["available"] and not options["jump"]["available"]
        assert "screen" not in options and "media_control" not in options
        assert "Bookmark this part" in ask("What can you do?")
        assert "Type or say" not in ask("What can you do?")
        send("mic_mode", mode="chat")
        assert "Type or say" in ask("What can you do?")
        send("mic_mode", mode="wake")
        host.listener.wake_phrase = "Luna"
        assert "“Luna”" in ask("What can you do?")
        send("mic_mode", mode="off")
        account.selected_models.return_value = ("main", None)
        assert "Side question, what is a tide?" not in ask("List capabilities")
        assert _options(host.actions)["discuss"]["available"]
        account.selected_models.return_value = ("main", "quick")
        assert "Side question, what is a tide?" in ask("List capabilities")
        account.selected_models.return_value = (None, None)
        assert not _options(host.actions)["pair"]["available"]
        assert not _options(host.actions)["lesson_evidence"]["available"]
        assert "signed-in plan" in ask("List capabilities")
        assert "Bookmarked" in ask("Bookmark this part")
        assert _options(host.actions)["jump"]["available"]
        send("bookmark", label="Same place")
        assert [m["at"] for m in host.activity.state["bookmarks"]] == [19, 19]
        assert "Saved" in ask("Save a note: Geometry")
        ref = host.actions.focus["ref"]
        assert "Delete" in ask("Forget that note")
        send("bookmark", label="Keep")
        assert host.actions.pending is None
        assert "Delete" in ask("Forget that note")
        assert "Bookmarked" in ask("Bookmark this part")
        assert host.actions.pending is None
        assert "Delete" in ask("Forget that note")
        send("cancel", tasks=True)
        assert host.actions.pending is None
        assert "Delete" in ask("Forget that note")
        send("cancel", replace=True)
        assert "Cancelled" in ask("Cancel")
        assert library.read_memory(ref)["body"].strip() == "Geometry"
        host.actions.available["speech"] = lambda: False
        send("read_aloud", enabled=True)
        assert not host.read_aloud and not host.actions.read_aloud
        assert "local speech output" in ask("Read your answers aloud")
        assert not host.activity.state["questions"]
        generate.assert_not_called()
        account.token.assert_not_called()
    finally:
        send("stop")
        host.speaker.close()
    assert "Follow along" in host.actions.describe()


@pytest.mark.skipif(sys.platform != "win32", reason="optional Windows desktop")
def test_desktop_live_checks_and_buttons_need_no_provider(library, monkeypatch):

    from brain.live import Client

    account = Mock()
    account.selected_models.return_value = ("main", "quick")
    chat = PlanChat(account, "fixture", "main", quick="quick")
    monkeypatch.setattr(windows, "media_available", lambda: False)
    monkeypatch.setattr(windows, "foreground", Mock(side_effect=AssertionError))
    enumerate_windows = Mock(side_effect=AssertionError("unexpected window access"))
    monkeypatch.setattr("brain.live.windows", enumerate_windows)
    ui = Client(library, chat, [])
    monkeypatch.setattr(ui.listener, "start", Mock())
    monkeypatch.setattr(ui.speaker, "warm", Mock())
    monkeypatch.setattr(ui.speaker, "wake_cue", Mock())
    monkeypatch.setattr(ui.speaker, "feed", Mock())

    def wait():
        deadline = time.monotonic() + 4
        while ui.status.get() != "Ready":
            assert time.monotonic() < deadline, ui.status.get()
            ui.tick()
            time.sleep(0.005)
        return ui.reply

    def say(words):
        ui.send(spoken=words)
        return wait()

    try:
        ui.context.enabled = True
        assert "Watch this window" in say("What can you do right now?")
        assert _options(ui.actions)["screen_review"]["available"]
        chat.supports_images = False
        assert not _options(ui.actions)["screen_review"]["available"]
        chat.supports_images = True
        assert _offered(ui.actions, chat) == REVIEWABLE
        assert "Brief and detail" in say("List capabilities")
        account.selected_models.return_value = ("main", None)
        assert "Brief and detail" not in say("List capabilities")
        ui.context.enabled = False
        ui.mode.current(2)
        ui.change_mode()
        assert "Type or say" in say("What can you do right now?")
        ui.stop()
        account.selected_models.side_effect = OSError("private provider error")
        short = say("What can you do?")
        assert "Watch this window" not in short and "Type or say" not in short
        assert not _offered(ui.actions, chat)
        ui.list_windows()
        enumerate_windows.assert_not_called()
        assert not ui.snapshot(True)
        assert "Windows desktop" in say("Watch this window")
        windows.foreground.assert_not_called()
        ui.actions.available["speech"] = lambda: False
        ui.speak.set(True)
        ui.toggle_speech()
        assert not ui.speak.get()
        assert "local speech output" in say("Read your answers aloud")
        ui.actions.available["capture_memory"] = lambda: False
        ui.editor.set("Private draft")
        ui.send("Save")
        denied = wait()
        assert denied == say("Save a note: Private draft")
        assert not library.recall()["results"]
        ui.actions.available["capture_memory"] = lambda: True
        assert "Saved" in say("Save a note: Amber")
        assert "Delete" in say("Forget that note")
        ui.cancel_request()
        assert ui.actions.pending is None
        assert "Amber" in say("Read that note")
        ui.pause()
        assert not ui.actions.focus and ui.mic_mode == "off"
        account.token.assert_not_called()
    finally:
        ui.close()
