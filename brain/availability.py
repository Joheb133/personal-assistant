"""Short-lived discovery for the desktop and Study Along, never an authority grant."""

from . import detour
from .inventory import ACTIONS, INVENTORY, choices
from .live_session import LOCAL_TEXT_MODEL, LOCAL_VISION_MODEL
from .operations import Capability
from .provider_budget import ProviderBudget
from .request_examples import DISCUSSION, lesson_mode, prepare_example

# Give one useful next step. A failed check must not expose adapter diagnostics.
STEPS = {
    "vault": "open a session with a personal library",
    "focus": "find or save a note first",
    "writable": "find or save a personal note first",
    "learning": "find or save a personal interest, question, resource or task first",
    "offer": "request an experiment first",
    "weekly": "request a briefing with a weekly card first",
    "media_control": "use a Windows desktop session with media controls enabled",
    "screen": "use a Windows desktop session with window capture enabled",
    "audio_clip": "invite a window with isolated audio first",
    "speech": "set up local speech output",
    "voice_input": "set up a local microphone",
    "mic": "choose a listening mode to turn on the microphone",
    "reply": "wait for a reply to replay",
    "account": "reopen this session with a signed-in plan in Assistant Models",
    "model": "choose a discussion model in Assistant Models",
    "request": "check this session’s model limits",
    "discussion_input": "check the model input limit or use less context",
    "two_requests": "allow room for two model requests in this session",
    "local": "use a local discussion session",
    "plan": "open a session with a ChatGPT plan",
    "settings": "open the desktop outside practice mode",
    "vision": "choose a model that supports images",
    "pair": "choose a second plan model in Assistant Models",
    "side_model": "reopen this session with the current quick model selection",
    "research": "use a session that permits online lookups",
    "idle": "finish or cancel the current background task",
    "side_open": "ask a side question first",
    "answering": "ask during an answer",
    "work": "start a background task first",
    "result": "wait for a completed background answer",
    "invitation": "open a new invitation before choosing Follow along",
    "study": "choose Follow along on the source first",
    "marks": "bookmark a place first",
    "video": "open Study Along on a video",
    "pin": "start a teaching detour on this source first",
    "current_detour": "the lesson changed. Choose End here to clear the old detour first",
    "lesson_question": "choose Follow or use End here to clear the old detour",
    "returnable_detour": "return to the article heading manually, then choose End here",
    "point": "open a question on this source first",
    "questions_on": "turn questions on to practise with feedback",
    "unchanged": "ask a question on the current revision first",
    "lesson_offer": "find a lesson experiment first",
    "handoff": "finish a new lesson question first",
    "exchange": "open Take this to T3 first",
}


def session_checks(ui, client):
    """Use client state only. No Tk calls on workers or probing devices, notes or networks."""
    study = client == "study"
    cloud = ui.cloud if study else ui.chat if ui.cloud else None
    checks = {
        "speech": lambda: not ui.speaker.closed.is_set(),
        "voice_input": lambda: ui.listener is not None,
        "mic": lambda: ui.mic_mode in ("wake", "chat", "conversation"),
        "wake": lambda: ui.mic_mode in ("wake", "conversation"),
        "wake_phrase": lambda: ui.listener.wake_phrase,
        "reply": lambda: bool(ui.speaker.reply and ui.speaker.reply.pieces),
        "idle": lambda: not ui.coordinator.work or ui.coordinator.work.finished,
        "work": lambda: bool(ui.coordinator.work),
        "side_open": lambda: bool(ui.coordinator.side),
        "answering": lambda: ui.coordinator.active(ui.speaker, ui.actions.read_aloud),
        "result": lambda: bool(ui.coordinator.work and ui.coordinator.work.answer),
        "local": lambda: not cloud,
        "plan": lambda: bool(cloud),
    }
    budget = getattr(ui if study else ui.text_chat or ui.chat, "budget", None)
    if isinstance(budget, ProviderBudget):
        checks["remaining"] = lambda: budget.remaining
        checks["prepare_example"] = lambda spec: prepare_example(ui, study, spec)
    if cloud:
        # A session is bound to the original selection. A different signed-in
        # model is not a substitute. Token refresh remains at the send boundary.
        def plan_models():
            primary, quick = cloud.store.selected_models(cloud.client)
            pair = bool(quick and quick != primary and quick == cloud.quick)
            return {
                "account": bool(primary and primary == cloud.model),
                "pair": pair,
                # The short definition example routes to the session's quick
                # selection when configured, even if it has since been removed.
                "side_model": not cloud.quick or pair,
            }

        checks["plan_models"] = plan_models
    if study:
        checks.update(
            invitation=lambda: ui.activity is None,
            study=lambda: bool(ui.activity and ui.activity.active),
            video=lambda: bool(ui.activity and ui.activity.kind == "video"),
            marks=lambda: bool(ui.activity.jump_targets()),
            pin=lambda: bool(ui.activity.state.get("detour")),
            current_detour=lambda: detour.can_begin(ui.activity),
            lesson_question=lambda: (
                lesson_mode(ui) != "teach" or detour.can_begin(ui.activity)
            ),
            returnable_detour=lambda: bool(
                (detour.info(ui.activity) or {}).get("available")
            ),
            point=lambda: bool(ui.activity.return_point()),
            questions_on=lambda: (
                ui.conversation.defaults | ui.conversation.session
            ).get("questions", True),
            unchanged=lambda: not ui.activity.return_point()["revised"],
            lesson_offer=lambda: bool(ui.offer),
            exchange=lambda: bool(ui.exchange.code),
            handoff=lambda: bool(
                not ui.exchange.code
                and ui.activity.state["questions"]
                and not ui.activity.state["questions"][-1].get("second_opinion")
            ),
            model=lambda: bool(cloud) or _study_model(ui, LOCAL_TEXT_MODEL),
            vision=lambda: (
                _accepts_images(cloud)
                if cloud
                else _study_model(ui, LOCAL_VISION_MODEL)
            ),
        )
    else:
        checks.update(
            model=lambda: bool(ui.text_chat or ui.chat),
            vision=lambda: _accepts_images(ui.chat),
            settings=lambda: not ui.practice,
            audio_clip=lambda: ui.context.replay.has_audio(ui.session.window),
        )
    return checks


def _accepts_images(chat):
    return getattr(chat, "supports_images", False) is True


def _study_model(ui, model):
    # The host starts its portable worker lazily. Before that, check only the
    # bundled model's manifest location, without opening it or loading weights.
    from .desktop import PORTABLE

    if ui.models is not None:
        return model in ui.models
    name, tag = model.split(":")
    library = PORTABLE / "models" / "manifests" / "registry.ollama.ai" / "library"
    return (PORTABLE / "ollama.exe").is_file() and (library / name / tag).is_file()


class Availability:
    """Evaluate each signal at most once per projection. Never cache across turns."""

    def __init__(self, dispatcher):
        self.session = dispatcher
        self.checked = {}
        self.plan = None
        self.remaining = None
        self.example_turn = None

    def check(self, key):
        if key not in self.checked:
            try:
                enabled = self._enabled(key)
            except Exception:  # noqa: BLE001 - unrelated local controls must survive adapter failures
                enabled = False
            self.checked[key] = (
                ""
                if enabled
                else STEPS.get(key, "enable this operation for this session")
            )
        return self.checked[key]

    def _enabled(self, key):
        d = self.session
        if key in ("screen", "media_control") and not callable(d.handlers.get(key)):
            return False
        # A supplied adapter can narrow availability, never supply a missing
        # target, approval or offer on the user's behalf.
        if key == "focus":
            return bool(d.focus)
        if key in ("writable", "learning"):
            return bool(
                d.focus
                and d.focus["ref"].startswith("personal:")
                and (
                    key == "writable"
                    or d.focus["kind"] in ("question", "interest", "resource", "task")
                )
            )
        if key == "offer":
            return bool(d.offer)
        if key == "weekly":
            return bool(d.weekly)
        if key in d.available:
            return d.available[key]()
        if key == "lesson_question":
            return d.client == "desktop"
        if key == "vault":
            return d.service is not None
        if key == "discussion_input":
            if "prepare_example" not in d.available:
                return True
            self.example_turn = d.available["prepare_example"](DISCUSSION)
            return self.example_turn is None or self.example_turn.fits()
        if key in ("request", "two_requests"):
            if "remaining" not in d.available:
                return True
            if self.remaining is None:
                self.remaining = d.available["remaining"]()
            return self.remaining >= (2 if key == "two_requests" else 1)
        if key in ("account", "pair", "side_model") and "plan_models" in d.available:
            if self.plan is None:
                self.plan = d.available["plan_models"]()
            return self.plan[key]
        return key in (
            "screen",
            "media_control",
            "speech",
            "account",
            "side_model",
            "idle",
        )

    def model_reason(self, route):
        return self.check("account") or self.check(route) or self.check("request")

    def reason(self, spec: Capability):
        d = self.session
        if d.client not in spec.clients:
            return (
                "use the Windows desktop"
                if spec.clients == ("desktop",)
                else "use a supported client"
            )
        if (
            d.client == "study"
            and "study" in d.available
            and "invitation" not in spec.needs
            and (reason := self.check("study"))
        ):
            return reason
        for key in spec.needs:
            reason = (
                self.model_reason(key)
                if key in ("model", "vision")
                else self.check(key)
            )
            if reason:
                if key == "marks" and self.check("video"):
                    return "bookmark an article heading with a section ID first"
                return reason
        if (
            "prepare_example" in d.available
            and "discussion_input" not in spec.needs
            and ("model" in spec.needs or "vision" in spec.needs)
        ):
            try:
                d.available["prepare_example"](spec)
            except Exception:  # noqa: BLE001 - keep unrelated local actions usable
                return STEPS["discussion_input"]
        if spec.name in d.available:
            return self.check(spec.name)
        return ""

    def project(self, *, proposals_only=False, turn=None):
        d = self.session
        if d.client not in ("desktop", "study"):
            return
        review = d.client == "desktop" and not self.model_reason("model")
        if review and turn is None:
            review = not self.check("discussion_input")
            turn = self.example_turn
        source = (op for op in ACTIONS if op.proposal) if proposals_only else INVENTORY
        options = list(choices(d.client, self.reason, full=True, source=source))
        if review and turn is not None:
            catalogue = tuple(
                spec for spec, reason in options if spec.proposal and not reason
            )
            if (
                getattr(turn.chat, "primary", None)
                and "plan_models" in d.available
                and self.check("pair")
            ):
                review = False
            else:
                review = bool(catalogue) and turn.fits(catalogue)
        for spec, reason in options:
            eligible = bool(review and spec.proposal and not reason)
            if eligible or not proposals_only:
                yield spec, reason, eligible
