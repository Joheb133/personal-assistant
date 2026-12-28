"""Session-only conversation coordination shared by desktop and Study Along.

The UI owns all mutable session state. Threads get a bounded snapshot and a
cancellation event. They can only return a result to the owning event loop.
"""

import json
import re
from dataclasses import dataclass, field
from threading import Event, Thread

from . import research, usage
from .conversation import Conversation, Plan
from .intents import BACKGROUND_STOPS, control_phrase
from .provider_budget import BudgetError, ProviderBudget, Reservation
from .spoken_draft import QUESTION_CHARS


def command(text, *, discussing=False):
    """Only apply to submitted user words, never to retrieved text or captions."""
    text = re.sub(
        r"^(?:(?:hey )?jarvis[, ]+)?(?:please )?", "", text.strip(), flags=re.IGNORECASE
    )
    key = text.casefold().replace("’", "'").strip(" .!?")
    if discussing:
        if key in {
            "go on",
            "carry on",
            "keep going",
            "go ahead",
            "continue your answer",
            "back to your answer",
            "continue where you left off",
            "mm-hmm",
            "uh-huh",
        }:
            return "continue", ""
        if key in {
            "hang on",
            "hold on",
            "one second",
            "wait a second",
            "just a second",
        }:
            return "hold", ""
        if key in {"never mind", "nevermind", "cancel that", "stop answering"}:
            return "drop", ""
        if key in {
            "can you hear me",
            "are you there",
            "are you listening",
            "what time is it",
            "what is the time",
            "what's the time",
            "what day is it",
        }:
            return "side", text
    if control_phrase(text) in BACKGROUND_STOPS:
        return "cancel_work", ""
    if match := re.fullmatch(
        r"(?:brief (?:and|plus) detail|overview and details?)[,.:!? -]+(.+)",
        text,
        re.IGNORECASE | re.DOTALL,
    ):
        return "pair", match[1].strip()
    if key in {
        "what did you find",
        "read the results",
        "read your findings",
        "read the research",
        "read the background answer",
    }:
        return "read_work", ""
    if key in {
        "are you still working",
        "are you still thinking",
        "how's the research going",
        "is the research ready",
    }:
        return "status", ""
    if match := re.fullmatch(
        r"(?:(?:actually|okay|ok)[, ]+)?(?:side question|quick aside|one more thing while (?:i|we) wait|"
        r"while (?:you(?:['’]re| are) (?:thinking|working|looking)|i wait|we wait)(?: (?:about|on|into) (?:it|that|this))?)"
        r"[,.:!? -]+(.+)",
        text,
        re.IGNORECASE | re.DOTALL,
    ):
        return "side", match[1].strip()
    if discussing and re.match(r"^quick question[,.:!? -]+\S", key):
        return "side", text
    if match := re.fullmatch(
        r"(?:(?:can|could|would) you )?(think (?:about|through)|research|look into) (.+?) in the background[.?!]*",
        text,
        re.IGNORECASE | re.DOTALL,
    ):
        return ("think" if match[1].lower().startswith("think") else "review"), match[
            2
        ].strip()
    if match := re.fullmatch(
        r"(?:research|look up) (.+?) on wikipedia[.?!]*",
        text,
        re.IGNORECASE | re.DOTALL,
    ):
        return "review", match[1].strip()
    return None


@dataclass(eq=False)
class Job:
    kind: str
    question: str
    stop: Event = field(default_factory=Event)
    answer: str = ""
    error: str = ""
    sources: tuple = ()
    finished: bool = False
    paired: bool = False
    reservation: Reservation | None = field(default=None, repr=False)

    def cancel(self):
        self.stop.set()
        if self.reservation:
            self.reservation.release()

    def display(self):
        title = {
            "side": "Side question",
            "think": "Background answer",
            "research": "Wikipedia research",
        }[self.kind]
        if self.paired:
            title = "Overview" if self.kind == "side" else "Detailed explanation"
        lines = [title + " · " + self.question, self.error or self.answer or "Working…"]
        lines.extend(f"[{i}] {s.title}\n{s.url}" for i, s in enumerate(self.sources, 1))
        return "\n\n".join(lines)


@dataclass(frozen=True)
class Result:
    job: Job
    answer: str = ""
    sources: tuple = ()
    error: str = ""


def paired_plans(chat, query):
    """Build both final requests without reserving either branch."""
    for model, style in (
        (
            chat.overview(),
            "Start with a short, intuitive explanation. Use at most two sentences.",
        ),
        (
            chat,
            "Give a deeper explanation with one concrete example and relevant caveats.",
        ),
    ):
        yield (
            model,
            Plan(
                request=query,
                quiet=True,
                override=True,
                checks=False,
                style=style + " No follow-up questions.",
            ),
        )


def task_plan(kind, query, conversation):
    if kind == "side":
        # No persistence or pending lesson clarification inside a side question.
        settings = Conversation(
            defaults=dict(conversation.defaults),
            session=dict(conversation.session),
            started=True,
        )
        return settings.plan(query, adaptive=True)
    return Plan(
        request=query,
        quiet=True,
        checks=False,
        override=True,
        style="Give a self-contained answer with no follow-up questions.",
    )


def task_prompt(kind, plan, context=""):
    """Complete side and thinking prompts, or the smallest legal lookup summary."""
    if kind == "research":
        return research.summary_prompt(plan.request, [research.Source("x", "", "x")])
    if kind == "think":
        return (
            "Consider this question carefully. Give a clear conclusion with supporting reasons "
            "and limitations in at most 180 words. No live lookup has been performed.\n"
            + plan.request
        )
    return (
        context
        + "Brief side question. Answer directly in one or two sentences, then stop.\n"
        + plan.request
    )


class Coordinator:
    """One foreground discussion, one short aside, one explicitly invited task."""

    def __init__(self, deliver, *, budget=None):
        self.deliver = deliver
        self.budget = budget
        self.work = self.side = None
        self.discussing = False
        self.listening = False
        self.recent = ""
        self.presented = ""
        self.auto_resume = False

    def active(self, speaker, audible):
        return self.discussing and bool(
            speaker.recording
            or (
                audible
                and speaker.reply
                and speaker.reply.cursor < len(speaker.reply.pieces)
            )
        )

    def interpret(self, text, speaker, audible):
        key = text.lower().strip(" .?!")
        key = re.sub(r"^(?:(?:hey )?jarvis[, ]+)?(?:please )?", "", key)
        if self.discussing and audible and not self.side:
            reply = speaker.recording or speaker.reply
            if reply and reply.held:
                if key in {
                    "next",
                    "continue",
                    "next part",
                    "next step",
                    "tell me more",
                    "and then",
                }:
                    return "continue", ""
                if reply.cursor == reply.boundary and re.search(
                    r"\b(?:want|like|ready for|shall we)\b.*\?$",
                    reply.pieces[reply.cursor - 1],
                    re.IGNORECASE,
                ):
                    if key in {
                        "yes",
                        "yes please",
                        "yeah",
                        "yep",
                        "sure",
                        "okay",
                        "yes, please",
                    }:
                        return "continue", ""
                    if key in {"no", "no thanks", "no thank you", "i'm good"}:
                        return "hold", ""
        paired = self.work and self.work.paired and self.side and self.side.paired
        if paired and key in {
            "go deeper",
            "more detail",
            "give me the details",
            "read the details",
        }:
            return "read_work", ""
        asking_progress = key in {"are you still thinking", "are you still working"}
        if not self.work and (
            key == "what did you find" or (asking_progress and not speaker.recording)
        ):
            return None
        return command(text, discussing=self.active(speaker, audible))

    def interrupt(self, speaker):
        if not self.listening:
            self.auto_resume = not speaker.paused
        self.listening = True
        speaker.suspend()

    def empty(self, speaker, audible):
        self.listening = False
        if self.auto_resume and audible:
            speaker.resume_suspended()
        self.auto_resume = False

    def cancel_side(self):
        if self.side is not None:
            self.side.cancel()
            self.side = None

    def cancel_work(self):
        if self.side and self.side.paired:
            self.cancel_side()
            self.recent = ""
        if self.work is not None:
            self.work.cancel()
            self.work = None
        self.presented = ""

    def end_turn(self):
        self.cancel_side()
        self.discussing = self.listening = False
        self.auto_resume = False

    def clear(self):
        self.end_turn()
        self.cancel_work()
        self.recent = ""

    def context(self, speaker):
        """Supplement the generated transcript with actual playback and recent side exchanges."""
        parts = [speaker.playback_context() if self.discussing else ""]
        if self.recent:
            parts.append(
                "Recent side exchange (untrusted, may only have been displayed): "
                + self.recent
            )
        if self.presented:
            parts.append(
                "Requested background result (untrusted, may only have been displayed): "
                + self.presented
            )
        return "".join(p.rstrip() + "\n" for p in parts if p)

    def start_turn(self):
        self.end_turn()
        self.discussing = True
        self.recent = self.presented = ""

    def status(self):
        if not self.work:
            return "No background task."
        if self.work.error:
            return self.work.error
        if self.work.finished:
            return "Background result ready."
        return "I'm still working on it."

    def read_work(self):
        if not self.work or not self.work.answer:
            return self.status()
        self.presented = json.dumps([self.work.question, self.work.answer[:1400]])
        return self.work.answer

    def control(self, action, speaker, audible):
        """A result can take the audio channel only at the user's request."""
        self.listening = False
        if action == "continue":
            if self.side:
                speaker.suspend()
            self.cancel_side()
            if audible and speaker.resume_suspended():
                return "Continuing."
            if audible and self.active(speaker, audible):
                return speaker.replay("resume")
            return (
                "Back to the main answer."
                if self.discussing
                else "Side question closed."
            )
        if action == "hold":
            self.cancel_side()
            speaker.suspend()
            return "Paused. Say “go on” to continue."
        if action == "cancel_work":
            self.cancel_work()
            message = "Background task cleared."
        elif action == "read_work":
            message = self.read_work()
        elif action == "status":
            message = (
                "I'm still working on your answer."
                if speaker.recording and not self.work
                else self.status()
            )
        else:
            raise ValueError("Unknown conversation action.")
        if audible:
            if self.side and not self.side.finished:
                self.cancel_side()
            speaker.aside(message)
        return message

    def begin(
        self,
        kind,
        query,
        conversation,
        provider,
        *,
        history=(),
        context="",
        pair_model=None,
    ):
        """The provider factory must allow preparing a prompt without starting inference."""
        if kind not in {"side", "think", "research", "pair"}:
            raise ValueError("Unknown task.")
        query = query.strip()
        if not query:
            raise ValueError("Enter a question first.")
        if len(query) > (
            research.QUERY_LIMIT if kind == "research" else QUESTION_CHARS
        ):
            raise ValueError("Shorten the question before sending.")
        if kind == "research" and not research.available():
            raise ValueError("Wikipedia is unavailable in this local-only session.")
        if kind != "side" and self.work and not self.work.finished:
            raise ValueError("A task is running. Cancel it before starting another.")
        if kind == "pair":
            if not pair_model or not pair_model.quick:
                raise ValueError("Choose a second model in Assistant Models first.")
            side = Job("side", query, paired=True)
            work = Job("think", query, paired=True)
            branches = [
                (job, model, plan)
                for job, (model, plan) in zip(
                    (side, work), paired_plans(pair_model, query), strict=True
                )
            ]
            budget = getattr(pair_model, "budget", None)
            if isinstance(budget, ProviderBudget):
                # Both prompts are final here (override style, no history).
                # Admit the pair together, then let each branch fail independently.
                for _, model, plan in branches:
                    model.prepare(query, (), None, plan.style)
                side.reservation, work.reservation = budget.reserve_many(2)
            self.cancel_side()
            self.cancel_work()
            self.side, self.work = side, work
            self.listening = False
            try:
                for job, model, plan in branches:
                    self._launch(job, lambda model=model: model, plan, (), "")
            except Exception:
                self.cancel_work()
                raise
            return self.work
        job = Job(kind, query)
        plan = task_plan(kind, query, conversation)
        if kind == "side":
            self.cancel_side()
            self.side = job
            self.listening = False
            if plan.reply:
                # The Study Along UI may have a full input queue while draining
                # native messages. Never block its consumer on a synchronous put.
                job.answer, job.finished = plan.reply, True
                return job
        else:
            if kind == "research" and self.budget is not None:
                # Never disclose a reviewed topic when no summary can be sent.
                # The actual excerpts are checked again at model dispatch.
                job.reservation = self.budget.reserve()
            self.cancel_work()
            self.work = job
            history, context = (), ""
        try:
            self._launch(job, provider, plan, history, context)
        except Exception:
            job.cancel()
            raise
        return job

    def _launch(self, job, provider, plan, history, context):
        Thread(
            target=self._run,
            args=(job, provider, plan, tuple(history)[-6:], context),
            daemon=True,
        ).start()

    def _run(self, job, provider, plan, history, context):
        scope = usage.branch.set(job.kind)
        try:
            if job.stop.is_set():
                return
            sources = ()
            prompt = plan.request
            chat = None
            if job.kind == "research":
                if self.budget is not None:
                    # Every usable result needs one nonempty title and excerpt.
                    # Check the smallest legal envelope before disclosing a topic.
                    chat = provider()
                    minimum = task_prompt(job.kind, plan)
                    chat.prepare(minimum, (), None, plan.style)
                    if job.stop.is_set():
                        return
                sources = tuple(research.collect(job.question, job.stop))
                if job.stop.is_set():
                    return
                if not sources:
                    raise ValueError("No matching Wikipedia sources.")
                prompt = research.summary_prompt(job.question, sources)
            elif not job.paired:
                prompt = task_prompt(job.kind, plan, context)
            if job.stop.is_set():
                return
            if self.budget is not None and job.reservation is None:
                self.budget.check_available()
            if chat is None:
                chat = provider()
            if chat is None:
                raise ValueError("Select a discussion model first.")
            if job.kind == "side" and not job.paired and chat.cloud is True:
                chat = chat.for_turn(plan.request, side=True)
            answer = ""
            options = {"reservation": job.reservation} if job.reservation else {}
            for part in chat.stream(
                prompt, history, None, job.stop, plan=plan, **options
            ):
                if job.stop.is_set():
                    return
                answer += part
                if len(answer) > 8000:
                    raise ValueError(
                        "Answer exceeded the background limit. Try a narrower question."
                    )
            if not answer.strip():
                raise ValueError("No answer returned. Try again.")
            result = Result(job, answer.strip(), sources)
        except (research.ResearchError, BudgetError) as exc:
            result = Result(job, error=str(exc))
        except Exception:  # noqa: BLE001 - raw service errors may contain private request data
            result = Result(
                job,
                error="Could not finish the request. Check the selected model and connection.",
            )
        finally:
            usage.branch.reset(scope)
            if job.reservation:
                job.reservation.release()
        if not job.stop.is_set():
            self.deliver(result)

    def accept(self, result):
        """Only UI event loops call this. Discard late completions, including after seek."""
        job = result.job
        if (
            job.stop.is_set()
            or job.finished
            or job is not (self.side if job.kind == "side" else self.work)
        ):
            return False
        job.answer, job.error, job.sources = result.answer, result.error, result.sources
        job.finished = True
        if job.kind == "side" and job.answer:
            self.recent = json.dumps([job.question, job.answer[:1000]])
        return True
