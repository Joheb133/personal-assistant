"""Local, user-invoked app reference. Neither user text nor notes select a path."""

import re
from functools import cache
from importlib.resources import files
from typing import Literal

from .live_session import LOCAL_TEXT_MODEL, LOCAL_VISION_MODEL

# High-specificity terms win over broader ones (e.g. "model usage").
TOPICS = {
    "usage": r"usage|quota|tokens?|requests? (?:cap|limit)|cost",
    "t3": r"t3(?: code)?|mcp",
    "evidence": r"lesson (?:evidence|history|context)|last discussion|change my mind",
    "privacy": r"private|privacy|shar(?:e|ing)|sent|send(?:ing)?|leaves? my|cloud|data|openai",
    "architecture": r"architecture|built|implemented|written in|electron|python|under the hood|internally",
    "voice": r"mic|microphone|voice|speech|hands[ -]?free|read aloud|listening|wake word|hey jarvis",
    "models": r"models?|llm|provider|ollama|chatgpt|gpt|running on|offline",
    "vault": r"vault|search|retriev\w*|look up|find|index\w*",
    "memory": r"memor(?:y|ies)|remember\w*|forget|stor(?:e|ing)|sav(?:e|ing)|notes?|chats?|conversations?",
    "study": r"study along|follow along|bookmarks?|detours?|back to (?:it|lesson)",
    "lessons": r"lessons?|subjects?|start learning",
    "teaching": r"teach\w*|tutor\w*|quizz?\w*|feedback|learning",
    "settings": r"settings|configured|configuration|preferences",
    "limits": r"limits|limitations|permissions|access|control|can't|cannot|computer|files?|screen",
    "guide": r"self[ -]?aware|aware of|about (?:yourself|itself)|documentation|built[ -]in guide",
    "overview": r"overview|yourself|itself|learn to use you|(?:who|what) (?:are you|is luna)$|how (?:do you|does (?:luna|this app|the app)) work(?: exactly)?$",
}
Topic = Literal[*TOPICS, "unknown"]


# Don't claim a lesson question merely because it mentions a model or memory.
_GUIDE = re.compile(
    r"(?:(?:search|check|look in) (?:your|the|luna's) (?:docs|documentation|guide)(?: for)?|"
    r"app help(?: with| on)?|help (?:with|on) (?:luna|the app))\b[ :,-]*"
)
_CONTROL = re.compile(
    r"how (?:do|can) i learn to use you|"
    r"(?:how (?:do|can) i|can i) (?:save|find|search|look up) (?:a |my |the )?(?:notes?|vault)|"
    r"(?:can i use you|can you work|work) offline|"
    r"how (?:do|can) i (?:start|open|resume|continue|begin|use|get back to|set up|"
    r"change|switch|turn (?:on|off)|enable|disable|pause|manage|review|remove|check|see|track) "
    r"(?:(?:a|an|the|my|new|saved|your|previous) )*"
    r"(?:lessons?|lesson (?:evidence|history|context)|mic|microphone|voice|read aloud|"
    r"hands[ -]?free|review speech|memory|private session|related notes|assistant models?|"
    r"usage|model|provider)(?: here)?"
)
# Only accept "you" questions about an app operation. A learner might also
# ask "How do you work out speed?" or "How do you decide which theorem to use?"
_ABOUT_YOU = re.compile(
    r"(?:how (?:do|can|would|are|were)|why do|do|are|what (?:do|can|are)|where do) you "
)
_BEHAVIOUR = re.compile(
    r"work(?: exactly)?$|work (?:under|internally|offline)|have access to|"
    r"(?:decide|choose) (?:what|which|when|how) .{0,32}\b(?:remember|save|keep|store|models?|notes?|teach|share)\b|"
    r"teach(?: me)?$|built|implemented|listening|running on|configured|"
    r"using (?:a |the )?(?:cloud|local|chatgpt|ollama)"
)
_CONTEXT = re.compile(
    r"(?:use|search|store|save|share|send|remember|retrieve|access|read|handle|keep|connect to|"
    r"track|see|learn from|control|find|forget|sending|sharing) "
    r"(?:(?:my|our|the|a|this|your|any|related|personal) ){0,2}"
    r"(?:notes?|vault|memory|data|conversations?|discussions?|chats?|messages?|files?|"
    r"computer|screen|microphone|information|settings|tokens?|models?|privacy|t3|mcp)\b"
)
_SESSION = re.compile(
    r"(?:is (?:the|this) app|are you) (?:self[ -]?aware|aware of how (?:it works|you work))\b|"
    r"(?:can i ask you|how do you know|what do you know) (?:questions )?about yourself$|"
    r"(?:is (?:my|the) (?:mic|microphone|voice|read aloud) (?:on|off)|what happens to my data)$|"
    r"(?:access|control|have access to) my (?:computer|files|screen)$|"
    r"(?:who|what) are you$|what (?:can't|cannot) you do|"
    r"(?:what|which) (?:ai |language |discussion |quick |local )?"
    r"(?:model|llm|provider|tools?|capabilities|permissions) (?:do|are|can) you\b|"
    r"how (?:much|many) (?:of my )?(?:tokens?|quota|usage|requests?) .{0,25}\b(?:you|used|left)\b|"
    r"(?:what|which) (?:tools|commands|capabilities) are available\b|"
    r"what (?:is|are) my (?:current |selected )?(?:model|provider|voice settings|usage|quota)$|"
    r"(?:what|which) (?:is|are) your (?:system prompt|source code|version)\b|"
    r"(?:what|which) version (?:are you|do you use)\b"
)


def _lookup(phrase, *, prefix=False):
    match = re.match if prefix else re.search
    if match(r"\b(?:tools|capabilities|commands)\b", phrase):
        return "tools"
    for topic, words in TOPICS.items():
        if match(rf"\b(?:{words})\b", phrase):
            return topic
    return "unknown"


def topic_for(phrase):
    """Match one direct question. Never turn examples or mixed requests into help."""
    if len(phrase) > 240 or re.search(
        r'[;?!\n"“”]|[.] |\b(?:and|then) (?:please |can you )?'
        r"(?:save|find|tell|explain|show|teach|what|how)\b",
        phrase,
    ):
        return None
    phrase = re.sub(r"^what's ", "what is ", phrase)
    if explicit := _GUIDE.match(phrase):
        query = phrase[explicit.end() :]
        topic = _lookup(query)
        if topic == "unknown" and len(query) >= 3:
            # Also find a unique literal control or phrase in the shipped text.
            found = [
                key for key, text in _sections().items() if query in text.casefold()
            ]
            if len(found) == 1 and found[0] in TOPICS:
                return found[0]
        return topic
    if _CONTROL.fullmatch(phrase) or _SESSION.match(phrase):
        return _lookup(phrase)
    if question := _ABOUT_YOU.match(phrase):
        subject = phrase[question.end() :]
        if _BEHAVIOUR.match(subject) or _CONTEXT.match(subject):
            return _lookup(phrase)
    if not re.match(
        r"^(?:how|what|where|why|which|do|does|are|is|who|explain|describe|tell me about|show me)\b",
        phrase,
    ):
        return None
    if (
        re.search(r"\b(?:luna|this app|study along)\b", phrase)
        or phrase == "how does the app work"
    ):
        return _lookup(phrase)
    if re.fullmatch(
        r"(?:explain|describe|tell me about) (?:how you work|yourself)", phrase
    ):
        return "overview"
    if re.match(
        r"(?:how (?:do|does)|what (?:is|are)|which (?:is|are)|is|are|explain|describe|tell me about|show me) your ",
        phrase,
    ):
        subject = re.sub(
            r"^(?:current|active|available|own|default|quick|main|language) ",
            "",
            phrase.split("your ", 1)[1],
        )
        topic = _lookup(subject, prefix=True)
        if topic not in ("unknown", "overview"):
            return topic
    return None


@cache
def _sections():
    try:
        guide = files("brain").joinpath("guide.md").read_text(encoding="utf-8")
        return dict(section.split("\n", 1) for section in guide.split("\n## ")[1:])
    except (OSError, UnicodeError, ValueError):
        return {}


def answer(topic, client):
    section = _sections().get(topic, "").strip()
    for line in section.splitlines():
        if line.startswith(client.title() + ": "):
            return line.split(": ", 1)[1]
    if "\n" not in section and section:
        return section
    return (
        "I couldn't open that part of my guide. Try “List capabilities” for live help."
    )


def _models(ui, study):
    if study and not ui.cloud:
        return (
            f"Study Along is configured for local text ({LOCAL_TEXT_MODEL}) "
            f"and frames ({LOCAL_VISION_MODEL}). I haven't checked whether they're installed."
        )
    chat = ui.cloud if study else ui.text_chat or ui.chat
    if chat is None:
        return "There's no discussion model selected in this session. Local tools still work."
    route = "ChatGPT plan" if ui.cloud else "local"
    text = f"This session uses {chat.model} for discussion ({route})."
    if quick := getattr(chat, "quick", None):
        text += f" The quick model is {quick}."
    if not study and ui.chat and ui.chat is not chat and ui.chat.supports_images:
        text += f" Images use {ui.chat.model}."
    return text


def display(result, ui, *, study=False):
    """Add only the requested live fields on the client thread, after dispatch."""
    if result.name != "help" or not (topic := result.data.get("topic")):
        return result.text
    facts = []
    if topic in ("models", "settings", "privacy"):
        facts.append(_models(ui, study))
    if not study and topic in ("models", "settings") and getattr(ui, "practice", False):
        facts.append(
            "Model selection is disabled in practice. Reopen with Start Assistant to change it."
        )
    if topic in ("voice", "settings"):
        read = ui.read_aloud if study else ui.speak.get()
        mode = {
            "chat": "hands-free",
            "wake": "Hey Jarvis",
            "conversation": "Jarvis with follow-ups",
            "once": "one question",
        }.get(ui.mic_mode, "off")
        facts.append(
            f"The microphone is set to {mode}. Read aloud is {'on' if read else 'off'}."
        )
        if study:
            facts.append(f"Lesson mode is {ui.selected_mode or ui.activity.mode}.")
        else:
            facts.append(f"Review speech is {'on' if ui.review.get() else 'off'}.")
    if not study and topic in ("memory", "settings", "privacy"):
        if ui.actions.private:
            facts.append("This desktop session is private.")
        if ui.memory_paused:
            facts.append("Vault discussion memory is paused.")
        facts.append(
            f"Discuss with related notes is {'on' if ui.add_memories.get() else 'off'}."
        )
    if topic == "usage":
        meter = getattr(ui.budget, "usage", None) if study else ui.plan_usage
        if not ui.cloud:
            meter = None
        facts.append(
            meter.display()[0] if meter else "No plan counters are available here."
        )
    return " ".join([*facts, result.text])
