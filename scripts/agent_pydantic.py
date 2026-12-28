"""Optional, isolated Pydantic AI Slim 2.84.0 comparison for the v4 pilot.

Pydantic AI schedules the model and serial tool steps. The application owns the
actual model connection, stream validation, replay, permissions and effects.
FunctionModel has no provider credentials, MCP server or exported traces.
"""

import asyncio
import os
from contextlib import contextmanager

from pydantic_ai import Agent, RunContext, Tool, models
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import FunctionModel
from pydantic_ai.usage import UsageLimits

from brain.agent_types import Call, PilotError


@contextmanager
def _offline():
    # 2.84 can schedule a version check independently of model instrumentation.
    # This optional comparator runs serially in its own disposable process.
    flags = ("PYDANTIC_AI_NO_BANNER", "PYDANTIC_AI_NO_VERSION_CHECK")
    missing = [key for key in flags if key not in os.environ]
    try:
        for key in missing:
            os.environ[key] = "1"
        with models.override_allow_model_requests(False):
            yield
    finally:
        for key in missing:
            os.environ.pop(key, None)


def drive(turn) -> None:
    def respond(_messages, _info):
        # The provider may run its own async loop. FunctionModel schedules this
        # synchronous function in a worker. Keep the stream on the application side.
        reply = turn.next_reply()
        if reply.calls:
            # Jarvis already retained any explanatory text in this response.
            # A simultaneous TextPart could let the framework terminate early.
            return ModelResponse(
                parts=[
                    ToolCallPart(call.name, call.arguments, call.call_id)
                    for call in reply.calls
                ]
            )
        return ModelResponse(parts=[TextPart(reply.text)])

    async def dispatch(context: RunContext, /, **arguments):
        # from_schema does not validate at execution. The same application
        # dispatcher must validate identity, arguments and consent in both runs.
        if not context.tool_call_id or not context.tool_name:
            raise PilotError("invalid_call")
        return turn.execute(Call(context.tool_call_id, context.tool_name, arguments))

    tools = [
        Tool.from_schema(
            dispatch,
            name=tool["name"],
            description=tool["description"],
            json_schema=tool["parameters"],
            takes_ctx=True,
            sequential=True,
        )
        for tool in turn.tools
    ]
    agent = Agent(FunctionModel(respond), name="jarvis_pilot", tools=tools, retries=0)
    agent.instrument = False
    try:
        # The isolated comparator is serial. Prevent accidental SDK calls and
        # restore the previous framework setting before returning.
        with _offline(), asyncio.Runner() as runner:
            runner.run(
                agent.run(
                    turn.prompt,
                    usage_limits=UsageLimits(request_limit=4, tool_calls_limit=6),
                    infer_name=False,
                )
            )
    except PilotError:
        raise
    except UsageLimitExceeded:
        raise PilotError("framework_limit") from None
    except Exception:  # noqa: BLE001 - never expose model or tool payloads in diagnostics
        raise PilotError("framework_failure") from None
