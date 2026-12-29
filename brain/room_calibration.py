"""One local comparison. No dialogue, speech-event or persistence callbacks."""

import time
from queue import Empty, SimpleQueue
from threading import Event, Thread

from . import course_audio, speech_models, voice

SECONDS = 8
RATE = 16000
BLOCK = 320
PARAKEET = "Parakeet"
BASE = "Whisper Base"
TURBO = voice.TURBO
BUSY = "Wait for the current work or playback to finish."


def blocked(room):
    listener = room.listener
    if room.turbo_setup.worker is not None:
        return "Finish or cancel Turbo setup before recording."
    if room.model_settings.pending:
        return "Wait for model settings to finish before recording."
    if room.dictating or room.mic_mode != "off" or not listener.stop.is_set():
        return "Stop the study room microphone before recording."
    if room.heard_origin or room.append_draft or room.dictated:
        return "Finish or discard the speech draft first."
    if room.current_review() is not None or room.context.pending:
        return "Finish the pending review first."
    if room.session.window or room.shortcuts.get():
        return "Stop window capture and shortcuts before recording."
    if (
        room.running_turn is not None
        or (room.native and not room.native.delivered)
        or room.speaker.playback_pending()
        or any(
            job and not job.finished
            for job in (room.coordinator.side, room.coordinator.work)
        )
    ):
        return BUSY
    return ""


def _words(name, pcm, hints, cancelled, active):
    # Never use the live engine here. Its fallback could label a Whisper
    # transcript as Parakeet, and its state belongs to the conversation.
    if name == PARAKEET:
        import numpy as np

        model = speech_models.load_parakeet()
        samples = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
        return model.recognize(samples).strip() if active() else ""
    if name == BASE:
        model = course_audio.Transcriber(can_transcribe=active)
        model.hotwords = hints
        return model.words(pcm) if active() else ""
    model = speech_models.load_turbo(stop=cancelled)
    try:
        return model.words(pcm, hotwords=hints) if active() else ""
    finally:
        model.close()


def _recovery(phrase, pcm, words, active):
    """Distinguish a transcript veto from an actual acoustic decision."""
    try:
        gate = voice.wake_detector(phrase, experimental=True)
        verify = gate.verifier
        if not callable(verify):
            return "unavailable"
        checked = False

        def observe(audio, hey):
            nonlocal checked
            # Loading the optional verifier can outlast the comparison.
            if not active():
                return False
            result = verify(audio, hey)
            checked = True
            return result

        # This gate belongs only to this trial. Let it decide eligibility and
        # which form to score, without duplicating its transcript rules here.
        gate.verifier = observe
        matched = gate.matches_clip(pcm, words)
        if gate.verifier is None:  # Inference failed inside matches_clip.
            return "unavailable"
        if not checked:
            return "skipped"
        return "recovered" if matched else "miss"
    except Exception:  # noqa: BLE001 - keep the exact result and no native details
        return "unavailable"


def _wake(rows, pcm, recognizer, hints, phrase, experimental, active):
    if recognizer == "Automatic":
        name = BASE if hints or PARAKEET not in rows else PARAKEET
    elif recognizer == "Whisper":
        name = BASE
    elif recognizer == TURBO:
        name = TURBO
    else:
        return None
    if name not in rows:
        return None
    words = rows[name]
    try:
        gate = voice.wake_detector(phrase)
        if not active():
            return None
        exact = gate.matches_clip(pcm, words)
    except Exception:  # noqa: BLE001 - a missing wake runtime doesn't invalidate ASR
        return None
    result = {"model": name, "exact": exact}
    if experimental and not exact and active():
        result["recovery"] = _recovery(phrase, pcm, words, active)
    return result


def _mono(raw, channels, channel):
    import numpy as np

    samples = np.frombuffer(raw, dtype="<i2").reshape(-1, BLOCK, channels)
    if channel == "Auto":
        # Match voice.input_blocks, including a mono plug in either socket.
        index = np.abs(samples.astype(np.int32)).max(axis=1).argmax(axis=1)
        mono = samples[np.arange(len(samples)), :, index]
    else:
        mono = samples[:, :, int(channel) - 1]
    if len(mono) < 10 or np.abs(mono.astype(np.int32)).max() < 99:
        return b""
    return mono.tobytes()


class Trial:
    """The IPC reader can revoke a queued start before the controller sees it."""

    def __init__(self, request):
        self.request = request
        self.cancelled = Event()
        self.stop = Event()
        self.events = SimpleQueue()

    def cancel(self):
        self.cancelled.set()
        self.stop.set()
        self._discard()

    def _discard(self):
        # A stalled controller may never poll again. Release queued transcripts
        # now, keeping only the signal that the worker has released its resources.
        while True:
            try:
                event = self.events.get_nowait()
            except Empty:
                return
            if event.get("stage") == "done":
                self.events.put(event)
                return

    def _capture(self, expected, limit):
        import sounddevice as sd

        prefs = voice.preferences()
        device, channels, name = voice.resolve(sd, "input", prefs["input"])
        channel = prefs["channel"]
        if (name, channel) != expected or channel not in ("Auto", "1", "2"):
            raise ValueError
        if channel == "2" and channels != 2:
            raise ValueError
        raw = bytearray()
        damaged = False

        def receive(data, frames, _timing, status):
            nonlocal damaged
            if self.stop.is_set():
                return
            if status or frames != BLOCK or len(data) != BLOCK * channels * 2:
                damaged = True
                self.stop.set()
                return
            raw.extend(data)
            if len(raw) >= limit * RATE * channels * 2:
                self.stop.set()

        if self.stop.is_set():
            return b"", None
        stream = sd.RawInputStream(
            callback=receive,
            device=device,
            samplerate=RATE,
            channels=channels,
            dtype="int16",
            blocksize=BLOCK,
        )
        try:
            if not self.stop.is_set():
                stream.start()
                self.events.put({"stage": "recording", "seconds": limit})
                # Bound wall time even when the driver stops delivering blocks.
                self.stop.wait(limit)
                self.stop.set()
                stream.abort()
        finally:
            stream.close()
        try:
            if damaged:
                raise ValueError
            if self.cancelled.is_set():
                return b"", None
            self.events.put(
                {"stage": "comparing", "seconds": len(raw) / (RATE * channels * 2)}
            )
            return _mono(raw, channels, channel), prefs.get("recognizer", "Automatic")
        finally:
            raw.clear()

    def run(
        self,
        listener,
        expected,
        hints,
        phrase,
        experimental,
        output_available,
        preparation_lock,
    ):
        def active():
            # A recognizer can finish before the next output watchdog tick.
            # Check at each handoff before sharing the clip with another model.
            if self.cancelled.is_set():
                return False
            if output_available is not None and not output_available():
                self.cancel()
            return not self.cancelled.is_set()

        try:
            if not listener.lock.acquire(blocking=False):
                raise ValueError
            try:
                pcm, recognizer = self._capture(expected, 3 if phrase else SECONDS)
            finally:
                listener.lock.release()
            if not pcm:
                self.events.put(
                    {"error": "Too short or quiet. Check the input and try again."}
                )
                return
            rows = {}
            for name in (PARAKEET, BASE, TURBO):
                if not active():
                    return
                start = time.perf_counter()
                row = {"name": name}
                try:
                    words = _words(name, pcm, hints, self.cancelled, active)
                    if not isinstance(words, str) or len(words) > 4096:
                        raise ValueError
                    rows[name] = words
                    row.update(
                        text=words, ms=round(1000 * (time.perf_counter() - start))
                    )
                except Exception:  # noqa: BLE001 - no native diagnostics in IPC or logs
                    row["unavailable"] = True
                if not active():
                    return
                self.events.put({"stage": "result", "row": row})
            if phrase and active():
                wake = _wake(rows, pcm, recognizer, hints, phrase, experimental, active)
                if active():
                    self.events.put({"stage": "wake", "wake": wake})
        except Exception:  # noqa: BLE001 - driver errors can contain private details
            self.events.put(
                {"error": "Check the saved microphone and channel, then try again."}
            )
        finally:
            # Cancellation can precede the end of inference. Only the worker
            # knows when it is safe to prepare another lesson clip.
            preparation_lock.release()
            # A result may have raced cancellation between its check and put.
            if self.cancelled.is_set():
                self._discard()
            self.events.put({"stage": "done"})


class Calibration:
    def __init__(self):
        self.current = None

    def cancel(self):
        if self.current:
            self.current.cancel()

    def dispatch(self, room, data, *, output_available=None):
        op = data.get("op")
        request = data.get("request")
        if type(request) is not int or request < 1:
            return
        if op in ("cancel", "stop"):
            if self.current and self.current.request == request:
                if op == "cancel":
                    self.cancel()
                else:
                    self.current.stop.set()
            return
        if op != "start":
            return
        # The prompt shown at Record owns the time limit. Saved preferences
        # and the idle listener can disagree after another client saves.
        phrase = data.get("wake")
        experimental = data.get("experimental", False)
        if (
            "wake" not in data
            or phrase not in (None, "Athena", "Hey Athena")
            or type(experimental) is not bool
            or (experimental and phrase is None)
        ):
            room.emit("calibration", request=request, error="Choose a test phrase.")
            return
        self.poll(room)
        if room.closed:
            return
        problem = blocked(room)
        if self.current:
            problem = "The previous test is finishing. Try again shortly."
        elif room.listener.lock.locked() or room.listener.decode_lock.locked():
            problem = "The microphone is still busy. Try again shortly."
        if problem:
            room.emit("calibration", request=request, error=problem)
            return
        trial = data.get("_trial") or Trial(request)
        if not isinstance(trial, Trial) or trial.request != request:
            return
        if trial.cancelled.is_set():
            room.emit("calibration", request=request, stage="cancelled")
            return
        listener = room.listener
        preparation_lock = room.speaker.preparation_lock
        args = (
            listener,
            (data.get("input"), data.get("channel")),
            listener.engine.hotwords,
            phrase,
            experimental,
            output_available,
            preparation_lock,
        )
        if not preparation_lock.acquire(blocking=False):
            room.emit("calibration", request=request, error=BUSY)
            return
        self.current = trial
        try:
            Thread(target=trial.run, args=args, daemon=True).start()
        except Exception:  # noqa: BLE001 - no worker to release the reservation
            self.current = None
            preparation_lock.release()
            room.emit(
                "calibration",
                request=request,
                error="Couldn't start the test. Try again.",
            )

    def poll(self, room):
        trial = self.current
        if not trial:
            return
        if blocked(room):
            self.cancel()
        while True:
            try:
                event = trial.events.get_nowait()
            except Empty:
                return
            if event.get("stage") == "done":
                self.current = None
            if trial.cancelled.is_set():
                if self.current:
                    continue
                event = {"stage": "cancelled"}
            room.emit("calibration", request=trial.request, **event)
            if not self.current:
                return
