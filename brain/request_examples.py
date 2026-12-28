"""Size inventory examples with the same prompt builders and encoders as dispatch.

Use only current session state. New excerpts, frames, archive reads and optional
retrieval belong to a real submission. Their final sizes are checked again there.
"""

from dataclasses import replace

from . import coordinator, detour
from .conversation import Conversation
from .inventory import CONTROLS
from .live_session import (
    LOCAL_TEXT_MODEL,
    LOCAL_VISION_MODEL,
    LocalChat,
    screen_prompt,
    with_related_notes,
)
from .study_practice import practice_request
from .suggestions import TextTurn

DISCUSSION = next(spec for spec in CONTROLS if spec.name == "discuss")
# Both clients supply JPEG. Only the envelope (including image metadata) counts
# against the text limit. A type marker suffices without capturing any pixels.
JPEG = b"\xff\xd8"


def _settings(ui):
    # Never consume a clarification or load preferences for a hypothetical turn.
    conversation = getattr(ui, "conversation", None)
    if not conversation:
        return Conversation()
    return replace(conversation, service=None, session=dict(conversation.session))


def _playback(ui):
    coord = getattr(ui, "coordinator", None)
    return (
        coord.context(ui.speaker) if isinstance(coord, coordinator.Coordinator) else ""
    )


def _task(ui, chat, spec, history):
    kind, query = coordinator.command(spec.example)
    if kind == "pair":
        for model, plan in coordinator.paired_plans(chat, query):
            model.prepare_turn(query, (), None, plan)
        return
    if kind == "review":
        kind = "research"
    plan = coordinator.task_plan(kind, query, _settings(ui))
    side = kind == "side"
    if side and chat.cloud:
        chat = chat.for_turn(plan.request, side=True)
    prompt = coordinator.task_prompt(kind, plan, _playback(ui) if side else "")
    chat.prepare_turn(prompt, history if side else (), None, plan)


def lesson_mode(host):
    """Use the mode selected for this question without changing the saved lesson."""
    return host.selected_mode or host.activity.mode


def _lesson(host, chat, spec):
    activity = host.activity
    settings = _settings(host)
    if spec.name == "guided_practice":
        # No vault search for help. Size the first request with a sample topic.
        point = activity.return_point()
        prompt, plan = practice_request(
            {
                "Topic": "Unit rates",
                "Current mastery": "1/5",
                "Saved question": point["question"],
                "Location": point["location"],
            }
        )
        chat.prepare_turn(prompt, (), None, plan)
        return
    if spec.name == "practice":
        prompt, plan = host.practice_request(activity.return_point(), settings)
        chat.prepare_turn(prompt, (), None, plan)
        return
    if spec.name == "develop":
        prompt, plan = host.experiment_request(settings)
        chat.prepare_turn(prompt, (), None, plan)
        return
    visual = "vision" in spec.needs
    image = JPEG if visual else None
    if visual and not host.cloud:
        chat = LocalChat(LOCAL_VISION_MODEL, budget=host.budget)
    question = DISCUSSION.example if spec.manual else spec.example
    mode = lesson_mode(host)
    plan = host.lesson_plan(settings, question, mode, visual)
    if spec.name == "detour":
        mode = "teach"
    if host.cloud and not visual and mode == "follow":
        chat = chat.for_turn(plan.request)
    evidence = activity.evidence()
    context = ""
    if mode == "teach":
        context = detour.context(activity, questions=plan.checks, preview=plan.request)
    if context and not (image or evidence):
        prompt = detour.without_excerpt(context, plan.request)
    else:
        prompt = activity.lesson_prompt(
            plan.request,
            evidence,
            questions=plan.checks,
            mode=mode,
            frame_at=activity.position if visual else None,
        )
        if context:
            prompt = context + "\n" + prompt
    hint = (
        _playback(host) or host.next_context or host.speaker.resume_hint(plan.request)
    )
    chat.prepare_turn(hint + prompt, tuple(activity.turns), image, plan)


def prepare_example(ui, study, spec):
    """Return the desktop discussion for suggestion sizing, check all other routes here."""
    if study:
        chat = ui.cloud or LocalChat(LOCAL_TEXT_MODEL, budget=ui.budget)
        history = tuple(ui.activity.turns)
    else:
        chat = ui.text_chat or ui.chat
        history = tuple(getattr(getattr(ui, "session", None), "history", ()))
    if spec.name == "preload":
        chat.prepare_preload()
    elif spec.name in ("side", "think", "research", "pair"):
        _task(ui, chat, spec, history)
    elif study:
        _lesson(ui, chat, spec)
    elif spec.name == "screen_review":
        ui.chat.prepare_turn(screen_prompt(spec.example), (), JPEG, None)
    else:
        plan = _settings(ui).plan(DISCUSSION.example, adaptive=ui.cloud)
        playback = _playback(ui)
        if spec.name == "related_notes":
            # Include the citation and untrusted-evidence instructions without
            # performing a note search for help.
            prompt = with_related_notes(
                playback + plan.request, [{"source": "x", "text": "x"}]
            )
            chat.prepare_turn(prompt, history, None, plan)
        else:
            if ui.cloud:
                chat = chat.for_turn(plan.request)
            return TextTurn(chat, plan, history, playback)
