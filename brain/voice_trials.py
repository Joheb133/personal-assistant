"""Disposable voice sessions. No microphone, output device or provider is opened.

The scripted path drives the real conversation, playback and interruption state
machines at the transcript boundary. The optional local path adds the real
listener and synthesizer. Call in a dedicated worker to release native models.
"""

import math
import re
import wave
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event, Lock
from time import monotonic, sleep

from . import voice
from .capabilities import Dispatcher
from .conversation import Conversation
from .coordinator import Coordinator
from .live_session import Chat, LiveSession, Observation, respond
from .memory import MemoryService
from .playback import playback_command
from .speech_models import MicrophoneTranscriber


class TrialFailure(Exception):
    """Only non-sensitive, fixed descriptions are included in reports."""


def _check(ok, message):
    if not ok:
        raise TrialFailure(message)


def _await(predicate, reason):
    deadline = monotonic() + 15
    while not predicate():
        _check(monotonic() < deadline, reason)
        sleep(0.005)


def _words(text):
    return re.findall(r"\w+", text.casefold())


def _distance(expected, heard):
    """Word errors, counting insertions and deletions as well as substitutions."""
    row = list(range(len(heard) + 1))
    for i, word in enumerate(expected, 1):
        new = [i]
        for j, actual in enumerate(heard, 1):
            new.append(min(row[j] + 1, new[-1] + 1, row[j - 1] + (word != actual)))
        row = new
    return row[-1]


class _ParakeetOnly(MicrophoneTranscriber):
    def _segments(self, samples, vad):
        # A fallback would change the engine under test and the sandbox inputs.
        raise TrialFailure("Local Parakeet decoding failed.")


class _Recording(Chat):
    """Keep the conversation and streaming path, replace the network transport."""

    calls = 0

    def _stream(self, question, history, image, stopped, style):
        self.calls += 1
        recordings = {
            "iron": "Iron is a metal. Its symbol is F E.",
            "siren": "Sirens appear in Greek mythology.",
            "moon": "The Moon orbits Earth. We see reflected sunlight.",
            "bread": "Yeast releases gas in dough.\n\nImagine inflating a balloon.",
        }
        for word, response in recordings.items():
            if word in _words(question):
                for i in range(0, len(response), 12):
                    yield response[i : i + 12]
                return
        raise TrialFailure("No matching synthetic recording for the submitted turn.")


@dataclass
class _Clip:
    text: str
    speed: float
    audio: object = None


class _Sink:
    """Record completed clips. A blocked clip represents a partial device write."""

    def __init__(self, real_time):
        self.real_time = real_time
        self.played = []
        self.errors = []
        self.block_at = self.disconnect_at = None
        self.partial = Event()
        self.fragment = None
        self.stop_time = None
        self.faults = 0
        self.first_signal = None
        self.signals = []

    def output(self, clip, rate, stop):
        index = len(self.played)
        if index == self.disconnect_at:
            self.faults += 1
            raise OSError("Simulated output disconnect")
        if clip.audio is not None:
            import numpy as np

            signal = np.flatnonzero(np.abs(clip.audio) > 0.01)
            _check(len(signal) > 0 and rate == 24000, "Invalid synthesized clip.")
            start = monotonic() + int(signal[0]) / rate
            self.signals.append((clip.text, start))
            if self.first_signal is None:
                self.first_signal = start
        if index == self.block_at:
            # The actor hears a fragment and interrupts before completion.
            if clip.audio is not None:
                # Only expose the prefix actually consumed by the device.
                end = int(signal[0]) + round(rate * 0.25)
                _check(end < len(clip.audio), "No partial clip available.")
                if self.real_time:
                    stop.wait(end / rate)
                self.fragment = clip.audio[:end].copy()
            self.partial.set()
            _check(stop.wait(15), "No interruption at the expected point.")
            self.stop_time = monotonic()
            return
        if self.real_time and stop.wait(len(clip.audio) / rate):
            return
        if not stop.is_set():
            self.played.append(clip)


def _pcm(audio):
    import numpy as np
    from scipy.signal import resample_poly

    # Kokoro emits 24 kHz. Listener.consume accepts signed mono 16 kHz.
    return (np.clip(resample_poly(audio, 2, 3), -1, 1) * 30000).astype("<i2")


class _Trial:
    def __init__(self, seed, real, realtime):
        self.real, self.realtime = real, realtime
        self.lock = Lock()
        self.cases = []
        self.events = []
        self.latencies = {"answer": [], "ack": []}
        self.metrics = {"recorded_responses": 0, "turns": 0}
        self.case_metrics = {}
        self.last_end = None
        if real:
            import numpy as np

            self.rng = np.random.default_rng(seed)
            self.listener = voice.Listener(None)
            self.listener.engine = _ParakeetOnly()
            if not self.listener.engine.prepare():
                raise FileNotFoundError("Parakeet")
            if not (voice.ROOT / "voices-v1.0.bin").is_file() or not any(
                (voice.ROOT / name).is_file()
                for name in ("kokoro-v1.0.onnx", "kokoro-v1.0.int8.onnx")
            ):
                raise FileNotFoundError("Kokoro")
            self.model = voice.synthesizer()
            self.metrics.update(
                reference_words=0,
                word_errors=0,
                premature_submissions=0,
                missed_turns=0,
                false_interruptions=0,
            )

    def case(self, name, exercise):
        self.case_metrics = {}
        self.last_end = None
        self.session = LiveSession()
        self.recording = _Recording()
        status, message = "passed", ""
        try:
            exercise()
        except TrialFailure as exc:
            status, message = "failed", str(exc)
        except (FileNotFoundError, ImportError) as exc:
            status, message = "skipped", type(exc).__name__
        except Exception as exc:  # noqa: BLE001 - prevent disclosing fixture contents
            status, message = "failed", type(exc).__name__
        self.metrics["recorded_responses"] += self.recording.calls
        self.cases.append(
            {
                "name": name,
                "status": status,
                "message": message,
                "metrics": self.case_metrics,
            }
        )

    def report(self, seed):
        statuses = {case["status"] for case in self.cases}
        status = next(s for s in ("failed", "skipped", "passed") if s in statuses)
        if self.metrics.get("reference_words"):
            self.metrics["word_error_rate"] = round(
                self.metrics["word_errors"] / self.metrics["reference_words"], 4
            )
        for kind, samples in self.latencies.items():
            if samples:
                self.metrics[f"{kind}_count"] = len(samples)
                self.metrics[f"{kind}_median_ms"] = round(median(samples))
                self.metrics[f"{kind}_p95_ms"] = sorted(samples)[
                    math.ceil(0.95 * len(samples)) - 1
                ]
        return {
            "seed": seed,
            "status": status,
            "mode": "realtime"
            if self.realtime
            else "accelerated"
            if self.real
            else "scripted",
            "metrics": self.metrics,
            "cases": self.cases,
            "events": self.events,
        }

    def create(self, text, voice, speed):
        """Tag each synthesized clip at the speaker's public factory boundary."""
        if not self.real:
            return _Clip(text, speed), 24000
        with self.lock:
            audio, rate = self.model.create(text, voice, speed=speed)
        return _Clip(text, speed, audio), rate

    @contextmanager
    def playback(self):
        sink = _Sink(self.realtime)
        with closing(
            voice.Speaker(
                sink.errors.append, sink.output, lambda: self, initial_voice="af_heart"
            )
        ) as speaker:
            if not self.realtime:
                speaker._OUTPUT_RETRY = (0,) * len(speaker._OUTPUT_RETRY)
            yield speaker, sink
            _check(not sink.errors, "Unexpected playback error.")

    def _render(self, text, actor="am_michael"):
        clip, rate = self.create(text, actor, 1.05)
        _check(rate == 24000, "Unexpected actor sample rate.")
        return _pcm(clip.audio)

    def _listen(
        self,
        audio,
        *,
        interrupt=None,
        detector=None,
        listener=None,
        observe=None,
        reference=None,
    ):
        import numpy as np

        # Preserve speech timing and measure end from the last audible input
        # sample, excluding the generated clip's trailing silence.
        # With overlapping tracks, only the learner defines the endpoint.
        reference = audio if reference is None else reference
        _check(len(reference) == len(audio), "Misaligned input tracks.")
        audio = np.pad(audio, (4800, 32000))
        signal = np.flatnonzero(np.abs(reference.astype("int32")) > 300)
        start = monotonic()
        self.last_end = (
            start + (4800 + int(signal[-1]) + 1) / 16000 if len(signal) else None
        )
        events = []
        stop = Event()
        offset = -4800
        decoding = False

        def capture(key, text=""):
            nonlocal decoding
            if key == "decoding":
                decoding = True
            elif key in ("voice", "holding", "empty", "ready", "failed", "parked"):
                decoding = False
            events.append((key, text))
            if observe:
                # Drive the host at the actual event, even on an early split.
                # Keep feeding the tail to catch a second, unwanted submission.
                observe(key, text, offset, start + 0.3)
                return
            if key == "onset" and interrupt:
                interrupt()
            # End at submission rather than charging the answer for unused
            # trailing silence. Continue after a premature mid-turn submission.
            if (
                key == "voice"
                and self.realtime
                and not detector
                and self.last_end
                and monotonic() >= self.last_end
            ):
                stop.set()

        def blocks():
            nonlocal offset
            for i in range(0, len(audio) - 319, 320):
                if stop.is_set():
                    break
                if self.realtime:
                    sleep(max(0, start + (i + 320) / 16000 - monotonic()))
                elif decoding:
                    # Feeding minutes of PCM before an asynchronous decode gets
                    # CPU time can join independent requests. Keep delivering
                    # the original frames at capture rate until it publishes.
                    sleep(0.02)
                offset = i + 320 - 4800
                yield audio[i : i + 320].tobytes()

        (listener or self.listener).consume(
            "conversation" if detector else "chat", blocks(), capture, detector, stop
        )
        return events

    def actor(self, text, *, actor="am_michael", audio=None, interrupt=None):
        if not self.real:
            if interrupt:
                interrupt()
            return text
        events = self._listen(
            self._render(text, actor) if audio is None else audio, interrupt=interrupt
        )
        heard = [value for tag, value in events if tag == "voice"]
        expected = _words(text)
        errors = _distance(expected, _words(" ".join(heard)))
        self.metrics["reference_words"] += len(expected)
        self.metrics["word_errors"] += errors
        self.metrics["premature_submissions"] += max(0, len(heard) - 1)
        self.metrics["missed_turns"] += int(not heard)
        self.case_metrics.setdefault("recognition", []).append(
            {"words": len(expected), "errors": errors, "submissions": len(heard)}
        )
        _check(len(heard) == 1, "Expected exactly one completed user turn.")
        return heard[0]

    def answer(self, speaker, sink, topic, plan=None, *, result=None, kind="answer"):
        sink.first_signal = None
        speaker.begin_reply(topic, plan=plan)
        if result is None:
            turn = self.session.begin()
            note = Observation(
                session_id=self.session.id,
                turn_id=turn.id,
                text=topic,
                origin="voice-trial",
                modality="voice",
            )
            _check(self.session.accept(note), "Voice turn rejected.")
            for part in respond(
                note,
                None,
                "Discuss",
                turn.stopped,
                chat=self.recording,
                plan=plan,
                history=tuple(self.session.history),
            ):
                speaker.feed(part)
            speaker.feed("", final=True)
            self.session.history.extend(
                [
                    {"role": "user", "content": topic},
                    {"role": "assistant", "content": " ".join(speaker.reply.pieces)},
                ]
            )
        else:
            speaker.feed(result.text, final=True)
        _await(lambda: speaker.reply.cursor >= 1 or sink.errors, "No first phrase.")
        _check(speaker.reply.cursor >= 1, "First phrase failed.")
        if self.realtime and self.last_end is not None:
            delay = round((sink.first_signal - self.last_end) * 1000)
            self.latencies[kind].append(delay)
            self.case_metrics.setdefault(f"{kind}_ms", []).append(delay)

    def presence(self):
        with self.playback() as (speaker, sink):
            question = self.actor("Can you hear me?", actor="bf_emma")
            plan = Conversation().plan(question)
            _check(plan.instant, "Presence turn did not stay local.")
            self.answer(speaker, sink, question, plan, kind="ack")
            _check(sink.played[0].text == "Yes, I'm here.", "Wrong presence reply.")

    def correction(self):
        conversation, coord = Conversation(), Coordinator(None)
        with self.playback() as (speaker, sink):
            question = self.actor("Where did the word siren come from?")
            # Reproduce the original misrecognition even on a perfect decode.
            wrong = re.sub(r"\bsiren\b", "iron", question, flags=re.IGNORECASE)
            plan = conversation.plan(wrong, adaptive=True)
            _check("iron" in _words(plan.request), "Unexpected initial transcript.")
            coord.start_turn()
            sink.block_at = 1
            self.answer(speaker, sink, wrong, plan)
            _check(sink.partial.wait(8), "Second phrase did not start.")
            heard = sink.played[0].text
            if self.real:
                # The actor only gets the actual completed audio, never the
                # generated transcript or unplayed remainder of the reply.
                heard = self.listener.engine.words(_pcm(sink.played[0].audio).tobytes())
            _check("iron" in _words(heard), "Actor missed the mistaken term.")
            onset = []

            def interrupt():
                onset.append(monotonic())
                coord.interrupt(speaker)

            text = "No, I said siren. Where do they come from?"
            audio = None
            if self.real:
                # A trace of the interrupted phrase is audible as room echo.
                audio = self._render(text, "af_heart")
                echo = _pcm(sink.fragment)
                audio[: len(echo)] += (echo * 0.01).astype("<i2")
                self.case_metrics["partial_output_ms"] = round(len(echo) / 16)
            correction = self.actor(text, audio=audio, interrupt=interrupt)
            _await(lambda: sink.stop_time is not None, "Playback never stopped.")
            _check(len(onset) == 1, "Unexpected number of interruptions.")
            if self.realtime:
                self.case_metrics["onset_to_stop_ms"] = round(
                    (sink.stop_time - onset[0]) * 1000
                )
            _check(
                speaker.reply.cursor == 1 and "symbol" not in coord.context(speaker),
                "Unfinished audio was recorded as heard.",
            )
            speaker.cancel()
            coord.start_turn()
            sink.block_at = None
            plan = conversation.plan(correction, adaptive=True)
            _check("siren" in _words(plan.request), "Correction was lost.")
            self.answer(speaker, sink, correction, plan)
            _check(
                len(sink.played) == 2 and "Sirens" in sink.played[-1].text,
                "Correction was preceded by stale audio.",
            )

    def device_failure(self):
        with self.playback() as (speaker, sink):
            prompt = self.actor("Tell me about the moon.", actor="bm_george")
            plan = Conversation().plan(prompt, adaptive=True)
            sink.disconnect_at = 1
            self.answer(speaker, sink, prompt, plan)
            _await(lambda: sink.errors, "Output failure was not reported.")
            _check(
                speaker.reply.cursor == 1 and "Resume" in sink.errors.pop(),
                "Output failure advanced playback or offered no recovery.",
            )
            sink.disconnect_at = None
            for phrase, command, target in [
                ("Resume speech.", "resume", 2),
                ("Repeat the last sentence.", "last 1", 3),
            ]:
                received = playback_command(self.actor(phrase), desktop=True)
                _check(received == command, "Speech navigation was misrouted.")
                speaker.replay(received)
                _await(lambda n=target: len(sink.played) >= n, "Local recovery failed.")
            _check(
                [c.text for c in sink.played]
                == [*speaker.reply.pieces, speaker.reply.pieces[-1]]
                and self.recording.calls == 1,
                "Repeated a completed phrase or lost the failed phrase.",
            )
            self.case_metrics["simulated_disconnects"] = sink.faults

    def pause(self):
        with self.playback() as (speaker, sink):
            audio = None
            if self.real:
                import numpy as np

                audio = np.concatenate(
                    [
                        self._render("How does"),
                        np.zeros(6720, dtype="<i2"),
                        self._render("bread rise?"),
                    ]
                )
            question = self.actor("How does bread rise?", audio=audio)
            _check("bread" in _words(question), "Lost the second half of a turn.")
            plan = Conversation().plan(question, adaptive=True)
            coord = Coordinator(None)
            coord.start_turn()
            self.answer(speaker, sink, question, plan)
            _check(
                speaker.reply.held and len(sink.played) == 1,
                "Explanation continued past the first idea.",
            )
            follow = self.actor("Go on.", actor="af_heart")
            action = coord.interpret(follow, speaker, True)
            _check(action == ("continue", ""), "Follow-up did not resume the lesson.")
            coord.control(action[0], speaker, True)
            _await(lambda: speaker.reply.cursor == 2, "Example never played.")
            _check("Imagine" in sink.played[-1].text, "Wrong continuation.")

    def operations(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            with closing(
                MemoryService(root / "vault", root / "trial.db", {})
            ) as service:
                dispatcher = Dispatcher(service)
                self._memory_turns(dispatcher)
                self._speed(dispatcher)

    def _dispatch(self, dispatcher, request, name, status="done"):
        # Only the built-in synthetic workflow can reach this path. Optional
        # recordings are scored in human() and never become events or commands.
        # The confirmation names the selected note, so the scripted source
        # also needs a repeatable identity.
        result = dispatcher.dispatch(
            request, event_id=f"voice-trial-{len(self.events)}"
        )
        self.events.append(
            {
                "expected": [name, status],
                "operation": result.name if result else None,
                "status": result.status if result else "failed",
                "reply": result.text[:480] if result else "",
            }
        )
        self.metrics["turns"] += 1
        _check(
            result and (result.name, result.status) == (name, status),
            f"Unexpected routing or result for {name}.",
        )
        return result

    def _memory_turns(self, dispatcher):
        requests = (
            ("What can you do?", "help", "done"),
            ("Remember this video idea, puzzle games.", "capture_memory", "done"),
            ("Find my notes about puzzle games.", "recall", "done"),
            ("Give me a briefing.", "get_briefing", "done"),
            ("Forget that note.", "revise_memory", "pending"),
            ("Cancel that.", "revise_memory", "cancelled"),
        )
        reference = None
        for text, name, status in requests:
            with self.playback() as (speaker, sink):
                request = self.actor(text, actor="af_heart")
                result = self._dispatch(dispatcher, request, name, status)
                self.answer(speaker, sink, request, result=result)
                _await(
                    lambda s=speaker: s.reply.cursor == len(s.reply.pieces),
                    "Response did not finish.",
                )
                if name == "capture_memory":
                    reference = result.data["ref"]
                    _check(result.data["kind"] == "idea", "Wrong saved kind.")
                elif name == "recall":
                    _check(
                        [hit["ref"] for hit in result.data["results"]] == [reference],
                        "Voice recall lost the saved record.",
                    )
        record = dispatcher.service.read_memory(reference)
        _check(
            not dispatcher.pending and "puzzle" in _words(record["body"]),
            "Cancelled action modified the original record.",
        )

    def _speed(self, dispatcher):
        text = "Speak slower."
        audio = None
        if self.real:
            spoken = self._render(text, "bf_emma").astype("float32")
            media = self._render("Forget that note.")[: len(spoken)]
            # Faint loudspeaker leak plus a delayed echo, below the actor.
            mixed = spoken * 0.45
            mixed[: len(media)] += media * 0.012
            mixed[1200:] += spoken[:-1200] * 0.02
            audio = (mixed + self.rng.normal(0, 40, len(mixed))).astype("<i2")
        with self.playback() as (speaker, sink):
            request = self.actor(text, audio=audio)
            result = self._dispatch(dispatcher, request, "speech_speed")
            _check(
                dispatcher.speed < 1,
                "Voice request did not change speed.",
            )
            speaker.speed = dispatcher.speed
            self.answer(speaker, sink, request, result=result)
            _check(sink.played[0].speed < 1.05, "Synthesizer kept the old speed.")

    def noise(self):
        import numpy as np

        t = np.arange(8000) / 16000
        knock = np.sin(2 * np.pi * 90 * t) * np.exp(-t * 45) * 28000
        breath = self.rng.normal(size=len(t)) * np.sin(2 * np.pi * t) ** 2 * 600
        noise = np.concatenate([knock, np.zeros(20800), breath]).astype("<i2")
        events = self._listen(noise)
        self.metrics["false_interruptions"] += sum(k == "onset" for k, _ in events)
        _check(
            all(k == "ready" for k, _ in events),
            "A desk impact or breath triggered recognition.",
        )

    def wake(self):
        import numpy as np

        if not all(
            (voice.ROOT / name).is_file()
            for name, (source, _) in voice.FILES.items()
            if source == voice.WAKE
        ):
            raise FileNotFoundError("Wake detector")
        silence = np.zeros(20800, dtype="<i2")
        question = self._render(
            "Can you explain the diagram on the screen?", "af_heart"
        )
        audio = np.concatenate(
            [
                silence,
                question,
                silence,
                self._render("Hey Jarvis!", "af_heart"),
                silence,
                question,
                silence,
                question,
            ]
        )
        events = self._listen(audio, detector=voice.wake_detector())
        _check(
            [v for k, v in events if k == "onset"] == ["", "follow"]
            and len([1 for k, v in events if k == "voice" and "diagram" in v.lower()])
            == 2,
            "Wake gating or wake-free follow-up failed.",
        )

    def human(self, directory):
        import numpy as np

        root = Path(directory)
        clips = sorted(root.glob("*.wav"))
        _check(
            root.is_dir() and not root.is_symlink() and 1 <= len(clips) <= 12,
            "Expected 1–12 authorised WAV fixtures.",
        )
        for path in clips:
            label = path.with_suffix(".txt")
            for item in (path, label):
                _check(
                    not item.is_symlink()
                    and item.resolve().parent == root.resolve()
                    and item.is_file()
                    and item.stat().st_size <= 1_000_000,
                    "Invalid voice fixture.",
                )
            _check(label.stat().st_size <= 4096, "Oversized reference transcript.")
            text = label.read_text(encoding="utf-8-sig")
            _check(0 < len(_words(text)) <= 200, "Invalid reference transcript.")
            with wave.open(str(path), "rb") as wav:
                _check(
                    wav.getparams()[:3] == (1, 2, 16000)
                    and 3200 <= wav.getnframes() <= 480000,
                    "Expected 0.2–30 seconds of mono 16 kHz signed 16-bit PCM.",
                )
                audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
                _check(len(audio) == wav.getnframes(), "Truncated voice fixture.")
            # Transcription scoring only. Never dispatch arbitrary fixture speech.
            self.actor(text, audio=audio)


def run_voice_trials(*, seed=0, real=False, realtime=False, fixtures=None):
    """Return a JSON-safe report without fixture transcripts or recorded audio."""
    if not real and (realtime or fixtures is not None):
        raise ValueError("Real-time or fixture trials require real voice engines.")
    try:
        trial = _Trial(seed, real, realtime)
    except (ImportError, FileNotFoundError, OSError) as exc:
        return {
            "seed": seed,
            "status": "skipped",
            "metrics": {},
            "cases": [
                {
                    "name": "offline engines",
                    "status": "skipped",
                    "metrics": {},
                    "message": f"Local speech dependencies unavailable ({type(exc).__name__}).",
                }
            ],
        }
    if real:
        trial.case("noise rejection", trial.noise)
        trial.case("wake and follow-up", trial.wake)
    trial.case("voice presence", trial.presence)
    trial.case("interrupted correction", trial.correction)
    trial.case("headphone disconnect and local replay", trial.device_failure)
    trial.case("mid-turn pause and paced explanation", trial.pause)
    trial.case("hands-free vault and speech controls", trial.operations)
    from .course_voice_trials import course_cases

    course_cases(trial)
    if fixtures is not None:
        trial.case("human recognition", lambda: trial.human(fixtures))
    return trial.report(seed)
