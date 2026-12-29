"""Bridge from submitted user turns to local actions and reviewed suggestions."""

import json
from copy import copy
from dataclasses import dataclass

from . import research
from .availability import session_checks
from .capabilities import Dispatcher, Result
from .guide import display as display_help
from .intents import split_requests
from .live_session import Chat, new_id
from .suggestions import (
    PROTOCOL,  # noqa: F401 - existing client import
    TextTurn,
    with_suggestions,
)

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


def contextual_turn(source, dispatcher, original, stopped, *, suggestions=True):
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
            # Breaking would signal a completed tutor answer to the client.
            raise ValueError("The model's action preview was too long. Try again.")
    if stopped.is_set():
        return
    if dispatcher is None:
        # A read-only answer has no local requests or allowed proposals.
        if not structured and buffer:
            yield buffer
        return
    local, _ = split_requests(original)
    proposals = []
    if structured:
        answer, proposals = _unpack(buffer[len(PREFIX) :])
        if not suggestions:
            proposals = []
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


def reviewable(chat, plan, image, use_memories):
    return (
        isinstance(chat, Chat)
        and plan
        and plan.request
        and not plan.reply
        and not image
        and not use_memories
        and not plan.quiet
    )


def model_turn(chat, plan, image, use_memories, dispatcher, *, history=(), playback=""):
    if reviewable(chat, plan, image, use_memories):
        turn = TextTurn(chat, plan, history, playback)
        return with_suggestions(plan, dispatcher.catalogue(turn=turn))
    return plan


def new_dispatcher(service, client="desktop", *, session=None, **kwargs):
    available = {
        "research": research.available,
        **(session_checks(session, client) if session is not None else {}),
        **kwargs.pop("available", {}),
    }
    return Dispatcher(service, client=client, available=available, **kwargs)


def run_action(ui, request, *, event_id=None, manual=False, lookup=None):
    """UI starts a turn, worker executes, UI adopts state only for the live turn."""
    ui.interrupt()
    turn = ui.session.begin()
    ui.control_reply = True
    ui.reply = ""
    ui.status.set("Working…")
    ui.speaker.begin_reply("Athena guide" if lookup else "Local action")
    state = copy(ui.actions)
    # prepare() can synchronously create a multi-action preview. It becomes
    # eligible for an answer only once the UI adopts the displayed result.
    ui.actions.pending = ui.actions.players = None
    if lookup:
        ui.status.set("Checking Athena’s guide · up to two model requests")
        ui.run("Guide", lookup.stream(turn.stopped))
        return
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
    if (
        state.pending or state.players
    ) and state.review_scope is not ui.actions.review_scope:
        return "That request was replaced. Ask again for a new review."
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
    return display_help(result, ui)
