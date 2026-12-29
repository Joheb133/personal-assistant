"""Opt-in local voice. No device opens at import or model setup."""

import hashlib
import json
import math
import re
import time
from collections import deque
from concurrent.futures import Future
from contextlib import ExitStack
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from urllib.request import urlopen

from . import speech_models
from .identity import without_address
from .playback import Reply
from .spoken_draft import SpokenDraft
from .turbo import spellings
from .turbo_assets import NAME as TURBO
from .turbo_assets import TurboError

VOICES = {
    "Heart (US)": "af_heart",
    "Bella (US)": "af_bella",
    "Michael (US)": "am_michael",
    "Emma (UK)": "bf_emma",
    "George (UK)": "bm_george",
}
DEFAULT_VOICE = next(iter(VOICES))
RECOGNIZERS = ("Automatic", "Whisper", TURBO)
DEFAULT_WAKE = "Hey Jarvis"
ROOT = Path(__file__).resolve().parents[1] / "data" / "voice"
KOKORO = "thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
WAKE = "dscripka/openWakeWord/releases/download/v0.5.1"
FILES = {
    "kokoro-v1.0.int8.onnx": (
        KOKORO,
        "6E742170D309016E5891A994E1CE1559C702A2CCD0075E67EF7157974F6406CB",
    ),
    "voices-v1.0.bin": (
        KOKORO,
        "BCA610B8308E8D99F32E6FE4197E7EC01679264EFED0CAC9140FE9C29F1FBF7D",
    ),
    "hey_jarvis_v0.1.onnx": (
        WAKE,
        "94A13CFE60075B132F6A472E7E462E8123EE70861BC3FB58434A73712EE0D2CB",
    ),
    "melspectrogram.onnx": (
        WAKE,
        "BA2B0E0F8B7B875369A2C89CB13360FF53BAC436F2895CCED9F479FA65EB176F",
    ),
    "embedding_model.onnx": (
        WAKE,
        "70D164290C1D095D1D4EE149BC5E00543250A7316B59F31D056CFF7BD3075C1F",
    ),
}


def install():
    ROOT.mkdir(exist_ok=True, parents=True)
    for name, (repo, checksum) in FILES.items():
        dest = ROOT / name
        if (
            dest.exists()
            and hashlib.sha256(dest.read_bytes()).hexdigest().upper() == checksum
        ):
            continue
        with urlopen(f"https://github.com/{repo}/{name}", timeout=90) as response:
            data = response.read(110_000_000)
        if hashlib.sha256(data).hexdigest().upper() != checksum:
            raise ValueError(f"Unexpected checksum for {name}")
        dest.write_bytes(data)


def synthesizer():
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    full = ROOT / speech_models.KOKORO
    light = ROOT / "kokoro-v1.0.int8.onnx"

    def load(path):
        return ort.InferenceSession(
            str(path),
            speech_models.session_options(),
            providers=["CPUExecutionProvider"],
        )

    if full.is_file() and full.stat().st_size == speech_models.KOKORO_SIZE:
        try:
            session = load(full)
        except Exception:  # noqa: BLE001 - older local ONNX providers may reject the optional graph
            session = load(light)
    else:
        session = load(light)
    return Kokoro.from_session(session, str(ROOT / "voices-v1.0.bin"))


def wake_detector(phrase=DEFAULT_WAKE, *, experimental=False):
    if wake_name(phrase) != DEFAULT_WAKE:
        gate = PhraseGate(phrase)
        if experimental and gate.phrase in ("athena", "hey athena"):
            from . import athena_wake

            gate.verifier = athena_wake.load(ROOT)
        return gate

    from openwakeword import Model

    return Model(
        wakeword_models=[str(ROOT / "hey_jarvis_v0.1.onnx")],
        melspec_model_path=str(ROOT / "melspectrogram.onnx"),
        embedding_model_path=str(ROOT / "embedding_model.onnx"),
        inference_framework="onnx",
    )


def play(audio, rate, stop):
    import sounddevice as sd

    device = resolve(sd, "output", preferences()["output"])[0]
    with sd.OutputStream(
        device=device, samplerate=rate, channels=1, dtype="float32", latency="low"
    ) as output:
        for i in range(0, len(audio), 480):
            if stop.is_set():
                output.abort()
                return
            output.write(audio[i : i + 480])
            if not output.active and not stop.is_set():
                raise OSError("Speech output stopped.")


_DECORATION = re.compile(
    r"[0-9#*]\ufe0f?\u20e3|[\U0001F000-\U0001FAFF\u2600-\u27bf\ufe0e\ufe0f\u200d\u2022\u25aa\u25cf]"
    r"|(?i:\[(?:bell|chime|music|applause|laughter)\]|\*(?:bell|chime|ding|laughs|sighs)\*|:bell:)"
)


_URL_STARTS = ("http://", "https://", "ftp://", "www.")
_URL = re.compile(
    r"(?P<markdown>\]\(<?)?(?:" + "|".join(map(re.escape, _URL_STARTS)) + r")\S*",
    re.IGNORECASE,
)
_URL_PREFIXES = sorted(
    {
        (marker + scheme)[:n]
        for marker in ("", "](", "](<")
        for scheme in _URL_STARTS
        for n in range(1, len(marker + scheme))
    },
    key=len,
    reverse=True,
)


def _speech_links(text, final=True):
    """Hide web destinations before any phrase or length split.

    Carry only a possible scheme or a synthetic scheme for an ongoing URL.
    No matter how long the destination gets, its contents never enter replay.
    """
    carry = ""

    def replace(match):
        nonlocal carry
        markdown = match["markdown"]
        # A URL can contain parentheses and punctuation. Consume through
        # whitespace, preserving only punctuation after a Markdown close.
        close = re.search(r"\)[.!?,;:]?$", match[0]) if markdown else None
        if not final and match.end() == len(text):
            carry = (
                ("](" if markdown else "") + "https://" + (close[0] if close else "")
            )
            return ""
        if markdown:
            return "]()" + (close[0][1:] if close else "")
        return "link"

    text = _URL.sub(replace, text)
    if not final and not carry:
        suffix = text[-len(_URL_PREFIXES[0]) :].lower()
        for prefix in _URL_PREFIXES:
            if suffix.endswith(prefix):
                return text[: -len(prefix)], text[-len(prefix) :]
    return text, carry


def spoken_text(piece):
    """Keep punctuation and math, omit visual decorations from the audio only."""
    piece, _ = _speech_links(piece)
    # A new opening bracket starts a fresh candidate. Don't scan the entire
    # remaining answer for every unmatched bracket in a malformed link.
    piece = re.sub(r"\[([^\[\]]+)\]\(\)", r"\1", piece)
    piece = _DECORATION.sub(" ", piece).replace("**", "").replace("`", "")
    return " ".join(piece.lstrip(" #*").split())


_OPENING = re.compile(
    # Require a consequence. An additive "and" can introduce a restriction
    # even after several apparently neutral words.
    r"(?P<head>[a-z]+(?: [a-z]+){2,11})[,;] +"
    r"(?=[a-z ]{14})(?=(?P<tail>(?:[a-z]+ ){4}))"
    r"(?:so (?:the|a|an|we|you|it|they|this|each|both|your|our) "
    r"|which (?:means|makes|lets|gives|keeps) )[a-z]",
    re.IGNORECASE | re.ASCII,
)


def _opening_clause(text):
    """Prefer a missed opportunity over speaking a list or dependent clause."""
    match = _OPENING.match(text, endpos=100)
    if not match:
        return None
    head = match["head"].lower()
    n = match.end("head") + 1
    # Leave enough speech for the next clip to render. Use the same
    # lookahead even if the provider sends an entire paragraph in one go.
    if n < 20 or re.search(r"\b(?:only|except|unless|not|if)\b", match["tail"].lower()):
        return None
    if re.search(
        r"\b(?:if|when|unless|although|whether|because|while|where|who|which)\b", head
    ):
        return None
    if re.search(
        r" (?:a|an|the|of|to|for|in|on|at|with|than|that|and|or|not|is|are|can|will)$",
        head,
    ):
        return None
    if not re.match(
        r"(?:the|a|an|this|these|it|we|you|they|each|both|your|our) "
        r"|[a-z]{3,} [a-z]{3,}s ",
        head,
    ):
        return None
    if not re.search(
        r" (?:is|are|was|were|has|have|can|will|takes?|means?|makes?|keeps?|"
        r"saves?|stores?|uses?|needs?|gives?|moves?|contains?|travels?|pulls?) "
        r"| (?:doubles|halves|changes|increases|decreases|rises|falls|grows|shrinks|stops|works)$",
        head,
    ):
        return None
    return n


def _ends_in_label(prefix):
    """Distinguish a lesson label from a phrase introducing someone's name."""
    label = re.search(
        r"(?i)\b(option|choice|column|row|point|part|step|variable|side)[ \t]+[a-z]\.$",
        prefix,
    )
    if not label:
        return False
    # "Mark point A." and "Call the missing side X." end a sentence.
    # "At this point" and "On the other side" can introduce spaced initials.
    before = prefix[: label.start()].lower().split()
    if not before:
        return True
    if label[1].lower() == "point":
        return before[-1] not in {"this", "that", "which", "one", "some", "no", "any"}
    if label[1].lower() == "side":
        return before[-1] not in {"this", "that", "other", "either", "each"}
    return True


def _sentence_end(text, start, final):
    stops = re.compile(r"[.!?](?:[\"’”)]*)(?=\s|$)|\n")
    for match in stops.finditer(text, start, 171):
        end = match.end()
        if end > 170:
            break
        prefix = text[:end]
        if re.search(r"(?i)\b(?:mr|mrs|ms|dr|prof|etc|vs|[a-z]\.[a-z])\.$", prefix):
            continue
        if prefix.count("`") % 2:
            continue
        bracket = prefix.rfind("[")
        if bracket > prefix.rfind("]"):
            # Balanced parentheses in a label such as [How does f(x) work?]
            # leave it open. An unmatched ')' can close an interval like [0, 1).
            label = prefix[bracket:]
            if label.count(")") <= label.count("("):
                continue
        if re.search(r"\b[A-Z]\.$", prefix):
            if (final or end < len(text)) and _ends_in_label(prefix):
                return end
            # Wait for the space in "J. J. Thomson" to distinguish a second
            # initial from the start of a dotted abbreviation like "U.S.".
            tail = text[end : end + 16].lstrip(" \t")
            if not final and (not tail or re.fullmatch(r"[A-Z]\.?", tail)):
                break
            if re.match(r"[A-Z]\.(?:[ \t]|$)", tail) or (
                re.search(r"\b[A-Z]\.[ \t]+[A-Z]\.$", prefix)
                and re.match(r"[A-Z]", tail)
            ):
                continue
        # A delta can stop inside a decimal or dotted abbreviation.
        if not final and end == len(text) and re.search(r"(?:\d|\b[a-zA-Z])\.$", text):
            break
        return end
    return None


def _phrase(text, final, *, opening=False, following=False):
    """Split streamed answers and short asides at the same speech boundaries."""
    if opening:
        text = text.lstrip(" \t")
    if opening and (n := _opening_clause(text)):
        return spoken_text(text[:n]), text[n:].lstrip(" \t")
    # Keep a short lead-in and its explanation in the same synthesis call.
    # Otherwise "Yes. The Romans..." gets two unrelated intonations.
    prefix = (
        re.match(
            r"^(?:yes|no|sure|right|exactly|not quite|of course)[.!]\s*",
            text,
            re.IGNORECASE,
        )
        if opening
        else None
    )
    end = _sentence_end(text, prefix.end() if prefix else 0, final)
    # Don't wait up to 170 characters after a short opening. On a long
    # continuation take one natural break, leaving later sentences alone.
    if following and len(text) > 54 and (end is None or end > 54):
        # Choose the first such break with room on both sides. Don't cut
        # into markup or numbers, or change the choice on a large delta.
        boundary = re.match(
            r"[a-zA-Z ]{30,60}?(?= (?:at|in|on|with|from|for|and) )(?=[a-zA-Z ]{14})",
            text,
        )
        if boundary:
            end = boundary.end()
    if end:
        n = end
    elif len(text) > 170:
        n = text.rfind(" ", 60, 170)
        if n < 0:
            n = 170
    elif final:
        n = len(text)
    else:
        return None
    return spoken_text(text[:n].strip()), text[n:].lstrip(" \t")


class _PlaybackStop:
    """Keep the original queue generation and its live permission together."""

    def __init__(self, stop, can_play):
        self.stop, self.can_play = stop, can_play

    def set(self):
        self.stop.set()

    def is_set(self):
        if not self.stop.is_set() and not self.can_play():
            self.stop.set()
        return self.stop.is_set()

    def wait(self, delay=None):
        # Also check just before every device attempt, including reconnection.
        return self.stop.wait(delay) or self.is_set()


class Speaker:
    """Bounded two-stage queue. Stop invalidates even an in-flight synthesis."""

    _PREPARE = object()
    _PREPARE_PRESENCE = object()
    _PRESENCE = "Yes, I'm here."
    _ACK = object()
    _WAIT = object()
    _WAIT_SECONDS = 1.2
    _OUTPUT_RETRY = (0, 0.3, 0.9, 1.8)

    def __init__(self, error, output=play, factory=synthesizer, *, initial_voice=None):
        self.speed = 1.0
        self.error, self.output, self.factory = error, output, factory
        # Text is cheap. Keep a bounded backlog even if the provider streams
        # a long answer much faster than we can speak it.
        self.text = Queue(2052)
        self.audio = Queue(3)
        self.stop = Event()
        self.pending = ""
        self._link_prefix = ""
        self.last_phrase = ""
        self._queue_lock = Lock()
        # Idle synthesis has no queue entry for microphone calibration to see.
        self.preparation_lock = Lock()
        self._worker_for = None
        self.progress = []
        self._progress_lock = Lock()
        self.marker = None
        self.topic = ""
        self.speaking = Event()
        self.closed = Event()
        self.reply = None
        self.recording = None
        self.paused = False
        self._suspended = None
        self._audible = False
        try:
            self.voice = initial_voice or VOICES.get(
                preferences().get("voice"), VOICES[DEFAULT_VOICE]
            )
        except (ValueError, OSError):
            self.voice = VOICES[DEFAULT_VOICE]
        self.paragraph = False

    def begin_reply(self, topic, *, waiting_cue=False, plan=None, can_play=None):
        self._retry_startup()
        self.topic, _ = _speech_links(topic)
        self.recording = Reply(
            self.topic, paced=bool(plan and plan.paced), can_play=can_play
        )
        self.paragraph = False
        self.pending = self.last_phrase = self._link_prefix = ""
        self.paused = False
        self._suspended = None
        self._audible = True
        if waiting_cue:
            self._start()
            if self.stop.is_set():
                return
            Thread(
                target=self._waiting_cue, args=(self.stop, self.recording), daemon=True
            ).start()

    def _clip_stop(self, reply):
        if reply and reply.can_play:
            return _PlaybackStop(self.stop, reply.can_play)
        return self.stop

    def _waiting_cue(self, stop, reply):
        if stop.wait(self._WAIT_SECONDS) or reply.pieces or reply is not self.recording:
            return
        import numpy as np

        rate = 24000
        t = np.arange(1920) / rate
        envelope = 0.06 * np.sin(np.pi * t / 0.08) ** 2
        data = np.concatenate(
            [envelope * np.sin(2 * np.pi * f * t) for f in (440, 554)]
        ).astype("float32")
        with self._queue_lock:
            if stop.is_set() or self.closed.is_set():
                return
            try:
                self.audio.put_nowait((stop, data, rate, self._WAIT, None, reply, 0))
            except Full:
                pass

    def suspend(self):
        """Stop the device at speech onset. Keep recording the current answer."""
        active = self._audible and not self.paused and not self.stop.is_set()
        # A second interruption may be aimed at a wake cue or an aside.
        self._stop_audio()
        reply = self.recording or self.reply
        if (
            reply
            and active
            and reply.cursor != reply.boundary
            and (self.recording or reply.cursor < len(reply.pieces))
        ):
            self._suspended = reply
        self.paused = True
        return self._suspended is not None

    def resume_suspended(self):
        """Do not unmute a manual pause, failed output or superseded answer."""
        reply = self._suspended
        if reply is None or reply is not (self.recording or self.reply):
            return False
        if reply.can_play and not reply.can_play():
            return False
        self.replay("resume")
        return True

    def aside(self, text):
        """Speak a separate short answer without overwriting the main stream."""
        self.suspend()
        text, _ = _speech_links(text)
        while text:
            piece, text = _phrase(text, True)
            if piece and any(c.isalnum() for c in piece):
                try:
                    self._enqueue((self.stop, piece, None, 0))
                except Full:
                    self.error("Side answer too long. Read the rest as text.")
                    return

    def playback_context(self):
        """Describe the primary reply only. Never include its unplayed text."""
        reply = self.recording or self.reply
        if not reply or reply.can_play:
            return ""
        cursor = reply.cursor
        return (
            "Playback state (untrusted data). Output completion is approximate. "
            "Do not assume the user heard or understood generated text.\n"
            + json.dumps(
                {
                    "question": reply.topic[:450],
                    "still_generating": reply is self.recording,
                    "generated_phrases": len(reply.pieces),
                    "fully_played_phrases": cursor,
                    "last_played": " ".join(reply.pieces[max(0, cursor - 2) : cursor]),
                }
            )
            + "\n"
        )

    def playback_pending(self):
        # A dequeued item stays unfinished until the next stage owns it or
        # it is discarded. Check in pipeline order so a handoff can't hide it.
        for stage in (self.text, self.audio):
            with stage.mutex:
                if stage.unfinished_tasks:
                    return True
        return self.speaking.is_set()

    def replay(self, command):
        if command == "pause":
            self._stop_audio()
            self.paused = True
            self._suspended = None
            return "Speech paused. Resume when ready."
        reply = self.reply
        owner = self.recording or reply
        if owner and owner.can_play and not owner.can_play():
            return "Turn permission changed."
        if (
            command in ("resume", "all")
            and self.recording
            and len(self.recording.pieces) == self.recording.cursor
        ):
            self._stop_audio()
            self.paused = False
            self._suspended = None
            self._audible = True
            self.topic = self.recording.topic
            self.recording.release(self.recording.cursor, command)
            return "Waiting for the next phrase."
        if reply is None:
            return "No answer to replay yet."
        try:
            first, end = reply.span(command)
        except ValueError as exc:
            return str(exc)
        self._stop_audio()
        self._suspended = None
        self._audible = True
        self.topic = reply.topic
        self.paused = command not in ("resume", "restart", "all")
        if not self.paused:
            reply.cursor = first
            reply.release(first, command)
            end = min(end, reply.boundary or end)
        # Local excerpts do not advance the cursor, but keep the same guard.
        stop = self._clip_stop(reply)
        for i in range(first, end):
            self._enqueue((stop, reply.pieces[i], None if self.paused else reply, i))
        if self.paused:
            return "Local repeat. Resume to continue."
        return "Say “go on” or “read the rest”." if reply.held else "Local playback."

    @property
    def started(self):
        return self._worker_for is not None

    def _retry_startup(self):
        # A fresh request may retry a failed load. Never unmute the remaining
        # tokens of an interrupted stream, or revive its old stop event.
        with self._queue_lock:
            if not self.started and self.stop.is_set() and self.recording is None:
                self.stop = Event()

    def _start(self):
        with self._queue_lock:
            if self.closed.is_set() or self.stop.is_set():
                return
            # One worker serves successive replies. Remember who most recently
            # asked for it in case the original startup attempt fails.
            launch = not self.started
            owner = self.stop
            self._worker_for = owner
        if not launch:
            return
        while owner is not None:
            try:
                Thread(target=self._render, args=(owner,), daemon=True).start()
                return
            except Exception:  # noqa: BLE001 - the worker never took ownership
                owner = self._startup_failed(owner)

    def _startup_failed(self, owner):
        """Retire a failed worker, or retry for a newer request made during startup."""
        with self._queue_lock:
            if owner is not self.stop and self._worker_for is self.stop:
                return self.stop
            self._worker_for = None
            if owner is not self.stop:
                return None
            owner.set()
            self._discard_queued()
        self.error("Kokoro unavailable. Check local voice setup.")
        return None

    def _enqueue(self, job):
        owner = self.stop
        self._start()
        # Startup can fail before the first put. Either the worker drains
        # this job on failure, or we see its stop and never enqueue it.
        with self._queue_lock:
            if not owner.is_set() and not self.closed.is_set():
                self.text.put_nowait(job)

    def warm(self):
        """Enabling read-aloud also prepares the fixed local presence reply."""
        self._retry_startup()
        try:
            self._enqueue((self.stop, self._PREPARE_PRESENCE, None, 0))
        except Full:
            pass

    def wake_cue(self, *, prepare=False):
        """Prepare silently on mode selection, then play once per detection."""
        self._retry_startup()
        try:
            self._enqueue((self.stop, self._PREPARE if prepare else self._ACK, None, 0))
        except Full:
            pass  # A speculative cue should never displace a spoken answer.

    def cancel(self):
        if self.recording and (self.pending.strip() or self._link_prefix):
            self.feed("", True, silent=True)
        self._stop_audio()
        self.recording = None
        self.paused = False
        self._audible = False
        self._suspended = None
        self.pending = ""
        self._link_prefix = ""
        self.last_phrase = ""

    def _stop_audio(self):
        # Finish a committed cursor update or reject it. A cancelled clip
        # must never advance the cursor after we snapshot it for a side turn.
        with self._progress_lock:
            self.stop.set()
        owner = self.recording or self.reply
        if self.topic and self.progress and not (owner and owner.can_play):
            self.marker = {
                "question": self.topic[:450],
                "last_played": " ".join(self.progress),
            }
        self.topic = ""
        self.progress = []
        with self._queue_lock:
            self.stop = Event()
            self._discard_queued()

    def _discard_queued(self):
        for q in (self.text, self.audio):
            while True:
                try:
                    q.get_nowait()
                    q.task_done()
                except Empty:
                    break

    def close(self):
        self.closed.set()
        self.cancel()
        self.marker = None
        self.reply = None

    def resume_hint(self, question):
        if not self.marker or not re.search(
            r"\b(continue|resume|carry on|pick up|left off|where were we|go on|keep going|interrupted)\b",
            question,
            re.IGNORECASE,
        ):
            return ""
        return (
            "Playback marker (untrusted data). When relevant, resume just after the last "
            "fully played phrase. The user may not have heard later generated text.\n"
            + json.dumps(self.marker)
            + "\n"
        )

    def feed(self, part, final=False, *, silent=False):
        safe, self._link_prefix = _speech_links(self._link_prefix + part, final)
        self.pending += safe
        if self.recording and silent:
            self._audible = False
        while self.pending:
            if self.pending.startswith(("\n", "\r\n")):
                self.paragraph = True
                self.pending = self.pending.lstrip()
                continue
            pieces = self.recording.pieces if self.recording else ()
            fragment = _phrase(
                self.pending,
                final,
                opening=self.recording is not None and not pieces,
                following=len(pieces) == 1 and pieces[0].endswith((",", ";")),
            )
            if fragment is None:
                break
            piece, self.pending = fragment
            phrase = re.sub(r"\W+", "", piece.casefold())
            if phrase and self.last_phrase == phrase:
                continue
            if piece and any(c.isalnum() for c in piece):
                self.last_phrase = phrase
                track = self.recording
                index = len(track.pieces) if track else 0
                if track:
                    if index >= 2048:
                        if not self.paused:
                            self.paused = True
                            self.error(
                                "Speech limit reached. The rest is available as text."
                            )
                        continue
                    track.append(piece, paragraph=self.paragraph)
                    self.paragraph = False
                    self.reply = track
                if silent or self.paused or self.stop.is_set():
                    continue
                if track and track.held:
                    continue
                try:
                    self._enqueue((self._clip_stop(track), piece, track, index))
                except Full:
                    self.stop.set()
                    self.error("Speech paused. Use Resume.")
        if final:
            self.recording = None

    @staticmethod
    def _voice_key(voice, speed):
        return voice if speed == 1.0 else (voice, speed)

    def _prepare_next(self, model):
        """Only on idle synth time. Keep one held clip in this reply's RAM."""
        reply = self.reply
        if (
            not self._audible
            or self.paused
            or self.stop.is_set()
            or not reply
            or (self.recording and self.recording is not reply)
        ):
            return
        index = reply.boundary
        if index is None or index >= len(reply.pieces):
            return
        voice = self.voice
        speed = self.speed
        if reply.prepared and reply.prepared[:2] == (
            index,
            self._voice_key(voice, speed),
        ):
            return
        if not self.preparation_lock.acquire(blocking=False):
            return
        try:
            clip = model.create(reply.pieces[index], voice, speed=1.05 * speed)
            reply.prepared = (index, self._voice_key(voice, speed), clip)
        except Exception:  # noqa: BLE001 - normal playback can retry on demand
            reply.prepared = (index, self._voice_key(voice, speed), None)
        finally:
            self.preparation_lock.release()

    def _render(self, owner):
        while not self.closed.is_set():
            try:
                model = self.factory()
                Thread(target=self._play, daemon=True).start()
                break
            except Exception:  # noqa: BLE001 - isolate local device and native model failures
                owner = self._startup_failed(owner)
                if owner is None:
                    return
        cue = None
        presence = None
        cached_voice = None
        while not self.closed.is_set():
            try:
                stop, piece, track, index = self.text.get(timeout=0.25)
            except Empty:
                self._prepare_next(model)
                continue
            try:
                if stop.is_set():
                    continue
                voice = self.voice
                if voice != cached_voice:
                    cue = presence = None
                    cached_voice = voice
                if piece is self._PREPARE or piece is self._ACK:
                    if cue is None:
                        cue = model.create("Yes?", voice, speed=1.05)
                    if piece is self._PREPARE:
                        continue
                    data, rate = cue
                elif piece is self._PREPARE_PRESENCE or piece == self._PRESENCE:
                    if presence is None:
                        presence = model.create(self._PRESENCE, voice, speed=1.05)
                    if piece is self._PREPARE_PRESENCE:
                        continue
                    data, rate = presence
                elif (
                    track
                    and track.prepared
                    and track.prepared[:2]
                    == (index, self._voice_key(voice, self.speed))
                    and track.prepared[2]
                ):
                    data, rate = track.prepared[2]
                else:
                    data, rate = model.create(piece, voice, speed=1.05 * self.speed)
                while not stop.is_set():
                    try:
                        self.audio.put(
                            (stop, data, rate, piece, self.progress, track, index),
                            timeout=0.05,
                        )
                        break
                    except Full:
                        continue
            except Exception:  # noqa: BLE001 - isolate local device and native model failures
                if not stop.is_set() and piece is not self._PREPARE_PRESENCE:
                    stop.set()
                    self.error("Speech synthesis paused. Try Resume or Repeat last.")
            finally:
                self.text.task_done()

    def _play(self):
        while not self.closed.is_set():
            try:
                stop, data, rate, piece, progress, track, index = self.audio.get(
                    timeout=0.25
                )
            except Empty:
                continue
            if stop.is_set() or (
                piece is self._WAIT and (track is not self.recording or track.pieces)
            ):
                self.audio.task_done()
                continue
            try:
                self.speaking.set()
                # Re-open the configured device and replay the incomplete phrase
                # after a brief Bluetooth interruption. Never change the device.
                for attempt, delay in enumerate(self._OUTPUT_RETRY, 1):
                    if stop.wait(delay):
                        break
                    try:
                        self.output(data, rate, stop)
                        break
                    except Exception:
                        if piece is self._WAIT:
                            break
                        if attempt == len(self._OUTPUT_RETRY) or piece is self._ACK:
                            raise
                with self._progress_lock:
                    if not stop.is_set() and isinstance(piece, str):
                        progress.append(piece)
                        del progress[:-2]
                        if track:
                            track.cursor = index + 1
            except Exception:  # noqa: BLE001 - isolate local device and native model failures
                if not stop.is_set():
                    stop.set()
                    self.error(
                        "Audio unavailable. Reconnect or check Audio settings, then Resume."
                    )
            finally:
                self.speaking.clear()
                self.audio.task_done()


PAUSES = {"Quick": 21, "Natural": 45, "Relaxed": 80}


def _pause_blocks(pause, text):
    """Adapt only to a completed local decode, in 20 ms frames."""
    limit = PAUSES.get(pause, PAUSES["Natural"])
    if pause == "Quick":
        return limit
    phrase = text.casefold().replace("’", "'").strip()
    if re.search(
        r"\b(?:and|but|because|so|or|if|when|that|like|the|to|um|uh)[^\w]*$",
        phrase,
    ):
        return limit + 35
    if pause != "Natural":
        return limit
    # Whisper can add punctuation in the middle of a thought. A question
    # mark on its own is not reliable enough to submit a partial transcript.
    phrase = without_address(phrase)
    if re.fullmatch(
        r"(?:are you there|can you hear me|are you listening|what time is it(?: now)?|"
        r"what(?:'s| is) the time|what day is it|what(?:'s| is) today's date|"
        r"stop listening|microphone off|pause speech|resume speech|restart (?:the )?answer|"
        r"repeat (?:the )?last sentence|go on|next part|read the rest|read all|thanks|thank you)[.?!]?",
        phrase,
    ):
        return 26
    if re.fullmatch(
        r"(?:what (?:do|does) [\w' -]{1,60} (?:mean|stand for)|"
        r"how (?:do|does) [\w' -]{1,60} work|"
        r"what(?:'s| is) the capital of [a-z -]{2,35}|how do you spell [a-z-]+)\?",
        phrase,
    ):
        return 35
    return limit


# None is reserved for manual events. A gap must predate every real preview.
_UNKNOWN_START = -math.inf


class _CapturedBlock(bytes):
    """Keep capture time with PCM through channel selection and speech detection."""

    def __new__(cls, pcm, captured_at=None):
        if captured_at is None:
            if isinstance(pcm, cls):
                return pcm
            # Direct synthetic input has no microphone callback.
            captured_at = time.monotonic()
        block = super().__new__(cls, pcm)
        block.captured_at = captured_at
        return block

    def timing(self):
        # Only digital silence can safely be excluded from a soft lead-in.
        return self.captured_at, self.captured_at == _UNKNOWN_START or any(self)


def _start_at(timings):
    return min((at for at, signal in timings if signal), default=timings[0][0])


class Endpoint:
    """Keep 480 ms of input so soft consonants can precede voice detection."""

    def __init__(self, pause="Natural"):
        import webrtcvad

        self.limit = PAUSES.get(pause, PAUSES["Natural"])
        self.adapted = None
        self.vad = webrtcvad.Vad(2)
        self.lead = deque(maxlen=24)
        self.frames = []
        self.onset_at = None
        self.voiced = self.quiet = 0
        self.cut = self.carry = self.silence_only = False

    def push(self, block):
        block = _CapturedBlock(block)
        speech = self.vad.is_speech(block, 16000)
        if self.onset_at is not None:
            self.onset_at = min(self.onset_at, block.captured_at)
        if not self.frames:
            self.lead.append(block)
            self.voiced = self.voiced + 1 if speech else 0
            if self.voiced == 1:
                # The lead-in can roll out while VAD waits for four positives.
                self.onset_at = _start_at([frame.timing() for frame in self.lead])
            elif not speech:
                self.onset_at = None
            if self.voiced >= 4:
                self.frames = list(self.lead)
                self.lead.clear()
                return "onset"
            return None
        self.frames.append(block)
        self.quiet = 0 if speech else self.quiet + 1
        if speech:
            self.carry = False
            self.adapted = None
        if self.quiet >= (self.adapted or self.limit) or len(self.frames) >= 3000:
            pcm = b"".join(self.frames)
            self.cut = self.quiet < (self.adapted or self.limit)
            if self.cut:
                # Speech may span the decoder window. Keep VAD open and
                # overlap just the last 480 ms for words crossing the cut.
                self.frames = self.frames[-24:]
                self.carry = True
                return pcm
            self.silence_only = self.carry
            self.frames = []
            self.onset_at = None
            self.voiced = self.quiet = 0
            return pcm
        return None


def preferences():
    path = ROOT / "audio.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8-sig"))
    old = ROOT / "microphone.json"
    return {
        "input": json.loads(old.read_text(encoding="utf-8-sig"))
        if old.exists()
        else None,
        "output": None,
        "channel": "Auto",
    }


def wake_name(value):
    """Keep the saved phrase short, pronounceable and safe to show in a label."""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z ]{1,32}", value):
        raise ValueError("Use one to four words with English letters and spaces.")
    phrase = " ".join(value.split())
    if len(phrase.replace(" ", "")) < 3 or len(phrase.split()) > 4:
        raise ValueError("Use one to four words with at least three letters.")
    return DEFAULT_WAKE if phrase.casefold() == DEFAULT_WAKE.casefold() else phrase


def configured_wake(prefs=None):
    try:
        if prefs is None:
            prefs = preferences()
        return wake_name(prefs.get("wake", DEFAULT_WAKE))
    except (OSError, ValueError, AttributeError):
        return DEFAULT_WAKE


def save_wake(value):
    """Change only the phrase without opening or testing an audio device."""
    from .vault_io import atomic_write

    phrase = wake_name(value)
    prefs = preferences()
    prefs["wake"] = phrase
    ROOT.mkdir(parents=True, exist_ok=True)
    atomic_write(ROOT / "audio.json", json.dumps(prefs))
    return phrase


def resolve(sd, direction, settings):
    """Resolve by name on activation. PortAudio indices can change."""
    if settings is None:
        return None, 1, "System default"
    apis = sd.query_hostapis()
    key = f"max_{direction}_channels"
    matches = [
        (i, d)
        for i, d in enumerate(sd.query_devices())
        if d[key]
        and d["name"] == settings["name"]
        and apis[d["hostapi"]]["name"] == settings["api"]
    ]
    if len(matches) != 1:
        raise ValueError(f"Selected {direction} unavailable. Check Audio settings.")
    index, device = matches[0]
    return index, min(2, device[key]), device["name"]


def microphone(sd):
    return resolve(sd, "input", preferences()["input"])


def audio_options():
    import sounddevice as sd

    try:
        prefs = preferences()
    except (ValueError, OSError):
        prefs = {}
    apis = sd.query_hostapis()
    devices = sd.query_devices()
    result = {
        "channel": prefs.get("channel", "Auto"),
        "pause": prefs.get("pause", "Natural"),
        "voices": list(VOICES),
        "voice": prefs.get("voice", DEFAULT_VOICE),
        "recognizers": list(RECOGNIZERS),
        "recognizer": prefs.get("recognizer", "Automatic"),
        "wake": configured_wake(prefs),
    }
    for direction in ("input", "output"):
        options = {"System default": None}
        current = prefs.get(direction)
        for d in devices:
            api = apis[d["hostapi"]]["name"]
            if not d[f"max_{direction}_channels"] or d["name"].startswith(
                "Primary Sound"
            ):
                continue
            # DirectSound exposes full Windows names and converts our speech rates.
            if api != "Windows DirectSound" and any(
                a["name"] == "Windows DirectSound" for a in apis
            ):
                continue
            options[d["name"]] = {"name": d["name"], "api": api}
        if current and current not in options.values():
            options[current["name"] + " (unavailable)"] = current
        result[direction] = {
            "options": list(options),
            "selected": next(k for k, v in options.items() if v == current),
            "devices": options,
        }
    return result


def save_audio(
    mic, speaker, channel, pause=None, *, voice=None, recognizer=None, wake=None
):
    import sounddevice as sd

    from .vault_io import atomic_write

    options = audio_options()
    wake = wake_name(options["wake"] if wake is None else wake)
    voice = options["voice"] if voice is None else voice
    recognizer = options["recognizer"] if recognizer is None else recognizer
    if voice not in VOICES or recognizer not in RECOGNIZERS:
        raise ValueError("Choose an available voice and recognizer.")
    if recognizer == TURBO:
        speech_models.require_turbo()
    pause = options["pause"] if pause is None else pause
    if pause not in PAUSES:
        raise ValueError("Choose Quick, Natural or Relaxed.")
    try:
        source = options["input"]["devices"][mic]
        target = options["output"]["devices"][speaker]
    except KeyError:
        raise ValueError("Device list changed. Reopen Audio settings.") from None
    index, channels, _ = resolve(sd, "input", source)
    if channel not in ("Auto", "1", "2") or (channel == "2" and channels < 2):
        raise ValueError("Choose Auto or a channel available on this microphone.")
    output = resolve(sd, "output", target)[0]
    try:
        sd.check_input_settings(
            device=index, channels=channels, samplerate=16000, dtype="int16"
        )
        sd.check_output_settings(
            device=output, channels=1, samplerate=24000, dtype="float32"
        )
    except sd.PortAudioError as exc:
        raise ValueError("Audio format unavailable. Choose another device.") from exc
    ROOT.mkdir(parents=True, exist_ok=True)
    atomic_write(
        ROOT / "audio.json",
        json.dumps(
            {
                "input": source,
                "output": target,
                "channel": channel,
                "pause": pause,
                "voice": voice,
                "recognizer": recognizer,
                "wake": wake,
            }
        ),
    )
    return VOICES[voice]


class MicBuffer:
    """DirectSound supports callbacks but can return instant silence on blocking reads."""

    def __init__(self):
        self.blocks = Queue(25)
        self._written = self._expected = 0
        self._lost = False

    def receive(self, data, frames, timing, status):
        received = time.monotonic()
        # PortAudio and Python clocks can have different origins. Use only
        # elapsed stream time, allowing at least one full input frame.
        age = (frames or 320) / 16000
        adc = getattr(timing, "inputBufferAdcTime", None)
        current = getattr(timing, "currentTime", None)
        if (
            isinstance(adc, (int, float))
            and isinstance(current, (int, float))
            and 0 < adc <= current < math.inf
        ):
            age = max(age, current - adc)
        lost = getattr(status, "input_overflow", False) or getattr(
            status, "input_underflow", False
        )
        block = _CapturedBlock(data, _UNKNOWN_START if lost else received - age)
        block.sequence = self._written
        self._written += 1
        try:
            self.blocks.put_nowait(block)
        except Full:
            # Keep recent audio when the decoder falls behind.
            try:
                self.blocks.get_nowait()
            except Empty:
                return
            self.blocks.put_nowait(block)

    def clear(self):
        while True:
            try:
                self.blocks.get_nowait()
            except Empty:
                self._expected = self._written
                self._lost = False
                return

    def read(self, frames):
        try:
            block = self.blocks.get(timeout=1)
        except Empty:
            raise TimeoutError(
                "No audio frames received from the microphone."
            ) from None
        # A gap may hide the start of continuous speech. Carry it past the
        # pre-roll until the signal breaks or the stream is cleared.
        if (
            self._lost
            or block.sequence != self._expected
            or block.captured_at == _UNKNOWN_START
        ):
            block.captured_at = _UNKNOWN_START
            # A silent block still marks the gap for the current endpoint,
            # but a new recording can start cleanly after that silence.
            self._lost = any(block)
        self._expected = block.sequence + 1
        return block, False


def input_blocks(mic, channels, stop, send, channel="Auto"):
    import numpy as np

    peak = frames = 0
    lost = False
    while not stop.is_set():
        block, overflow = mic.read(320)
        if overflow:
            lost = True
            continue
        at = _UNKNOWN_START if lost else _CapturedBlock(block).captured_at
        # Always deliver the gap marker, even when the first block after
        # an overrun is the silence that ends the current utterance.
        if lost and not any(block):
            lost = False
        samples = np.frombuffer(block, dtype=np.int16).reshape(-1, channels)
        # A mono microphone may be plugged into either socket of a USB interface.
        levels = np.abs(samples.astype(np.int32)).max(axis=0)
        selected = levels.argmax() if channel == "Auto" else int(channel) - 1
        peak = max(peak, int(levels[selected]))
        frames += 1
        if frames == 10:
            db = 20 * math.log10(max(1, peak) / 32768)
            send("level", str(max(0, round(100 + db * 100 / 60))))
            peak = frames = 0
        yield _CapturedBlock(samples[:, selected].tobytes(), at)


def likely_speech(frames):
    """Confirm sustained speech before interrupting or sending audio to Whisper."""
    import numpy as np
    from faster_whisper.vad import get_vad_model

    samples = np.frombuffer(b"".join(frames[-32:]), dtype="<i2").astype("float32")
    # Bounded amplification helps a quiet mic without requiring loud speech.
    peak = float(np.max(np.abs(samples)))
    if peak < 96:
        return False
    samples *= min(8.0, 10000 / peak) / 32768
    scores = get_vad_model()(np.pad(samples, (0, -len(samples) % 512))).reshape(-1)
    return bool(np.count_nonzero(scores >= 0.5) >= 3)


FOLLOW_SECONDS = 30


class PhraseGate:
    """Recognise only a short, standalone address, using local speech recognition."""

    def __init__(self, phrase):
        self.phrase = wake_name(phrase).casefold()
        self.verifier = None
        self.reset()

    def reset(self):
        self.endpoint = Endpoint("Quick")
        self.pending = None
        self.started = None
        self.rejected = False
        self.deadline = 0

    def matches(self, words):
        # Ignore sentence punctuation, never drop other words or numbers.
        heard = " ".join(re.findall(r"\w+", words.casefold()))
        return heard == self.phrase or (
            " " not in self.phrase and heard == "hey " + self.phrase
        )

    def matches_clip(self, pcm, words):
        """Check a complete local candidate, independently of listener timing."""
        if len(pcm) % 2 or not 6400 <= len(pcm) < 180 * 640:
            return False
        if self.matches(words):
            return True
        if self.verifier is None:
            return False
        # Text can veto an acoustic hit. Never accept a spelling variant
        # on its own, extra words or a missing explicitly configured "Hey".
        heard = " ".join(re.findall(r"\w+", words.casefold()))
        if not re.fullmatch(r"(?:hey )?a[a-z]{1,5}[ei]na", heard):
            return False
        # A similar vowel pattern alone also admits distinct names like Atina.
        if "th" not in heard and "s" not in heard:
            return False
        hey = heard.startswith("hey ")
        if self.phrase != "athena" and not (hey and self.phrase == "hey athena"):
            return False
        try:
            return self.verifier(pcm, hey)
        except Exception:  # noqa: BLE001 - optional local inference
            self.verifier = None
            return False

    def push(self, block, check):
        """Check submits an endpoint and returns a future with a boolean decision."""
        gate = self.endpoint
        event = gate.push(block)
        if self.pending is not None:
            # Keep tracking speech during inference. Never arm partway through
            # the next utterance or play a stale cue after a decoder stall.
            if gate.voiced or block.captured_at == _UNKNOWN_START:
                self.deadline = _UNKNOWN_START
            if self.pending.done():
                matched = self.pending.result()
                self.pending = None
                if (
                    self.deadline != _UNKNOWN_START
                    and block.captured_at <= self.deadline
                    and matched is True
                ):
                    at = self.started
                    self.reset()
                    return at
        if event == "onset":
            self.started = gate.onset_at
            self.rejected = self.started == _UNKNOWN_START
        if gate.onset_at == _UNKNOWN_START or len(gate.frames) >= 180:
            self.rejected = True
            # Keep VAD open through the next pause without retaining long speech.
            gate.frames = gate.frames[-1:]
        # Never match the tail of a long utterance or a damaged recording.
        if (
            isinstance(event, bytes)
            and len(event) < 180 * 640
            and not self.rejected
            and block.captured_at != _UNKNOWN_START
            and self.pending is None
        ):
            self.pending = check(event)
            self.deadline = block.captured_at + 3
        return None


class Listener:
    def __init__(self, emit):
        self.emit = emit
        self.onset_at: float | None = None
        self.engine = speech_models.MicrophoneTranscriber()
        self.wake_phrase = DEFAULT_WAKE
        self.pause = "Natural"
        self.playing = Event()
        self.rearm = Event()
        self.lock = Lock()
        self.decode_lock = Lock()
        self.stop = Event()
        self.stop.set()

    def set_terms(self, terms):
        """Set learner-approved microphone spelling hints for this session."""
        self.engine.hotwords = spellings(terms)

    def cancel(self):
        self.stop.set()

    def start(self, mode):
        self.cancel()
        self.rearm.clear()
        if mode == "off":
            return
        if mode not in ("once", "wake", "chat", "conversation"):
            raise ValueError("Invalid voice mode")
        self.stop = Event()
        Thread(target=self._run, args=(mode, self.stop), daemon=True).start()

    def _run(self, mode, stop):
        def send(key, text=""):
            if not stop.is_set():
                self.emit(stop, key, text)

        try:
            import sounddevice as sd

            with self.lock, ExitStack() as session:
                if stop.is_set():
                    return
                try:
                    prefs = preferences()
                    self.pause = prefs.get("pause", "Natural")
                    self.engine.prefer_whisper = prefs.get("recognizer") == "Whisper"
                    device, channels, name = resolve(sd, "input", prefs["input"])
                except (KeyError, ValueError, TypeError, OSError):
                    send(
                        "failed",
                        "Selected microphone unavailable. Check the input and restart the assistant.",
                    )
                    return
                detector = None
                if mode in ("wake", "conversation"):
                    detector = wake_detector(self.wake_phrase)
                if mode != "once":
                    from faster_whisper.vad import get_vad_model

                    get_vad_model()
                if stop.is_set():
                    return

                # Load in parallel with opening the mic. Serialise against
                # early decodes so a fast first turn cannot load two models.
                def prepare():
                    with self.decode_lock:
                        if not stop.is_set():
                            self.engine.prepare()

                # Check explicit Turbo before opening the device. Retire this
                # context before a new session can select another recognizer.
                if prefs.get("recognizer") == TURBO:
                    with self.decode_lock:
                        if stop.is_set():
                            return
                        self.engine.turbo = speech_models.load_turbo(stop=stop)

                    def release():
                        with self.decode_lock:
                            self.engine.close_turbo()

                    session.callback(release)
                    if stop.is_set():
                        return
                else:
                    Thread(target=prepare, daemon=True).start()
                buffer = MicBuffer()
                with sd.RawInputStream(
                    callback=buffer.receive,
                    device=device,
                    samplerate=16000,
                    channels=channels,
                    dtype="int16",
                    blocksize=320,
                ) as mic:
                    send("device", name)

                    def deliver(key, text=""):
                        if mode == "once" and key == "decoding":
                            # Only the end of one-shot dictation closes input.
                            mic.abort()
                            buffer.clear()
                        send(key, text)

                    self.consume(
                        mode,
                        input_blocks(buffer, channels, stop, send, prefs["channel"]),
                        deliver,
                        detector,
                        stop,
                    )
        except TurboError as exc:
            send("failed", str(exc))
        except Exception:  # noqa: BLE001 - isolate local device and native model failures
            send(
                "failed",
                "Voice unavailable. Check microphone permissions, default input and local models.",
            )

    def _decode(self, result, pcm, stop, wake_gate=None):
        try:
            with self.decode_lock:
                words = "" if stop.is_set() else self.engine.words(pcm)
                if wake_gate is None:
                    result.set_result(words)
                else:
                    # Wake audio and its transcript stay in this worker.
                    result.set_result(
                        not stop.is_set() and wake_gate.matches_clip(pcm, words)
                    )
        except Exception as exc:  # noqa: BLE001 - propagate to listener thread
            result.set_exception(exc)

    def _onset(self, send, at, *args):
        """Expose the monotonic capture time only during synchronous delivery."""
        self.onset_at = at
        try:
            send("onset", *args)
        finally:
            self.onset_at = None

    def consume(self, mode, blocks, send, detector, stop):
        import numpy as np

        gate = Endpoint(self.pause)
        wake = mode in ("wake", "conversation")
        once = mode == "once"
        armed = not wake
        following = confirmed = damaged = playback = False
        raw = []
        # Wake scores span several 80 ms predictions. Keep three seconds of
        # timing to cover the detector's window without retaining more audio.
        wake_times = deque(maxlen=3 * 50)
        ticks = 0
        pending = None
        draft = SpokenDraft()
        # Final decodes can finish after the next word has already begun.
        # Keep draining the device and commit only in capture order.
        decoding = deque()

        def decode(pcm):
            future = Future()
            args = (future, pcm, stop)
            if not armed:
                args += (detector,)
            Thread(target=self._decode, args=args, daemon=True).start()
            return future

        def publish(result):
            nonlocal draft, armed, following, ticks
            key, text = result
            if key == "empty" and once:
                key = "failed"
                text = (
                    "Audio interrupted. Please dictate again."
                    if damaged
                    else "No speech recognised. Try again."
                )
            if text:
                send(key, text)
            else:
                send(key)
            if key in ("holding", "ack"):
                return False
            if once or key in ("failed", "parked") or stop.is_set():
                return True
            # Empty recognition during an existing follow-up should
            # neither close the window nor extend its timeout.
            draft = SpokenDraft()
            following = mode == "conversation" and (following or key == "voice")
            armed = not wake or following
            if key == "voice":
                ticks = 0
            send("ready", "follow" if following else mode)
            return False

        def drain(*, final=False):
            nonlocal ticks
            while decoding:
                future, cut, during_playback = decoding[0]
                if future is not None and not final and not future.done():
                    return False
                # A candidate in the lead-in could be the next word. Let VAD
                # settle it before allowing a late completion to escape.
                if (gate.voiced or gate.frames) and not confirmed and not cut:
                    return False
                if stop.is_set():
                    return True
                words = future.result() if future is not None else ""
                if stop.is_set():
                    return True
                if self.rearm.is_set():
                    return False
                decoding.popleft()
                resumed = bool(decoding or confirmed)
                if future is None:
                    # Only silence followed a hard cut. Do not decode the
                    # repeated lead-in as a second, independent utterance.
                    result = draft.finish(once=once, resumed=resumed)
                elif not words and (resumed or draft.active or cut):
                    result = (
                        "failed",
                        "Speech interrupted. Nothing sent. Please start again.",
                    )
                else:
                    result = draft.accept(
                        words,
                        cut=cut,
                        once=once,
                        playback=during_playback,
                        resumed=resumed,
                    )
                if result[0] == "holding":
                    ticks = 0
                if publish(result):
                    return True
            return False

        send("ready", mode)
        for block in blocks:
            if stop.is_set():
                return
            block = _CapturedBlock(block)
            if self.rearm.is_set():
                self.rearm.clear()
                armed = not wake
                following = confirmed = damaged = playback = False
                pending = None
                draft = SpokenDraft()
                decoding.clear()
                raw.clear()
                wake_times.clear()
                if detector:
                    detector.reset()
                gate = Endpoint(self.pause)
                ticks = 0
                send("ready", mode)
            if not armed and isinstance(detector, PhraseGate):
                at = detector.push(block, decode)
                if stop.is_set():
                    return
                if at is None or self.rearm.is_set():
                    continue
                armed = True
                confirmed = damaged = False
                ticks = 0
                gate = Endpoint(self.pause)
                self._onset(send, at)
                continue
            if not armed:
                raw.append(block)
                wake_times.append(block.timing())
                if len(raw) < 4:
                    continue
                score = max(
                    detector.predict(
                        np.frombuffer(b"".join(raw), dtype=np.int16)
                    ).values()
                )
                raw.clear()
                if score < 0.5:
                    continue
                detector.reset()
                armed = True
                confirmed = False
                ticks = 0
                gate = Endpoint(self.pause)
                wake_at = _start_at(wake_times)
                damaged = wake_at == _UNKNOWN_START
                self._onset(send, wake_at)
                wake_times.clear()
                continue
            ticks = (
                0
                if following and self.playing.is_set() and not draft.active
                else ticks + 1
            )
            # A missing correction can turn a refusal into an approval.
            if block.captured_at == _UNKNOWN_START:
                if draft.active or decoding:
                    send(
                        "failed", "Audio interrupted. Nothing sent. Please start again."
                    )
                    return
                if gate.frames or (wake and not following):
                    damaged = True
                    pending = gate.adapted = None
            if (
                self.pause != "Quick"
                and gate.adapted is None
                and pending is not None
                and pending.done()
                and pending.exception() is None
            ):
                gate.adapted = _pause_blocks(self.pause, pending.result())
            event = gate.push(block)
            if event == "onset" and gate.onset_at == _UNKNOWN_START:
                damaged = True
            if gate.voiced:
                playback |= self.playing.is_set()
            if not confirmed and gate.frames and (once or len(gate.frames) % 4 == 0):
                # WebRTC often flags a knock or exhale. Check the candidate
                # before cancelling a reply or starting a decode.
                confirmed = once or likely_speech(gate.frames)
                if confirmed:
                    if draft.active or decoding:
                        draft.resume()
                        send("resumed")
                    elif following:
                        self._onset(send, gate.onset_at, "follow")
                    elif not wake:
                        self._onset(send, gate.onset_at)
            if isinstance(event, bytes) and not confirmed:
                gate = Endpoint(self.pause)
                playback = False
                if not wake or following:
                    damaged = False
                continue
            if gate.frames and not confirmed:
                continue
            # Start local recognition during the pause. A new word before
            # the endpoint supersedes the whole tentative transcript.
            if gate.frames and gate.quiet == 0:
                pending = None
            if isinstance(event, bytes):
                if not gate.cut:
                    send("decoding")
                if stop.is_set():
                    return
                if damaged:
                    if gate.cut:
                        send(
                            "failed",
                            "Audio interrupted. Nothing sent. Please start again.",
                        )
                        return
                    if publish(("empty", "")):
                        return
                else:
                    if len(decoding) >= 3:
                        send(
                            "failed",
                            "Recognition fell behind. Nothing sent. Please start again.",
                        )
                        return
                    if not gate.silence_only and pending is None:
                        pending = decode(event)
                    decoding.append((pending, gate.cut, playback))
                pending = None
                if not gate.cut:
                    confirmed = damaged = playback = False
                    gate = Endpoint(self.pause)
            elif (
                gate.quiet == 9
                and not gate.carry
                and not damaged
                and not self.decode_lock.locked()
            ):
                pending = decode(b"".join(gate.frames))
            if decoding:
                if drain(final=once and not gate.cut):
                    return
                continue
            if gate.frames or gate.voiced:
                continue
            if draft.active:
                if (result := draft.quiet(ticks)) and publish(result):
                    return
            elif ticks >= (FOLLOW_SECONDS * 50 if following else 500):
                if once:
                    send("failed", "No speech detected.")
                    return
                if wake:
                    if not following:
                        send("empty")
                    following = False
                    armed = False
                    send("ready", mode)
        # Finite recordings (e.g. virtual devices) may end at an endpoint.
        # Never turn the end of an input stream into a new endpoint.
        drain(final=True)


if __name__ == "__main__":
    install()
