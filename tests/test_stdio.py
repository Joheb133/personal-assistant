import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from brain.activity import Activity
from brain.handoff import Handoff
from brain.lesson import Exchange
from brain.memory import MemoryService


def test_stdio(tmp_path):
    async def run():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "brain.mcp_server"],
            cwd=str(tmp_path),
            env={
                # The interpreter can come from another worktree's environment.
                "PYTHONPATH": str(Path(__file__).resolve().parents[1]),
                "AI_TEACHER_EMBEDDINGS": "off",
                "AI_TEACHER_LEGACY_VAULTS": "{}",
                "AI_TEACHER_VAULT_PATH": str(tmp_path / "vault"),
                "AI_TEACHER_DB_PATH": str(tmp_path / "test.db"),
            },
        )
        async with (
            asyncio.timeout(30),
            stdio_client(params) as (reader, writer),
            ClientSession(reader, writer) as client,
        ):
            await client.initialize()
            tools = (await client.list_tools()).tools
            schemas = {tool.name: tool.inputSchema for tool in tools}
            for name in ("upsert_source", "upsert_concept"):
                assert not {"body", "domains"} & set(schemas[name]["required"])
            assert {"new_strengths", "resolved_strengths"} <= schemas["record_review"][
                "properties"
            ].keys()
            assert (
                await client.call_tool(
                    "search_vault", {"query": "test", "type": "review"}
                )
            ).isError
            assert len(tools) == 23
            assert {t.name for t in tools} == {
                "return_study_answer",
                "weekly_action",
                "get_learner_context",
                "get_study_agenda",
                "read_note",
                "search_vault",
                "upsert_source",
                "upsert_concept",
                "log_session",
                "record_review",
                "reindex_vault",
                "reindex_memories",
                "capture_memory",
                "get_briefing",
                "recent_activities",
                "update_question",
                "read_memory",
                "recall",
                "revise_memory",
                "start_learning",
                "suggest_connections",
                "suggest_experiment",
                "record_feedback",
            }
            exchange = Handoff()
            try:
                code = exchange.open("test")
                payload = {
                    "code": code,
                    "answer": "Multiply local rates.",
                    "source": "T3, supplied text",
                    "uncertainty": "No diagram provided.",
                }
                result = await client.call_tool("return_study_answer", payload)
                assert not result.isError, result
                assert exchange.poll() == {"op": "handoff_reply", **payload}
                assert (await client.call_tool("return_study_answer", payload)).isError
            finally:
                exchange.close()
            saved = await client.call_tool(
                "capture_memory", {"body": "Explore philosophy", "kind": "interest"}
            )
            assert not saved.isError, saved
            found = await client.call_tool("recall", {"query": "philosophy"})
            assert not found.isError and "Explore philosophy" in found.content[0].text
            result = await client.call_tool(
                "upsert_source",
                {
                    "id": "course",
                    "kind": "video",
                    "title": "Lesson",
                    "body": "",
                    "domains": [],
                    "requires": [
                        {"concept": "idea", "target_mastery": 3, "evidence": "demo"}
                    ],
                },
            )
            assert not result.isError, result
            assert (tmp_path / "vault/concepts/idea.md").exists()
            assert (tmp_path / "test.db").exists()
            assert not (await client.call_tool("get_study_agenda", {})).isError
            # The browser host writes independently while the T3 client stays open.
            library = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
            try:
                activity = Activity(
                    library,
                    {
                        "kind": "video",
                        "url": "https://www.youtube.com/watch?v=Example1234",
                        "title": "Lecture",
                        "at": 83,
                    },
                )
                activity.record_question("Why here?", "Because of the previous step.")
                point = activity.return_point()
                activity.stop()
            finally:
                library.close()
            recent = await client.call_tool("recent_activities", {})
            assert not recent.isError
            assert "Example1234&t=83s" in recent.content[0].text
            assert "Why here?" in recent.content[0].text
            assert point["id"] in recent.content[0].text
            result = await client.call_tool(
                "update_question",
                {"ref": activity.ref, "question_id": point["id"], "action": "resolve"},
            )
            assert not result.isError
            assert json.loads(result.content[0].text)["return_point"] is None
            for kind, body in (
                ("discussion", "John Searle and the Chinese Room"),
                ("idea", "Make a puzzle game prototype"),
            ):
                created = await client.call_tool(
                    "capture_memory", {"kind": kind, "body": body}
                )
                assert not created.isError
            proposed = await client.call_tool(
                "suggest_experiment", {"context": "John Searle"}
            )
            assert not proposed.isError
            plan = json.loads(proposed.content[0].text)
            assert (
                plan["minutes"] == 10
                and len(plan["sources"]) == 2
                and "rulebook" in plan["experiment"]
            )
            rejected = await client.call_tool(
                "record_feedback",
                {"suggestion_id": plan["suggestion_id"], "action": "dismissed"},
            )
            assert not rejected.isError
            after = await client.call_tool(
                "suggest_experiment", {"context": "John Searle"}
            )
            assert not after.isError and "rulebook" not in repr(after.content)
            task = await client.call_tool(
                "capture_memory", {"kind": "task", "body": "Plan a playtest"}
            )
            ref = json.loads(task.content[0].text)["ref"]
            # Only explicit MCP arguments reach a task. A previous tool result,
            # plan or chat history cannot supply a desktop observation.
            assert (
                not {"exchange", "lesson_evidence", "events", "history"}
                & schemas["capture_memory"]["properties"].keys()
            )
            opened = await client.call_tool("read_memory", {"ref": ref})
            record = json.loads(opened.content[0].text)
            assert record["body"] == "Plan a playtest" and "lesson" not in record
            assert "rulebook" not in str(record)
            delayed = await client.call_tool(
                "revise_memory",
                {"action": "defer", "ref": ref, "until": "2020-01-01T00:00:00+00:00"},
            )
            assert not delayed.isError
            briefing = await client.call_tool("get_briefing", {})
            weekly = json.loads(briefing.content[0].text)["weekly"]
            assert weekly["ref"] == ref
            action = await client.call_tool(
                "weekly_action",
                {"suggestion_id": weekly["suggestion_id"], "action": "later"},
            )
            assert json.loads(action.content[0].text)["until"]

            # The desktop approves the excerpts. A new T3 lookup has only the
            # ordinary task reference and cannot see the rest of the exchange.
            library = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
            try:
                task = library.read_memory(ref)
                library.edit_lesson(
                    ref,
                    task["revision"],
                    "save",
                    exchange=Exchange(
                        "turn",
                        "2026-03-17T17:00:00Z",
                        "Like a relay. Whose turn? Private detail.",
                        "Each player passes the baton.",
                    ),
                    reasoning="Like a relay.",
                    question="Whose turn?",
                )
            finally:
                library.close()
            await client.call_tool("reindex_memories", {})
            read = await client.call_tool("read_memory", {"ref": ref})
            checkpoint = json.loads(read.content[0].text)["lesson"]
            assert checkpoint["source"] == ref
            assert [event["speaker"] for event in checkpoint["events"]] == ["learner"]
            assert checkpoint["learner_explanation"] == "Like a relay."
            assert checkpoint["open_question"] == "Whose turn?"
            assert not checkpoint["tutor_feedback"]
            assert "Private detail" not in repr(read.content)
            assert "baton" not in repr(read.content)

    asyncio.run(run())
