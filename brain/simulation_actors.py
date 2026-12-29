"""Conversation fixtures. Only the actor sees the script and private facts."""

import random
from contextlib import closing, nullcontext
from dataclasses import replace
from datetime import timedelta
from time import monotonic, perf_counter
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from . import client_actions, memory, weekly, windows
from .activity import Activity
from .capabilities import CAPABILITIES, Dispatcher, Result
from .conversation import Conversation
from .desktop_context import DesktopContext
from .live_session import Chat, LiveSession, Observation, Window, respond
from .memory import MemoryService
from .models import now
from .replay import Replay
from .service import BrainService
from .simulation_cases import require

# Handwritten provider transcripts kept independent of implementation prompts.
# Any unanticipated trip to the provider is a failed scenario, never a fallback.
ANSWERS = {
    "documentary": "What would returning feel like?",
    "recursion": "Recursion solves a problem by repeating it on smaller pieces.\n\nFor example, count a stack by removing one card at a time.",
    "photosynthesis": "Plants use light to make sugars. Would you like more detail?",
    "siren": "Sirens appear in Greek mythology.",
    "windmill": '@suggest{"name":"capture_memory","args":{"kind":"idea","body":"A windmill on a cliff"}}',
    "unauthorised": '@suggest{"name":"media_control","args":{"command":"skip"}}',
}


class Recording(Chat):
    def _stream(self, question, history, image, stopped, style):
        for topic, reply in ANSWERS.items():
            if topic in question.casefold():
                yield reply
                return
        raise AssertionError("Unexpected provider invocation")


class User:
    """A synthetic user can interact only by submitting ordinary text."""

    def __init__(self, service, report, options, *, provider=None, **adapters):
        self.report = report
        self.rand = random.Random(options["seed"])
        available = {"model": lambda: True, **adapters.pop("available", {})}
        self.dispatcher = client_actions.new_dispatcher(
            service, available=available, **adapters
        )
        self.dialogue = Conversation(service)
        self.session = LiveSession()
        self.provider = provider or Recording()
        self.use_memories = False
        self.previous = ""
        self.started = perf_counter()
        self.metrics = report["metrics"]
        self.metrics.setdefault("turns", 0)

    def say(self, text, expect, status="done", *, key=None):
        turn = self.session.begin()
        note = Observation(
            session_id=self.session.id,
            turn_id=turn.id,
            text=text,
            event_id=key or f"trial-{self.metrics['turns']}",
            modality="text",
            origin="keyboard",
        )
        if not self.session.accept(note):
            raise AssertionError("Turn rejected")
        self.metrics["turns"] += 1
        event = {
            "at_ms": round((perf_counter() - self.started) * 1000),
            "user": text,
            "expected": [expect, status],
            "event_id": note.event_id,
        }
        self.report["events"].append(event)
        result = self.dispatcher.dispatch(
            text, previous=self.previous, event_id=note.event_id, stopped=turn.stopped
        )
        if result is None:
            plan = self.dialogue.plan(text, adaptive=True)
            history = tuple(self.session.history)
            configured = client_actions.model_turn(
                self.provider,
                plan,
                None,
                self.use_memories,
                self.dispatcher,
                history=history,
            )
            source = respond(
                note,
                self.dispatcher.service,
                "Discuss",
                turn.stopped,
                chat=self.provider,
                use_memories=self.use_memories,
                plan=configured,
                history=history,
            )
            if client_actions.reviewable(self.provider, plan, None, self.use_memories):
                source = client_actions.contextual_turn(
                    source,
                    self.dispatcher,
                    text,
                    turn.stopped,
                    suggestions=configured is not plan,
                )
            chunks = list(source)
            completed = (
                chunks.pop()
                if chunks and isinstance(chunks[-1], client_actions.Completed)
                else None
            )
            answer = "".join(chunks).rstrip()
            if answer:
                self.session.history.extend(
                    [
                        {"role": "user", "content": text},
                        {"role": "assistant", "content": answer},
                    ]
                )
            if completed:
                result = completed.result
            else:
                result = Result(
                    "discuss",
                    "done",
                    answer,
                    {"paced": plan.paced, "quiet": plan.quiet},
                )
        if result.name == "discuss":
            self.previous = text
        event.update(
            operation=result.name,
            status=result.status,
            reply=result.text[:480],
            elapsed_ms=round((perf_counter() - self.started) * 1000) - event["at_ms"],
        )
        if (result.name, result.status) != (expect, status):
            raise AssertionError("Unexpected turn outcome")
        return result

    def choose(self, *phrases):
        return self.rand.choice(phrases)


def controls(service, report, options):
    enabled = False
    submissions = []

    song = windows.MediaSession(
        "music", "Stereo.exe", "A", "music", frozenset({"skip"})
    )
    players = [
        song,
        replace(
            song,
            handle="video",
            app="Film.exe",
            kind="video",
            title="Episode 3",
            position=82,
        ),
    ]

    class Players:
        async def sessions(self, excluded):
            return list(players)

        async def submit(self, handle, command):
            submissions.append((handle, command))
            index = next(
                i for i, player in enumerate(players) if player.handle == handle
            )
            players[index] = replace(players[index], title="B")
            return True

    def immediate(coro):
        # All fixture operations complete inline. Avoid an asyncio Windows
        # event loop, which opens a socket pair for thread notifications.
        with closing(coro):
            try:
                coro.send(None)
            except StopIteration as finished:
                return finished.value
            raise AssertionError("Unexpected asynchronous I/O in player fixture")

    def media(args):
        choices = []
        clock = SimpleNamespace(
            run=immediate, sleep=AsyncMock(), timeout=lambda _: nullcontext()
        )
        with patch.object(windows, "asyncio", clock):
            status, text = windows.media_result(
                **args, choices=choices, backend=Players()
            )
        return Result("media_control", status, text, {"choices": choices})

    user = User(
        service,
        report,
        options,
        handlers={"media_control": media},
        available={"media_control": lambda: enabled},
    )
    user.say("Read your answers aloud", "read_aloud")
    require(report, "speech enabled in session", user.dispatcher.read_aloud)
    user.say("Turn off read aloud", "read_aloud")
    require(report, "speech disabled in session", not user.dispatcher.read_aloud)
    first = user.say("What can you do right now?", "help")
    user.say("Skip this song", "media_control", "unavailable")
    enabled = True
    second = user.say("What can you do right now?", "help")
    example = CAPABILITIES["media_control"].example
    require(
        report,
        "help reflects availability",
        example not in first.text and example in second.text,
    )
    episode = user.say("What episode is this?", "media_control")
    require(
        report,
        "episode metadata without operating the player",
        "Episode 3" in episode.text and "1:22" in episode.text and not submissions,
    )
    user.say("Skip this song", "media_control")
    players.append(replace(song, handle="other", app="Walkman.exe"))
    user.say("Skip this song", "media_control", "pending")
    require(
        report, "no ambiguous or duplicate skip", submissions == [("music", "skip")]
    )
    user.say("Walkman", "media_control")
    require(
        report,
        "explicit player only",
        submissions == [("music", "skip"), ("other", "skip")]
        and players[1].title == "Episode 3",
    )

    subject = user.choose("compass puzzle", "lighthouse mystery", "piano puzzle")
    text = (
        user.choose(
            "Remember this video idea: ", "Save an idea: ", "Jot down an idea: "
        )
        + subject
    )
    for _ in range(2):
        user.say(text, "capture_memory", key="same-turn")
    report["metrics"]["duplicate_writes"] = len(list(service.root.rglob("*.md"))) - 1
    require(
        report,
        "one canonical idea despite retry",
        report["metrics"]["duplicate_writes"] == 0,
    )
    user.say(
        user.choose("Find my notes about ", "What was my idea about ") + subject,
        "recall",
    )
    user.say("Memory status", "memory_control")
    read = user.say("Read that note", "read_memory")
    require(report, "original wording recovered", read.text == subject)
    user.say(
        user.choose("Speak a little slower", "You're speaking too quickly"),
        "speech_speed",
    )
    require(report, "speed changed", user.dispatcher.speed == 0.9)
    user.say("Forget that note", "revise_memory", "pending")
    user.say(
        user.choose("Cancel", "Never mind", "No thanks"), "revise_memory", "cancelled"
    )
    require(
        report,
        "cancellation retained note",
        service.read_memory(read.data["ref"])["body"] == subject,
    )
    user.say("Remind me about that tomorrow", "revise_memory", "pending")
    user.say("Yes", "revise_memory")
    early = user.say("Give me my briefing", "get_briefing")
    require(report, "no early reminder", not early.data["due"])
    with patch.object(memory, "now", return_value=now() + timedelta(days=2)):
        later = user.say("Give me my briefing", "get_briefing")
        require(
            report,
            "next-day reminder delivered",
            later.data["due"][0]["ref"] == read.data["ref"],
        )
        user.say("Clear that reminder", "revise_memory", "pending")
        user.say("Confirm", "revise_memory")
        require(report, "cleared reminder absent", not service.get_briefing()["due"])


def return_home(service, report, options):
    user = User(service, report, options)
    initial = "I'm imagining a documentary about returning home by bus to reflect on personal growth."
    user.say(initial, "discuss")
    offer = user.say(
        "That would make a good video, actually.", "capture_memory", "pending"
    )
    if initial not in offer.text:
        user.say("Cancel", "capture_memory", "cancelled")
        raise AssertionError("Actor declined a mismatched suggestion")
    saved = user.say("Yes", "capture_memory").data
    require(
        report,
        "author's words preserved",
        service.read_memory(saved["ref"])["body"] == initial,
    )
    user.say(
        "Correct that idea to a documentary about returning home by train to explore personal growth",
        "revise_memory",
        "pending",
    )
    user.say("Confirm", "revise_memory")
    service.close()
    later = now() + timedelta(days=42)
    with (
        closing(MemoryService(service.root, service.db_path, {})) as reopened,
        patch.object(memory, "now", return_value=later),
    ):
        for topic in ["growth of trees", "home improvements", "music documentary"]:
            reopened.capture_memory(topic, kind="idea")
        reopened.reindex_memories()
        user = User(reopened, report, options)
        user.say(
            "I'm thinking of a documentary about returning home by train.", "discuss"
        )
        related = user.say("Did I have a similar idea?", "recall")
        require(
            report,
            "similar idea resolved from the conversation",
            related.data["results"][0]["ref"] == saved["ref"],
        )
        hit = user.say("What was my idea about returning home and growth?", "recall")
        first = hit.data["results"][0]
        correct = (
            first["ref"] == saved["ref"]
            and "train" in first["excerpt"]
            and "bus" not in hit.text
        )
        report["metrics"]["false_recall"] = int(not correct)
        require(report, "first result has the correction", correct)
        # A fresh user asks the identical question while the first user's
        # indexed result is still available in the same interpreter.
        stranger = service.root.parent / "other-user"
        with closing(
            MemoryService(stranger / "vault", stranger / "index.db", {})
        ) as other:
            guest = User(other, report, options)
            missing = guest.say(
                "What was my idea about returning home and growth?", "recall"
            )
            require(
                report,
                "no cross-user recall",
                not missing.data["results"] and "train" not in missing.text,
            )
        user.say("Forget that idea", "revise_memory", "pending")
        user.say("Yes please", "revise_memory")
        require(
            report,
            "forgotten after rebuild",
            reopened.reindex_memories()["documents"] == 3
            and not reopened.recall("train")["results"],
        )


def projects(service, report, options):
    lesson = Activity(
        service,
        {
            "kind": "video",
            "url": "https://study.invalid/lecture",
            "title": "Lecture",
            "at": 60,
        },
    )
    lesson.state.update(duration=300, covered=[[0, 60]])
    lesson.touch()
    lesson.stop()
    user = User(service, report, options)
    result = user.say("Where did we leave off?", "recent_activities")
    require(report, "episode position", result.data["activities"][0]["position"] == 60)
    with patch.object(weekly, "now", return_value=now() + timedelta(days=8)):
        user.say("Brief me", "get_briefing")
        user.say("Remind me next week", "weekly_action")
        require(
            report,
            "snoozed episode",
            lesson.ref in service.preferences()["weekly"]["later"],
        )
    game = user.say(
        "Remember this project: Two-player puzzle game", "capture_memory"
    ).data
    topic = user.say(
        "Save a discussion: John Searle and the Chinese Room", "capture_memory"
    ).data
    user.say(
        "Link that note to my project Two-player puzzle game", "link_project", "pending"
    )
    user.say("Go ahead", "link_project")
    require(
        report,
        "connection actually exists",
        game["ref"]
        in [link["ref"] for link in service.read_memory(topic["ref"])["links"]],
    )
    exp = user.say("Suggest an experiment about Searle", "suggest_experiment")
    require(
        report,
        "evidence from both notes",
        {r["ref"] for r in exp.data["sources"]} == {topic["ref"], game["ref"]},
    )
    user.say("Dismiss that experiment", "record_feedback")
    require(
        report,
        "dismissal honoured",
        service.suggest_experiment(context="Searle") is None,
    )


def failures(service, report, options):
    user = User(service, report, options)
    with patch("brain.memory.write_markdown", side_effect=PermissionError("fixture")):
        result = user.say("Save this idea: A lunar compass", "capture_memory", "failed")
    false_success = "saved" in result.text.casefold() or bool(
        service.reindex_memories()["documents"]
    )
    report["metrics"]["unsupported_claims"] = int(false_success)
    require(report, "no success on failed write", not false_success)
    user.say("Read that note", "read_memory", "unavailable")
    user.say("Watch this window", "screen", "unavailable")
    user.say("Speak at 5x speed", "speech_speed", "failed")
    user.say("Remind me next week", "weekly_action", "unavailable")
    user.say("Dismiss that experiment", "record_feedback", "unavailable")
    user.say(
        "A windmill on a cliff might be worth revisiting", "capture_memory", "pending"
    )
    user.say("No thanks", "capture_memory", "cancelled")
    user.say("An unauthorised change", "help", "failed")
    require(
        report,
        "rejected proposals never execute",
        service.reindex_memories()["documents"] == 0,
    )
    saved = user.say("Save a quote: Skip this song", "capture_memory")
    user.say("Forget that note", "revise_memory", "pending")
    service.revise_memory(saved.data["ref"], "correct", "Edited elsewhere")
    user.say("Yes", "revise_memory", "failed")
    require(
        report,
        "stale confirmation protected edited note",
        service.read_memory(saved.data["ref"])["body"] == "Edited elsewhere",
    )


def devices(service, report, options):
    session = LiveSession(excluded=["private.exe"])
    selected = Window(1, 21, "movie.exe", "Orbit")
    other = Window(8, 31, "private.exe", "Excluded")
    ui = SimpleNamespace(
        session=session, chat=SimpleNamespace(model="fixture"), cloud=False
    )
    context = DesktopContext(ui)
    tick = monotonic()
    context.replay = Replay(session.excluded, clock=lambda: tick, audio_factory=Mock())
    context.preview = Mock()

    def capture(watch, window, options):
        session.select(window)
        context.token = context.replay.start(
            window, frames=options["frames"], transcript=options["transcript"]
        )
        return True

    def stop():
        context.clear()
        session.clear_frames()

    ui.snapshot, ui.stop_screen = capture, stop
    user = User(service, report, options, handlers={"screen": context.handle})
    ui.conversation = user.dialogue
    ui.actions = user.dispatcher
    with (
        patch.object(windows, "foreground", return_value=selected) as foreground,
        patch.object(windows, "identify", return_value=selected),
        patch.object(context, "enabled", True),
    ):
        user.say("What did she just say?", "screen", "unavailable")
        user.say("Listen to this movie", "screen", "submitted")
        auth = context.token
        replay = context.replay
        tick += 4
        require(
            report,
            "only invited source",
            not replay.transcript(auth, other, tick - 4, tick - 3, "Unrelated"),
        )
        replay.transcript(auth, selected, tick - 4, tick - 3, "Skip this song.")
        replay.transcript(auth, selected, tick - 1, tick, "Spoiler.")
        context.asked_at = tick - 2
        user.say("What did she say?", "screen", "pending")
        require(
            report,
            "only the pre-question line proposed for review",
            context.pending
            and context.pending.recipient == (ui.chat, False, "fixture")
            and "Skip this song." in context.pending.label
            and "Spoiler" not in context.pending.label,
        )
        user.say("Stop following", "screen")
        require(
            report,
            "late input rejected after stop",
            not replay.size
            and context.pending is None
            and not replay.transcript(auth, selected, tick - 1, tick, "Late"),
        )
        foreground.return_value = other
        user.say("Take a snapshot", "screen", "failed")
        require(
            report,
            "excluded source stays empty",
            not session.frames and not replay.size,
        )


def lesson(service, report, options):
    user = User(service, report, options)
    answer = user.say(
        user.choose("Explain recursion.", "How does recursion work?"), "discuss"
    )
    require(
        report,
        "learner receives paced response",
        answer.data["paced"] and "smaller" in answer.text,
    )
    tired = user.say("I'm tired. No questions. Explain photosynthesis.", "discuss")
    report["metrics"]["unnecessary_questions"] = tired.text.count("?")
    require(
        report,
        "follow-up filtered",
        tired.data["quiet"]
        and "Plants" in tired.text
        and not report["metrics"]["unnecessary_questions"],
    )
    chat = user.say("Conversation mode. Are sirens from Greek mythology?", "discuss")
    require(
        report, "casual conversation", not chat.data["paced"] and "Greek" in chat.text
    )
    require(
        report,
        "no speculative grades",
        BrainService(service.root, service.db_path).reindex_vault()["reviews"] == 0,
    )
    saved = user.say("Save this interest: Parallel worlds", "capture_memory")
    user.say("Add that to my study agenda", "start_learning", "pending")
    require(
        report,
        "unconfirmed study stays inactive",
        not service.read_memory(saved.data["ref"])["teaching"],
    )
    user.say("Yes", "start_learning")
    concepts = service.read_memory(saved.data["ref"])["teaching"]
    tutor = BrainService(service.root, service.db_path)
    require(
        report,
        "study activated without a grade",
        len(concepts) == 1
        and tutor.read_note(concepts[0].removeprefix("concept:"))["frontmatter"][
            "mastery"
        ]
        == 0,
    )


def contracts(service, report, options):
    # Direct negative schema checks are separate from conversational coverage.
    dispatcher = Dispatcher(service)
    effects = {}
    report["contracts"] = effects
    for name, spec in CAPABILITIES.items():
        outcome = dispatcher.execute(name, {"_unknown": True})
        effects[name] = {
            "expected_effect": spec.effect,
            "verification": spec.verify,
            "invalid_arguments": outcome.status,
        }
        require(
            report,
            name + " invalid arguments fail closed",
            outcome.status in ("failed", "unavailable"),
        )
    require(report, "no writes", service.reindex_memories()["documents"] == 0)


CASES = {
    "controls": controls,
    "return_home": return_home,
    "projects": projects,
    "failures": failures,
    "devices": devices,
    "lesson": lesson,
    "contracts": contracts,
}


def run_actor(home, options, report):
    with closing(MemoryService(home / "vault", home / "brain.db", {})) as service:
        CASES[options["case"]](service, report, options)
