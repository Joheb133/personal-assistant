"""Fast, explicit user requests. Never parse captions, notes or assistant replies."""

import re

from .conversation import saved_preference
from .guide import topic_for
from .identity import without_address
from .inventory import REVIEWABLE
from .task_evidence import tomorrow_task

# A conjunction or comma separates requests only when a new request follows.
# Replay uses the same boundary to keep compound topic names intact.
REQUEST_SEPARATOR = re.compile(
    r"(?:[;\n]+\s*|(?<=[.!?])\s+|,?\s+(?:and(?: then)?|then)\s+|,\s+)"
    r"(?=(?:(?:also|then|and)[, ]+)?(?:(?:can|could|would) you |i(?:['’]d| would) like to )?(?:please )?"
    r"(?:save|remember|capture|keep|add to my|find|search|check my|look up|show|give me|"
    r"speak|talk|suggest|explain|tell me|why|how|what|when|where|compare|describe|summari[sz]e|"
    r"write down|note down|store|jot down|make a note of|brief me|where did we leave off)\b)",
    re.IGNORECASE,
)


def split_requests(text):
    """Keep single commands intact. Separate explicit requests for desktop review."""
    text = without_address(text.strip())
    if re.match(
        r"(?:for example|example|suppose|imagine|what if|if I (?:said|asked))\b",
        text,
        re.IGNORECASE,
    ):
        return [], True
    parts = REQUEST_SEPARATOR.split(text)
    requests = []
    discussion = False
    if len(parts) > 1:
        for part in parts:
            clause = re.sub(
                r"^(?:also|then|and)[, ]+", "", part.strip(), flags=re.IGNORECASE
            )
            clause = re.sub(
                r"^i(?:['’]d| would) like to ", "", clause, flags=re.IGNORECASE
            )
            explicit = re.fullmatch(
                r"(?:(?:can|could|would) you )?(?:please )?(?:keep|save|remember|capture) "
                r"(.{1,500}?) as (?:a |an )?(idea|note|task|project|interest|decision|quote|problem)[.!?]?",
                clause,
                re.IGNORECASE,
            )
            if explicit and explicit[1].casefold() not in ("this", "that", "it"):
                action = (
                    "capture_memory",
                    {"body": explicit[1], "kind": explicit[2].lower()},
                )
            else:
                action = intent(clause)
            if (
                not action
                or action[0] not in REVIEWABLE
                or action[1].get("shared")
                or action[1].get("offer")
            ):
                discussion = True
                continue
            name, args = action
            if name == "capture_memory":
                if not args.get("body"):
                    discussion = True
                    continue
                if args["kind"] == "task" and re.search(
                    r"\b(?:for )?tomorrow[.!?]?$", args["body"], re.IGNORECASE
                ):
                    args["when"] = "tomorrow"
            requests.append({"name": name, "args": args})
    if task := tomorrow_task(text):
        requests.insert(
            0,
            {
                "name": "capture_memory",
                "args": {"kind": "task", "body": task, "when": "tomorrow"},
            },
        )
        discussion = True
    return requests, discussion


def _request(text):
    return re.sub(
        r"^(?:please )?(?:(?:can|could|would|will) you (?:please )?)?",
        "",
        without_address(text.strip()),
        flags=re.IGNORECASE,
    )


def control_phrase(text):
    """Normalise an isolated control without changing the submitted request."""
    phrase = _request(text).casefold().replace("’", "'").strip(" .!?,")
    phrase = re.sub(r"^please,\s+", "", phrase)
    return re.sub(r",?\s+please$", "", phrase)


def review_reply(text):
    """Only whole, standalone replies can answer an action preview."""
    key = control_phrase(text)
    if key in (
        "yes",
        "do it",
        "go ahead",
        "confirm",
        "yes do it",
        "yes, do it",
        "save it",
        "sure",
    ):
        # A question such as "Can you confirm?" is not permission to act.
        if re.search(r"\b(?:can|could|would|will) you\b", text, re.IGNORECASE):
            return "cancel"
        return "approve"
    if key in ("skip", "skip this"):
        return "skip"
    if key in ("no", "no thanks", "no, thanks", "no thank you", "no, thank you"):
        return "decline"
    if key in (
        "cancel all",
        "cancel",
        "cancel that",
        "never mind",
        "nevermind",
        "don't",
        "stop",
    ):
        return "cancel"


SCREEN_APPROVALS = ("use this once", "share this once", "send this once")
SEARCH_APPROVALS = ("approve the search", "approve this search", "search that topic")
MIC_STOPS = ("stop listening", "microphone off")
PRIVACY_STOPS = (
    "pause all",
    "clear the session",
    "clear this session",
    "privacy pause",
    "clear our session",
)
BACKGROUND_STOPS = (
    "stop research",
    "cancel research",
    "cancel background task",
    "stop thinking about that",
)
PREVIEW_BUTTONS = ("save once", "approve")


def isolated_control(text):
    """A decision for one local prompt is never a separate task or search topic."""
    return bool(review_reply(text)) or control_phrase(text) in (
        *SCREEN_APPROVALS,
        *SEARCH_APPROVALS,
        *MIC_STOPS,
        *PRIVACY_STOPS,
        *BACKGROUND_STOPS,
        *PREVIEW_BUTTONS,
        "cancel the search",
    )


def help_phrase(text):
    # Keep explicit legacy greetings for help only. Luna also names a model.
    return control_phrase(
        re.sub(r"^(?:hey luna[, ]+|luna, *)", "", text.strip(), flags=re.IGNORECASE)
    )


def help_request(text):
    phrase = help_phrase(text)
    if phrase in (
        "help",
        "what can you do",
        "what can you do right now",
        "what can athena do",
        "what can athena do right now",
        "what do you support",
        "how do i use you",
        "how do i use athena",
        "what can i ask you",
    ):
        return "help", {}
    if phrase in (
        "list commands",
        "list capabilities",
        "list all capabilities",
        "what commands do you support",
        "list all commands",
        "show all capabilities",
        "what else can you do",
        "show me everything you can do",
        "what tools do you have",
        "what tools can you use",
        "how do your tools work",
    ):
        return "help", {"all": True}
    if topic := topic_for(phrase):
        return "help", {"all": True} if topic == "tools" else {"topic": topic}


def memory_request(text):
    """Match standalone requests locally, before any conversational fallback."""
    phrase = control_phrase(text)
    for command, phrases in (
        (
            "status",
            (
                "memory status",
                "show memory status",
                "is memory on",
                "is memory paused",
                "are you remembering this",
                "what are your memory settings",
            ),
        ),
        (
            "pause",
            (
                "pause memory",
                "pause discussion memory",
                "stop remembering our discussions",
            ),
        ),
        ("resume", ("resume memory", "resume discussion memory")),
        (
            "private",
            (
                "start a private session",
                "start private session",
                "go private",
                "private session",
            ),
        ),
        (
            "end_private",
            (
                "end private session",
                "end the private session",
                "exit private mode",
                "leave private session",
            ),
        ),
        (
            "inspect",
            (
                "why do you think that",
                "why do you remember that",
                "what do you remember about that",
                "show my evidence",
                "show the evidence",
                "inspect that memory",
            ),
        ),
        (
            "interests",
            ("what have i been interested in lately", "what are my interests"),
        ),
        (
            "open",
            (
                "what did we leave unresolved",
                "what questions did we leave open",
                "show my open questions",
            ),
        ),
    ):
        if phrase in phrases:
            return "memory_control", {"command": command}
    if m := re.fullmatch(
        r"(what changed in my understanding of|what do you remember about) (.+)", phrase
    ):
        return "memory_control", {
            "command": "changes" if m[1].startswith("what changed") else "topic",
            "query": m[2],
        }
    if m := re.fullmatch(
        r"(?:forget|remove|delete) (?:(?:that|this|my|the|your) )?(lesson context|lesson evidence|explanation|tutor feedback|feedback|open question|question)",
        phrase,
    ):
        field = m[1]
        return "revise_memory", {
            "action": "forget_feedback"
            if "feedback" in field
            else "forget_question"
            if "question" in field
            else "remove"
        }
    if m := re.fullmatch(
        r"(?:correct|change|replace|update) (?:(?:that|my|the) )?explanation (?:to|with) (.+)",
        _request(text),
        re.IGNORECASE | re.DOTALL,
    ):
        return "revise_memory", {"action": "correct_explanation", "body": m[1]}


def intent(text, previous=""):
    if saved_preference(text):
        return None
    raw = _request(text)
    phrase = control_phrase(text)
    if request := memory_request(text):
        return request
    if phrase in PREVIEW_BUTTONS:
        # A button label supplies neither approval nor a note body.
        return None
    if phrase in (
        "enable read aloud",
        "turn on read aloud",
        "read your answers aloud",
        "read your replies aloud",
        "speak your answers",
        "turn speech on",
        "unmute yourself",
    ):
        return "read_aloud", {"enabled": True}
    if phrase in (
        "disable read aloud",
        "turn off read aloud",
        "don't read your answers aloud",
        "stop reading aloud",
        "turn speech off",
        "mute yourself",
        "text only",
    ):
        return "read_aloud", {"enabled": False}
    if re.fullmatch(
        r"(?:(?:give|show|read|tell) me )?(?:(?:a|my|the|today's|morning|daily) )*(briefing|brief me|daily brief|what's on my plate|what should i work on(?: today)?)",
        phrase,
    ):
        return "get_briefing", {}
    if phrase in (
        "where did we leave off",
        "what were we studying",
        "what did we study",
        "what have we been learning",
        "show my recent activities",
        "what have we done together",
    ):
        return "recent_activities", {}
    if phrase in (
        "add that to my study agenda",
        "add this to my study agenda",
        "start learning that",
        "start studying that",
        "add that to my learning plan",
    ):
        return "start_learning", {}
    if phrase in (
        "remind me about that tomorrow",
        "remind me about this tomorrow",
        "remind me tomorrow",
        "bring that back tomorrow",
        "let's come back to this tomorrow",
    ):
        return "revise_memory", {"action": "defer"}
    if phrase in ("clear that reminder", "clear the deferral", "cancel that reminder"):
        return "revise_memory", {"action": "resume"}
    if phrase in (
        "read that note",
        "read the note",
        "read the first result",
        "open that note",
        "read that back",
    ):
        return "read_memory", {}
    if phrase in (
        "forget that",
        "forget that note",
        "forget that idea",
        "delete that note",
        "remove that note",
        "delete that idea",
    ):
        return "revise_memory", {"action": "forget"}
    if m := re.fullmatch(
        r"(?:correct|change|update|replace) (?:that|the last) (?:note|idea|memory)(?: to| with)?[ ,:]+(.+)",
        raw,
        re.IGNORECASE | re.DOTALL,
    ):
        return "revise_memory", {"action": "correct", "body": m[1]}
    if m := re.fullmatch(
        r"(?:connect|link) (?:this|that)(?: idea| note)? (?:to|with) (?:my |the )?(?:project (?:called )?)?(.+)",
        phrase,
    ):
        return "link_project", {"query": m[1]}
    if m := re.fullmatch(
        r"(?:suggest|give me|find|propose|show me) (?:an? )?(?:(?:quick|small|creative|ten.minute) )?experiment(?: (?:about|for|on|with) (.+))?",
        phrase,
    ):
        return "suggest_experiment", {"context": m[1] or ""}
    if phrase in (
        "dismiss that experiment",
        "dismiss the experiment",
        "that experiment was useful",
        "that was useful",
    ):
        return "record_feedback", {
            "action": "dismissed" if phrase.startswith("dismiss") else "accepted"
        }
    if phrase in (
        "drop the weekly reminder",
        "remind me next week",
        "continue the weekly suggestion",
        "snooze the weekly suggestion",
    ):
        return "weekly_action", {
            "choice": "continue"
            if phrase.startswith("continue")
            else "drop"
            if phrase.startswith("drop")
            else "later"
        }
    if m := re.fullmatch(
        r"(?:show|list|read|what are|what were)(?: me)? (?:all )?my (?:saved |recent )?(ideas|notes|projects|interests|quotes|tasks|resources|goals)",
        phrase,
    ):
        return "recall", {"query": "", "kind": m[1][:-1] if m[1] != "notes" else None}
    if re.fullmatch(
        r"(?:(?:did|do) i have|have i (?:ever )?had) (?:a similar idea|(?:any )?similar ideas)(?: before)?",
        phrase,
    ):
        return "recall", {"query": previous or "this", "kind": "idea"}
    if phrase in (
        "have i thought about something similar before",
        "have i thought about this before",
        "have we talked about this before",
    ):
        return "recall", {"query": previous or "this"}
    if m := re.fullmatch(
        r"(?:(?:find|look (?:up|for)|search(?: for)?|check|show(?: me)?|pull up|retrieve|recall|go through) (?:in )?(?:(?:my|our|the|that|a|an|any|saved) )*(?:notes?|vault|memory|memories|ideas?|projects?|quotes?|interests?|tasks?|resources?)(?: i (?:had|saved|wrote))?(?: about| on| for| regarding| with)?|"
        r"what (?:was|is) (?:that |the |my )+(?:idea|note|project|quote|thing)(?: i had)? (?:about|on|for)|"
        r"what (?:did (?:i|we) (?:save|say|write|discuss)|do you remember) about|do (?:i|we) have (?:any )?(?:notes|ideas|memories) (?:on|about)|do you remember (?:that|my|the) (?:idea|note|project)(?: about)?|"
        r"(?:did i ever|have i ever) (?:mention|write about|save|talk(?:ed)? about))[, :]+(.+)",
        phrase,
    ):
        return "recall", {"query": m[1]}
    # A note query can name Athena or a feature without asking for app help.
    if request := help_request(text):
        return request
    if m := re.fullmatch(
        r"(?:save|remember|store|keep) (?:our|your|that|this|the last) (?:discussion|answer|explanation|scene|exchange|conversation)(?: as (?:a |an )?(?:video |game |app )?(idea|note|discussion|resource|decision))?",
        phrase,
    ):
        return "capture_memory", {"shared": True, "kind": m[1] or "discussion"}
    if m := re.fullmatch(
        r"(?:open|resume|pull up) (?:my |the )?project (?:called )?(.+)", phrase
    ):
        return "recall", {"query": m[1], "kind": "project"}
    if phrase in (
        "that would make a good video",
        "that would make a good video, actually",
        "that would be a good video",
        "that's a good idea for a video",
        "i'd like to remember that",
    ):
        return "capture_memory", {"body": previous, "kind": "idea", "offer": True}
    if m := re.fullmatch(
        r"(?:save|remember|store|keep|write down|note down|capture|bookmark) (?:that|this|it|what i (?:just )?said|my last (?:message|thought))(?: (?:as|in) (?:my |a |an )?(?:video |game |app )?(\w+))?",
        phrase,
    ):
        return "capture_memory", {
            "body": previous,
            "kind": (m[1] or "note").removesuffix("s"),
        }
    kinds = r"note|idea|project|interest|resource|problem|quote|media|discussion|question|goal|task|decision|preference|thought|link"
    if m := re.fullmatch(
        rf"(?:remember|save|write down|make a note of|capture|jot down|store|note down|add to my (?:vault|notes))"
        rf"(?: (?:(?:this|a|an|my|the|that|new) )?(?:(?:video|game|app) )?({kinds})\b)?(?: that)?[ ,:\-]+(.+)",
        raw,
        re.IGNORECASE | re.DOTALL,
    ):
        kind = (m[1] or "note").lower()
        body = m[2].strip()
        # A question about shared history is not permission to write.
        if (
            not m[1]
            and body.casefold().startswith(
                ("when ", "how ", "where ", "what ", "who ", "why ", "that time ")
            )
            or (raw.endswith("?") and not m[1])
        ):
            return "recall", {"query": body.rstrip("?")}
        if not m[1] and body.startswith(("https://", "http://")):
            kind = "resource"
        return "capture_memory", {
            "body": body,
            "kind": {"link": "resource", "thought": "idea"}.get(kind, kind),
        }
    if phrase in (
        "speak normally",
        "reset speech speed",
        "normal speed",
        "speak at normal speed",
    ):
        return "speech_speed", {"speed": 1.0}
    if m := re.fullmatch(
        r"(?:(?:speak|talk|read|say it|slow down|speed up|you're speaking|you're talking|you are speaking|you are talking) )?(?:a (?:little |bit |little bit ))?(slower|more slowly|faster|too fast|too quickly|too slow|too slowly|slow down|speed up)",
        phrase,
    ):
        return "speech_speed", {
            "delta": 0.1
            if m[1] in ("faster", "too slow", "too slowly", "speed up")
            else -0.1
        }
    if m := re.fullmatch(
        r"(?:set (?:your )?(?:voice|speech) speed to|speak at|read at) (\d(?:\.\d+)?)(?:x| times)?(?: speed)?",
        phrase,
    ):
        return "speech_speed", {"speed": float(m[1])}
    if re.fullmatch(
        r"(?:what|which) (?:episode|video|movie|film|show) (?:is this|am i watching|is playing)",
        phrase,
    ):
        return "media_control", {"command": "status", "target": "video"}
    if phrase in (
        "what's playing",
        "what song is playing",
        "what's playing right now",
        "what am i listening to",
        "what is playing",
        "what song is this",
    ):
        return "media_control", {
            "command": "status",
            "target": "music" if "song" in phrase else "",
        }
    if m := re.fullmatch(
        r"(skip|pause|play|resume|next|previous)(?: (?:my|this|the|current))* (song|music|track|video|movie|media|episode)(?: (?:on|in) ([\w .-]+))?",
        phrase,
    ):
        return "media_control", {
            "command": "skip" if m[1] == "next" else m[1],
            "target": m[3]
            or (
                "music"
                if m[2] in ("music", "song", "track")
                else ""
                if m[2] == "media"
                else "video"
            ),
        }
    if phrase in (
        "replay the last dialogue",
        "replay the last few seconds of audio",
        "play the last dialogue",
        "play back the last dialogue",
    ):
        return "screen", {"command": "listen"}
    if (m := re.fullmatch(r"play (.+)", phrase)) and not m[1].startswith(
        (
            "a game",
            "along",
            "it back",
            "with ",
            "that back",
            "devil",
            "the role",
            "pretend",
            "an example",
        )
    ):
        return "media_control", {"command": "catalogue", "target": m[1][:120]}
    if phrase in (
        "what window am i on",
        "what app am i using",
        "what application am i using",
        "which window is active",
        "what window is active",
    ):
        return "screen", {"command": "identify"}
    if phrase in (
        "stop watching",
        "stop following",
        "stop replay",
        "clear the screen buffer",
        "stop screen capture",
    ):
        return "screen", {"command": "stop"}
    if m := re.fullmatch(
        r"(watch|follow|listen to) (?:this|the current) (?:window|player|video|movie)(?: with (dialogue|audio|transcription|audio and transcription))?",
        phrase,
    ):
        return "screen", {
            "command": "watch",
            "frames": m[1] != "listen to",
            "transcript": m[1] == "listen to"
            or m[2] in ("dialogue", "transcription", "audio and transcription"),
            "audio": m[2] in ("audio", "audio and transcription"),
        }
    if phrase in (
        "watch this window",
        "watch this with me",
        "follow this window",
        "start replay",
        "start screen replay",
        "watch my screen",
        "watch this game",
        "watch this",
    ):
        return "screen", {"command": "watch"}
    if phrase in (
        "take a snapshot",
        "look at my screen",
        "look at this window",
        "capture this window",
        "take a screenshot",
    ):
        return "screen", {"command": "snapshot"}
    if phrase in (
        "what's on my screen",
        "what is on my screen",
        "what am i looking at",
        "what can you see on my screen",
    ) or re.match(
        r"^(?:look at (?:this window|my screen)|on my screen|in this window)[, :]",
        phrase,
    ):
        return "screen", {"command": "inspect", "question": raw}
    if re.fullmatch(r"what did (?:he|she|they) say", phrase) or re.search(
        r"\b(?:just happened|just said|just flew past|just went (?:by|past)|just passed|just drove past|did (?:he|she|they) just say|did i just miss|in the replay|in that scene|\d+ seconds? ago)\b",
        phrase,
    ):
        m = re.search(r"\b(\d+) seconds? ago\b", phrase)
        return "screen", {
            "command": "replay",
            "question": raw,
            "ago": int(m[1]) if m else 0,
        }
    return None
