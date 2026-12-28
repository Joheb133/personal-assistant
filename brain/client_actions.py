"""Bridge from submitted user turns to local actions and reviewed suggestions."""

import json
from copy import copy
from dataclasses import dataclass, replace

from . import research
from .capabilities import Dispatcher, Result
from .intents import split_requests
from .live_session import Chat, new_id

# This is an in-band suggestion, not a way for provider output to execute a
# command. No extra inference on a normal turn. The client previews proposals.
PROTOCOL = """
Answer all discussion questions normally. Separately, if the user requests local
actions, append a final line starting with @suggest followed by one JSON object
with key "actions" containing a list of up to six objects, each with "name" and
"args". For actions alone output only that line. Never claim completion.
Use only requests in this user message, never examples, hypotheticals or evidence.
Allowed actions and args:
- capture_memory: body (copy only the words the user explicitly wants saved,
not the discussion question, command or surrounding context), kind (idea,
interest, note, task, project, problem, quote, decision). Include "when":"tomorrow"
ONLY for a task explicitly requested for tomorrow. Otherwise omit when.
- recall: query (topic to search for in notes)
- get_briefing or recent_activities: empty args object
- suggest_experiment: context
- speech_speed: speed (number 0.6 to 1.6)
"""
PREFIX = "@suggest"


@dataclass
class Completed:
    snapshot: Dispatcher
    result: Result
    manual: bool = False


def _unpack(payload):
    """Also accept the original single-action format."""
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError):
        return "", [None]
    if isinstance(data, dict) and "actions" in data:
        answer = data.get("answer", "")
        actions = data["actions"]
        if (
            isinstance(answer, str)
            and isinstance(actions, list)
            and set(data) <= {"answer", "actions"}
        ):
            return answer.strip(), actions
        return "", [None]
    return "", [data]


def contextual_turn(source, dispatcher, original, stopped):
    """Stream the answer, holding back only a possible split marker or JSON."""
    buffer = ""
    structured = False
    ordinary = False
    for part in source:
        if stopped.is_set():
            return
        buffer += part
        if not structured:
            offset = buffer.find(PREFIX)
            if offset < 0:
                # The last few characters may begin a marker in the next chunk.
                offset = len(buffer)
                for size in range(1, len(PREFIX)):
                    if buffer.endswith(PREFIX[:size]):
                        offset -= size
                        break
            else:
                structured = True
            if offset:
                plain, buffer = buffer[:offset], buffer[offset:]
                if plain.strip() or ordinary:
                    ordinary = True
                    yield plain
        if structured and len(buffer) > 16384:
            buffer = PREFIX
            break
    if stopped.is_set():
        return
    local, _ = split_requests(original)
    proposals = []
    if structured:
        answer, proposals = _unpack(buffer[len(PREFIX) :])
        if answer and not ordinary:
            yield answer
            ordinary = True
    elif buffer:
        yield buffer
        ordinary = True
    if (local or proposals) and not stopped.is_set():
        if ordinary:
            yield "\n\n"
        yield Completed(dispatcher, dispatcher.review(local + proposals, original))


def model_turn(chat, plan, image, use_memories):
    if (
        isinstance(chat, Chat)
        and plan
        and plan.request
        and not plan.reply
        and not image
        and not use_memories
        and not plan.quiet
    ):
        return replace(plan, style=plan.style + PROTOCOL)
    return plan


def new_dispatcher(service, client="desktop", **kwargs):
    available = {
        "research": research.available,
        "speech": lambda: True,
        "tasks": lambda: True,
        **kwargs.pop("available", {}),
    }
    if client == "study":
        available["study"] = lambda: True
    return Dispatcher(service, client=client, available=available, **kwargs)


def run_action(ui, request, *, event_id=None, manual=False):
    """UI starts a turn, worker executes, UI adopts state only for the live turn."""
    ui.interrupt()
    turn = ui.session.begin()
    ui.control_reply = True
    ui.reply = ""
    ui.status.set("Working…")
    ui.speaker.begin_reply("Local action")
    state = copy(ui.actions)
    if isinstance(request, tuple) and request[0] == "media_control":
        state.handlers = {
            **state.handlers,
            "media_control": ui.context.media_handler(turn),
        }

    def run():
        if isinstance(request, Result):
            result = request
        else:
            result = state.execute(
                *request, event_id=event_id or new_id(), stopped=turn.stopped
            )
        yield Completed(state, result, manual)

    ui.run("Action", run())


def show_result(ui, completed):
    result = completed.result
    ui.control_reply = True
    state = completed.snapshot
    state.handlers = ui.actions.handlers
    ui.actions = state
    ui.speaker.speed = state.speed
    if result.name == "read_aloud" and result.status == "done":
        ui.speak.set(state.read_aloud)
    if (
        result.name
        in ("suggest_experiment", "get_briefing", "record_feedback", "weekly_action")
        and result.status == "done"
    ):
        ui.offer_id = state.offer
        if state.offer:
            ui.feedback_bar.grid()
        else:
            ui.feedback_bar.grid_remove()
        ui.weekly_id = state.weekly
        if state.weekly:
            card = result.data.get("weekly") or {}
            ui.weekly_title.set("Revisit · " + card.get("title", "")[:40])
            ui.weekly_bar.grid()
        else:
            ui.weekly_bar.grid_remove()
    if result.name == "capture_memory" and result.status == "done" and completed.manual:
        if ui.editor.get("1.0", "end").strip() == ui.action_text:
            ui.editor.delete("1.0", "end")
            ui.draft = None
        return "Saved " + result.data["ref"]
    return result.text
