"""One microphone turn. No audio, provider, storage or action dependencies."""

import re
from dataclasses import dataclass

from .intents import MIC_STOPS, PRIVACY_STOPS, control_phrase

# Reserve space for the segment that crosses the submission limit. Never
# return an apparently valid prefix of an oversized decoder result.
QUESTION_CHARS = 12_000
RECOVERY_CHARS = 2 * QUESTION_CHARS
HOLD_SECONDS = 30
_HOLD = {
    "give me a moment",
    "give me a minute",
    "give me a second",
    "let me think",
    "let me think out loud",
    "hold that thought",
    "hold this draft",
    "hold the draft",
    "i'm still thinking",
    "i'm not done",
}
_SEND = {
    "i'm done",
    "i am done",
    "i'm done go ahead",
    "i am done go ahead",
    "send it",
    "send the draft",
    "send this draft",
    "send that draft",
}
_DISCARD = {"discard that draft", "discard this draft", "discard the draft"}
_PRESENCE = {
    "are you still there",
    "are you there",
    "are you listening",
    "hear me",
}


def _key(text):
    return re.sub(r"[,.!?\s]+", " ", text.casefold()).strip()


def _pause(text):
    """Return additional frames of quiet, or None for a genuine hold."""
    # Look at a bounded tail, ignoring punctuation on the final word.
    tail = text[-512:].casefold().replace("’", "'").rstrip(" .!?,…")
    clause = re.split(r"[.!?;…]\s+", tail)[-1]
    if re.search(r"\bmy (?:answer|reasoning) is(?: that)?[: ]*$", clause):
        return None
    if re.fullmatch(
        r"(?:please )?(?:save|capture|remember|write down|make a note of)"
        r"(?: (?:a |an |this |the )?(?:note|task|idea|reminder|question|quote|decision))?[: ,]*",
        clause,
    ):
        return None
    if re.search(
        r"\b(?:and|but|because|so|or|if|when|the|to|a|an|with|"
        r"of|about|um|uh|erm|i mean|let me rephrase|what i meant was|"
        r"save|save (?:this|that|it) as|remember to|remind me to)\s*$|[-–—]$",
        clause,
    ):
        return None
    # A purpose clause still needs its consequence. A direct question
    # ending in the very same words does not.
    purpose = re.search(
        r"\b(?:in order )?for (?:the|a|an|my|our|this|that|it|us|me)\b"
        r"[^,;.!?]{0,110}\bto \w+[^,;.!?]{0,100}$",
        clause,
    )
    if (
        purpose
        and not re.search(
            r"\b(?:can|could|does|do|did|is|are|should|would|will|must|might|what|how|why)\b",
            purpose[0],
        )
        and not re.match(
            r"^(?:how|what|when|why|is|are|can|could|does|do|would)\b.{0,70}$",
            clause[: purpose.start()],
        )
    ):
        return None
    if re.match(
        r"^(?:if|unless|although|when|because|in order to)\b", clause
    ) and not re.search(
        r",|\b(?:then|would|should|could|how|why|what|can|will|did|do|does|is|are|was)\b",
        clause,
    ):
        return None
    if re.match(
        r"^(?:i (?:want to|was|think|wonder)|i'm|maybe|suppose|imagine)\b", clause
    ):
        return 35
    return 0


def _join(left, right, overlap):
    """Only a forced audio split replays PCM. Preserve intentional repetition elsewhere."""
    if overlap:
        before, after = left.split(), right.split()
        for n in range(min(6, len(before), len(after)), 0, -1):
            if _key(" ".join(before[-n:])) == _key(" ".join(after[:n])):
                # Prefer the newer reading of the punctuation at the cut.
                left = left.rsplit(None, n)[0] if n < len(before) else ""
                break
    return (left + " " + right).strip()


@dataclass
class SpokenDraft:
    """The client binds source, timestamp and preview to the single onset event."""

    text: str = ""
    explicit: bool = False
    split: bool = False
    delay: int | None = None
    cue: str = ""
    acknowledged: bool = False

    @property
    def active(self):
        return self.explicit or bool(self.text)

    def resume(self):
        self.delay = None
        self.cue = ""

    def accept(self, words, *, cut=False, once=False, playback=False, resumed=False):
        """Only 'voice' may enter ordinary dispatch. A cut is never a handoff."""
        self.resume()
        words = words.strip()
        if not words:
            return "empty", ""
        if not once and not (self.split or cut):
            key = _key(control_phrase(words))
            if control_phrase(words) in MIC_STOPS + PRIVACY_STOPS:
                return "voice", words
            if key in _DISCARD:
                return "discarded", ""
            if key in _HOLD or (self.active and key in _PRESENCE):
                if key in _HOLD:
                    self.explicit = True
                if not self.acknowledged and not resumed:
                    self.cue = "Take your time." if key in _HOLD else "I'm still here."
                return "holding", ""
            if self.active and key in _SEND:
                if self.text and not playback and not resumed:
                    return "voice", self.text
                return "holding", ""
            if self.active and key in {
                "take your time",
                "i'm still here",
                "yes i'm here",
            }:
                return "holding", ""
            if self.active and _key(control_phrase(words.strip(" \"“”‘’'"))) in _SEND:
                # A quoted example is part of the thought, never a handoff.
                resumed = True
        combined = _join(self.text, words, self.split)
        if len(combined) > RECOVERY_CHARS:
            return (
                "failed",
                "Speech too long to recover. Nothing sent. Please start again.",
            )
        self.text, self.split = combined, cut
        if len(self.text) > QUESTION_CHARS:
            return "parked", self.text
        if cut:
            return "holding", ""
        return self.finish(once=once, resumed=resumed)

    def finish(self, *, once=False, resumed=False):
        self.split = False
        if resumed or self.explicit:
            return "holding", ""
        self.delay = 0 if once else _pause(self.text)
        if self.delay == 0:
            return "voice", self.text
        return "holding", ""

    def quiet(self, ticks):
        if self.delay and ticks >= self.delay:
            return "voice", self.text
        if ticks >= HOLD_SECONDS * 50:
            return ("parked", self.text) if self.text else ("discarded", "")
        if self.cue and ticks >= 50:
            self.acknowledged = True
            cue, self.cue = self.cue, ""
            return "ack", cue
        return None
