"""Cross-route contracts. Everything here uses local fixtures and inert models."""

import asyncio
from contextlib import closing
from dataclasses import replace

import pytest

from brain.agent_policy import Broker, Grant
from brain.agent_types import Call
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
from brain.mcp_server import create_server
from brain.memory import MemoryService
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
    assert len(ACTIONS) == 16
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
