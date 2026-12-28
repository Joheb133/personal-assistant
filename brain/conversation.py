"""Short-lived discussion choices. Only explicit defaults cross sessions."""

import re
from dataclasses import dataclass, field
from datetime import datetime

# Match complete user clauses. Never parse captions, notes, images or model output.
_CHOICES = (
    (
        "questions",
        False,
        (
            r"no (?:more |follow[ -]?up )?questions|"
            r"(?:don't|do not|stop|(?:can|could) you (?:please )?not) "
            r"(?:ask(?:ing)?(?: me)?(?: any| more| any more)?(?: questions)?|quiz(?:zing)? me)|"
            r"(?:i )?(?:don't|do not) (?:feel like answering|want to answer|want to be asked|want you to ask me|want)(?: any)? questions|"
            r"just explain(?: things)?(?: to me)?"
        ),
    ),
    (
        "questions",
        True,
        r"(?:you can )?ask me questions(?: again)?|questions (?:are )?(?:ok|okay|fine)(?: again)?|(?:you can )?quiz me again",
    ),
    (
        "energy",
        "low",
        r"i(?:'m| am| feel)(?: (?:really|pretty|quite|a bit|too|very|so))? (?:tired|exhausted|sleepy|worn out)(?: to answer questions)?|take it easy",
    ),
    (
        "energy",
        "normal",
        r"i(?:'m| am) (?:not tired(?: any ?more)?|feeling better|wide awake|ready to focus)",
    ),
    (
        "mode",
        "learn",
        r"(?:(?:we're|we are|i'm|i am) )?(?:learning|studying)(?: something| how it works)?|(?:let's|i want to) (?:learn|study)(?: this| together| how it works)?|teach me|learning mode|a lesson",
    ),
    (
        "mode",
        "chat",
        r"(?:let's |we're )?(?:just )?(?:chat|chatting|talk)|(?:i'm |i am )?just curious|no lesson|conversation mode",
    ),
    (
        "depth",
        "brief",
        r"keep it (?:short|simple|brief|high level)|(?:just )?(?:give me )?(?:a |the )?(?:quick (?:answer|version|overview|idea)|big picture|short version|quick)|(?:i prefer |give me )?(?:short|brief|concise) (?:answers|explanations|replies)",
    ),
    (
        "depth",
        "deep",
        r"(?:i prefer |give me )?(?:detailed|in-depth) (?:answers|explanations|replies)|go into detail by default",
    ),
    (
        "depth",
        "intuitive",
        r"(?:i prefer )?(?:intuition first|intuitive explanations(?: before (?:the )?(?:technical details?|math|mathematics))?|start with (?:the )?big picture)",
    ),
)

_SCOPE = r"(?:tonight|today|for (?:now|this session|the rest of (?:this|the) session)|right now)"
_SPLIT = re.compile(
    r"[,.!?;]+\s+(?:(?:and|but|so)\s+)?|\s+(?:and|but|so)\s+|"
    r"(?<=tired)\s+(?=(?:please |don['’]t |do not |no questions))",
    re.IGNORECASE,
)


def _choice(text):
    text = text.lower().replace("’", "'").strip(" .!?,")
    text = re.sub(r"^(?:jarvis[ ,]+|please )", "", text)
    text = re.sub(rf"^{_SCOPE} | (?:{_SCOPE}|please)$", "", text)
    for name, value, pattern in _CHOICES:
        if re.fullmatch(pattern, text):
            return name, value
    return None


def saved_preference(text):
    """Keep durable conversation defaults out of the free-form note route."""
    key = text.lower().replace("’", "'").strip(" .!?")
    save = re.fullmatch(
        r"(?:please )?(?:remember(?: that)?|by default|always)[, ]+(.+)", key
    )
    if save and not re.search(_SCOPE, key):
        setting = _choice(save[1])
        if setting and setting[0] in {"questions", "depth"}:
            return setting
    return None


@dataclass(frozen=True, kw_only=True)
class Plan:
    request: str
    style: str = ""
    quiet: bool = False
    reply: str = ""
    override: bool = False
    goal: str = ""
    checks: bool = True
    instant: bool = False
    paced: bool = False

    def filter(self, chunks):
        """In quiet mode release complete statements before either speech or display."""
        if not self.quiet:
            yield from chunks
            return
        buffer = ""
        emitted = False
        discarded = False
        for chunk in chunks:
            buffer += chunk
            while match := re.search(r'[.!?？]+["”’)]*(?=\s)|\n', buffer):
                part, buffer = buffer[: match.end()], buffer[match.end() :]
                if emitted and not part.strip():
                    yield part
                elif _statement(part):
                    emitted = True
                    yield part
                elif part.strip():
                    discarded = True
        if _statement(buffer):
            yield buffer
        elif not emitted and (buffer.strip() or discarded):
            yield "I need a bit more context to give a useful explanation."


def _statement(part):
    return bool(
        part.strip()
        and not re.search(
            r"""[?？][.!?？*"”’)]*\s*$|^\s*(?:would you like|do you want|let me know if|tell me if|try answering|can you tell me)\b""",
            part,
            re.IGNORECASE,
        )
    )


@dataclass
class Conversation:
    service: object = None
    session: dict = field(default_factory=dict)
    pending: str = ""
    started: bool = False
    defaults: dict = field(default_factory=dict)
    goal: str = ""

    def __post_init__(self):
        if self.service is not None:
            self.load_defaults(self.service.preferences())

    def load_defaults(self, prefs):
        self.defaults = {}
        saved = prefs.get("conversation")
        if isinstance(saved, dict):
            if isinstance(saved.get("questions"), bool):
                self.defaults["questions"] = saved["questions"]
            if saved.get("depth") in ("brief", "deep", "intuitive"):
                self.defaults["depth"] = saved["depth"]

    def persist(self, changes):
        if self.service is None:
            raise ValueError("No preference store connected.")
        with self.service.transaction():
            prefs = self.service.prefs
            if changes:
                self.load_defaults(prefs)
                prefs["conversation"] = self.defaults | changes
            else:
                prefs.pop("conversation", None)
            self.service.save_preferences(prefs)
            self.load_defaults(prefs)

    def plan(self, text, *, mode=None, image=False, revisited=False, adaptive=False):
        text = text.strip()
        key = text.lower().replace("’", "'").strip(" .!?")
        if not image:
            simple = re.sub(r"^(?:hey )?jarvis[, ]+", "", key)
            if simple in {"hi", "hey", "hello", "good morning", "good evening"}:
                return Plan(request="", reply="Hey, I'm here.", instant=True)
            if simple in {"thanks", "thank you", "thanks jarvis", "thank you jarvis"}:
                return Plan(request="", reply="You're welcome.", instant=True)
            if simple in {"are you there", "can you hear me", "are you listening"}:
                return Plan(request="", reply="Yes, I'm here.", instant=True)
            if simple in {
                "what time is it",
                "what's the time",
                "what is the time",
                "what time is it now",
            }:
                clock = datetime.now().strftime("%I:%M %p").lstrip("0")
                return Plan(request="", reply=f"It's {clock}.", instant=True)
            if simple in {
                "what day is it",
                "what's today's date",
                "what is today's date",
            }:
                return Plan(
                    request="",
                    reply=datetime.now().strftime("It's %A, %d %B %Y."),
                    instant=True,
                )
        if key in {"reset conversation settings", "forget my conversation preferences"}:
            if key.startswith("forget"):
                self.persist({})
            self.session.clear()
            self.goal = self.pending = ""
            self.started = False
            return Plan(
                request="",
                reply="Conversation defaults cleared."
                if key.startswith("forget")
                else "Session preferences reset.",
            )
        if key in {"what are my conversation settings", "how are we talking"}:
            return Plan(request="", reply=self.label())

        # Durable writes need a clear, standalone request, never just a mood.
        if setting := saved_preference(key):
            self.persist(dict([setting]))
            self.session.pop(setting[0], None)
            return Plan(
                request="", reply="Saved for future conversations. " + self.label()
            )

        request, changes = self._extract_choices(text)
        self.session.update(changes)
        pending, self.pending = self.pending, ""
        goal = re.fullmatch(
            r"(?:i'm trying to understand|i want to learn|(?:i'm|we're) learning(?: about)?|i'm studying) (.{1,140})[.!]?",
            request.replace("’", "'"),
            re.IGNORECASE,
        )
        if goal:
            self.goal = goal[1].rstrip(".!")
            self.session["mode"] = "learn"

        if pending:
            if (
                goal
                or not request
                or key in {"yes", "yes please", "go ahead", "just answer", "both"}
            ):
                request = pending
            elif not re.match(
                r"^(?:never mind|nevermind|forget (?:it|that)|instead|actually|what |why |who |where |when |can you |tell me about )",
                request,
                re.IGNORECASE,
            ):
                # Keep free-form answers such as "I know attention already"
                # attached to the original question as user content.
                request = pending + "\n" + request
        if not request:
            if changes.get("questions") is False:
                reply = (
                    "No questions. I'll keep it light."
                    if changes.get("energy") == "low"
                    else "No questions. I'll stick to explanations."
                )
            elif changes.get("energy") == "low":
                reply = "I'll keep it short and take it one step at a time."
            else:
                reply = self.label()
            return Plan(request="", reply=reply)

        first = not self.started
        self.started = True
        return self._answer(
            request,
            mode,
            first and not image and not adaptive,
            bool(pending),
            revisited,
        )

    @staticmethod
    def _extract_choices(text):
        changes = {}
        # Remove only whole preference clauses at the edges. Preserve punctuation
        # and conjunctions inside the actual question.
        request = text
        for _ in range(8):
            direct = _choice(request)
            if direct:
                changes[direct[0]] = direct[1]
                request = ""
                break
            parts = list(_SPLIT.finditer(request))
            if not parts:
                break
            first, last = parts[0], parts[-1]
            # A quick answer prefix applies to this question only. Keep it
            # visible to the model selector without changing session depth.
            prefix = request[: first.start()]
            if prefix.casefold().strip() != "quick answer" and (
                setting := _choice(prefix)
            ):
                changes[setting[0]] = setting[1]
                request = request[first.end() :]
            elif setting := _choice(request[last.end() :]):
                changes.setdefault(setting[0], setting[1])
                request = request[: last.start()]
            else:
                break
            request = re.sub(r"^(?:and|but|so) ", "", request, flags=re.IGNORECASE)
        return request, changes

    def _answer(self, request, mode, first, pending, revisited):
        settings = self.defaults | self.session
        low = settings.get("energy") == "low"
        depth = settings.get("depth")
        intent = settings.get("mode")
        if (pending and intent == "chat") or (low and "depth" not in self.session):
            depth = "brief"
        quiet = not settings.get("questions", True)
        practice = re.search(
            r"^(?:(?:can|could|would) you |please )?(?:quiz me|test me|ask me (?:one|a) question)\b",
            request,
            re.IGNORECASE,
        )
        if practice:
            return Plan(
                request=request,
                style="Ask one short practice question on the current topic and wait for the user to answer.",
                override=True,
            )
        if re.search(
            r"\b(?:in detail|in depth|go deeper|more detail|step by step|derive)\b",
            request,
            re.IGNORECASE,
        ):
            depth = "deep"
        elif re.search(
            r"\b(?:briefly|in one sentence|quickly|quick answer|short answer)\b",
            request,
            re.IGNORECASE,
        ):
            depth = "brief"

        # Only interrupt for a genuinely underspecified opening. A course,
        # explicit mode, selected image or specific task already gives context.
        bare = re.fullmatch(
            r"what(?:['’]s| is| are) (?:an? |the )?([\w+-]+(?: [\w+-]+){0,4})[?.!]*",
            request,
            re.IGNORECASE,
        )
        if first and bare and not (mode or intent or depth or quiet or low or pending):
            subject = bare[1]
            if re.search(
                r"\b[A-Z]{2,}\b|(?:tion|ism|ity|ics|ing|esis|ance|cache|theory|network|algorithm)$",
                subject,
            ) and not re.search(
                r"\b(?:capital|time|today|about|meaning of|name|date|price|version|ending|episode|song|movie|film|series|doing|happening)\b",
                subject,
                re.IGNORECASE,
            ):
                self.pending = request
                return Plan(
                    request="",
                    reply=f"Do you want the quick idea behind {subject}, or are we learning how it works?",
                )

        rules = [
            (
                "Start with the answer. Skip filler and automatic acknowledgements. "
                "If the speaker corrects a misheard word, use the corrected term in your answer "
                "and resolve references like 'they' against that correction."
            )
        ]
        checks = not (quiet or low or depth == "brief" or intent == "chat")
        paced = (
            intent != "chat"
            and mode != "collaborate"
            and not re.search(
                r"\b(?:read (?:it |this |the answer )?(?:all|out loud|in full)|without (?:pausing|stopping)|"
                r"one (?:word|sentence)|capital of|colou?r|stand for|what do you think|opinion|about(?=[.?]*$)|"
                r"film|anime|episode|song|movie|character|plot|ending|scene|spoilers?|story|series)\b",
                request,
                re.IGNORECASE,
            )
            and bool(
                intent == "learn"
                or mode in ("study", "teach")
                or pending
                or re.search(
                    r"^(?:(?:hey )?jarvis[, ]+)?(?:(?:can|could|would) you |please )?(?:just )?"
                    r"(?:explain|teach me|help me understand|walk me through|break (?:it|this|that) down|"
                    r"i (?:don't|don’t) understand|how (?:do|does|did|can|is|are|would)|why (?:do|does|did|is|are)|"
                    r"what(?:['’]s| is| are| does| makes)|go deeper|more detail|tell me (?:more|about)|"
                    r"give (?:me )?(?:a|an) (?:(?:worked|concrete|simple|specific|short) )?example)\b",
                    request,
                    re.IGNORECASE,
                )
            )
        )
        if paced:
            rules.append(
                "For a simple fact, answer directly and stop. For a new concept, give one short, "
                "self-contained explanation in everyday language. Keep a qualification with its claim. "
                "Put a distinct example or a deeper step in a new paragraph so the listener can pause there. "
                "If the meaning is ambiguous, clarify when allowed. Skip routine invitations to continue."
            )
        if intent == "chat":
            rules.append(
                "Discuss naturally. No teaching routine, quizzes or comprehension checks."
            )
        elif intent == "learn" or mode in ("study", "teach"):
            rules.append(
                "Teach one connected idea at a time. Use known background when provided. Never infer mastery."
            )
        if depth == "deep":
            rules.append(
                "Give the requested technical depth with a concrete worked example. Continue the last explanation without restarting."
            )
        elif depth == "brief" or low:
            rules.append(
                "Use at most three short, plain sentences. Keep the cognitive load light."
            )
        elif depth == "intuitive":
            rules.append(
                "Begin with intuition and a familiar example before technical detail."
            )
        if quiet:
            rules.append(
                "Absolutely no questions, quizzes, invitations, or requests for a response. Give statements only. If uncertain, state a reasonable assumption."
            )
        elif revisited and checks:
            rules.append(
                "This passage has been revisited. Offer an alternative example once, without assuming confusion."
            )
        elif not checks:
            rules.append("Avoid testing or prompting the learner. Answer directly.")
        elif mode not in ("study", "teach"):
            rules.append(
                "If missing context would materially change the answer, ask one focused clarification. Otherwise proceed. Avoid routine check-ins."
            )
        override = (
            paced
            or not checks
            or depth == "deep"
            or revisited
            or mode in ("study", "teach")
        )
        if override and depth != "deep" and intent != "chat":
            rules.append(
                "For new concepts start with the big picture and one familiar example. Build on earlier answers without restarting."
            )
        if (
            (quiet or low or depth == "brief")
            and depth != "deep"
            and intent != "chat"
            and mode != "collaborate"
        ):
            rules.append(
                "For a spoken explanation give the core idea in two short sentences, under 55 words total. "
                "If asked for an example, give only that example, with one step or two small numbers. "
                "Stop there. Keep essential qualifications. Honour explicit requests for longer or structured output."
            )
        return Plan(
            request=request,
            style=" ".join(rules),
            quiet=quiet,
            override=override,
            goal=self.goal if intent == "learn" else "",
            checks=checks,
            paced=paced,
        )

    @property
    def allow_prompts(self):
        settings = self.defaults | self.session
        return (
            settings.get("questions", True)
            and settings.get("energy") != "low"
            and settings.get("mode") != "chat"
            and settings.get("depth") != "brief"
        )

    def label(self):
        current = self.defaults | self.session
        labels = []
        if current.get("mode"):
            labels.append("Learning" if current["mode"] == "learn" else "Conversation")
        if current.get("energy") == "low":
            labels.append("Light pace")
        if current.get("depth"):
            labels.append(
                {
                    "brief": "Brief answers",
                    "deep": "Detailed answers",
                    "intuitive": "Intuition first",
                }[current["depth"]]
            )
        if "questions" in current:
            labels.append(
                "Questions welcome" if current["questions"] else "No questions"
            )
        return " · ".join(labels) or "Automatic pacing"
