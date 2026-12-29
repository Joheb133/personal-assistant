"""Session-only speech navigation. Never sends a request to a model."""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

from .identity import without_address

# A second clause following a topic rules out local replay. Keep this separate
# from the request separators that can split a discussion into actions.
_DESKTOP_FOLLOWUP = re.compile(
    r"(?:[,:]\s*|\b(?:and|but|or|so|then|also)\s+)"
    r"(?:then|who|whose|which|what|when|where|why|how|can't|won't|"
    r"(?:can|could|may|might|must|shall|should|will|would|do|does|did|"
    r"am|is|are|was|were|have|has|had)(?:n't)?)\s+\S"
)


def playback_command(text, *, desktop=False):
    phrase = text.casefold().strip(" .?!").replace("’", "'")
    phrase = re.sub(
        r"^(?:(?:can|could|would) you )?(?:please )?", "", without_address(phrase)
    )
    phrase = re.sub(r",? please$", "", phrase)
    if desktop and phrase in {"pause", "resume", "restart", "repeat"}:
        return "restart" if phrase == "repeat" else phrase
    if phrase in {"read all", "read it all", "read the rest", "read the whole answer"}:
        return "all"
    if re.fullmatch(
        r"(?:resume|continue) (?:the |your )?(?:speech|answer|response|reply|speaking|reading|read[ -]aloud)(?:,? yeah)?",
        phrase,
    ):
        return "resume"
    if re.fullmatch(
        r"(?:restart|replay|repeat) (?:the |your )?(?:whole |last )?(?:answer|response|reply|speech)(?: from the (?:start|beginning))?|(?:say|read) (?:that|it) again|repeat (?:that|yourself)",
        phrase,
    ):
        return "restart"
    if phrase in ("pause speech", "pause reading", "stop speaking", "pause the answer"):
        return "pause"
    if match := re.fullmatch(
        r"(?:repeat|replay|say|read) (?:the |your |that )?last (?:(one|two|three|[1-3]) )?(?:sentences?|lines?|part|phrases?)(?: again)?",
        phrase,
    ):
        value = match[1] or "1"
        return "last " + {"one": "1", "two": "2", "three": "3"}.get(value, value)
    if match := re.fullmatch(
        r"(?:repeat|replay|read) (?:the )?(?:part|bit|sentence|section) (?:about|on|with|where you (?:said|mentioned)) (.{1,140})",
        phrase,
    ):
        from .intents import REQUEST_SEPARATOR

        topic = match[1]
        if (
            re.search(r"[.!?](?=\s)|[;…—]", topic)
            or REQUEST_SEPARATOR.search(topic)
            or (desktop and _DESKTOP_FOLLOWUP.search(topic))
        ):
            return None
        return "about " + topic
    return None


@dataclass
class Reply:
    topic: str
    pieces: list[str] = field(default_factory=list)
    cursor: int = 0
    paced: bool = False
    step_start: int = 0
    breaks: list[int] = field(default_factory=list)
    prepared: tuple | None = field(default=None, repr=False, compare=False)
    can_play: Callable[[], bool] | None = field(default=None, repr=False, compare=False)

    @property
    def held(self):
        return self.boundary is not None

    @property
    def boundary(self):
        return next((i for i in self.breaks if i > self.step_start), None)

    def append(self, piece, *, paragraph=False):
        """Only hold when there's actually another idea to speak.

        A paragraph or an example can mark the transition. Keep short related
        sentences together, including a direct answer and its qualification.
        """
        index = len(self.pieces)
        self.pieces.append(piece)
        if not self.paced or not index:
            return
        start = self.breaks[-1] if self.breaks else 0
        words = sum(len(s.split()) for s in self.pieces[start:index])
        example = re.match(
            r"^(?:for (?:example|instance)|imagine|suppose|think of|picture this|"
            r"next(?=,)|the next step|now consider)\b",
            piece,
            re.IGNORECASE,
        )
        complete = re.search(r"""[.!?]["'’”)]*$""", self.pieces[index - 1])
        if words >= 4 and (
            (complete and (paragraph or example or words >= 32)) or words >= 48
        ):
            self.breaks.append(index)

    def release(self, first, command):
        if command == "all":
            self.paced = False
            self.breaks.clear()
        elif self.paced and (command == "restart" or first == self.boundary):
            self.step_start = first

    def sentence(self, index):
        # Kokoro splits long sentences for latency. Keep the fragments together.
        def terminal(i):
            return re.search(r"""[.!?]["'’”)]*$""", self.pieces[i])

        start, end = index, index + 1
        while start and not terminal(start - 1):
            start -= 1
        while end < len(self.pieces) and not terminal(end - 1):
            end += 1
        return start, end

    def span(self, command):
        n = len(self.pieces)
        if not n:
            raise ValueError("No spoken answer to replay yet.")
        if command == "restart":
            return 0, n
        if command in ("resume", "all"):
            if self.cursor >= n:
                raise ValueError("You reached the end. Use Restart or Repeat last.")
            return self.cursor, n
        if re.fullmatch("last [123]", command):
            start, end = self.sentence(max(0, self.cursor - 1))
            for _ in range(int(command[-1]) - 1):
                if start:
                    start, _ = self.sentence(start - 1)
            return start, end
        if command.startswith("about "):
            key = words(command[6:])
            scores = [len(key & words(piece)) for piece in self.pieces]
            if not any(scores):
                raise ValueError("No matching part. Try a word from the answer.")
            start = scores.index(max(scores))
            return self.sentence(start)
        raise ValueError("Unknown playback action.")


def words(text):
    return set(re.findall(r"\w+", text.casefold())) - {
        "the",
        "a",
        "an",
        "for",
        "to",
        "of",
        "it",
        "that",
        "is",
        "in",
        "and",
        "you",
        "me",
        "with",
    }
