"""Synthetic Study Along trials for the isolated voice worker.

The player and panel are scripted. Only built-in tracks or their scripted
transcripts enter this path. Keep file-based recognition in voice_trials.
"""

from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

from . import course_host, voice
from .activity import Activity
from .live_session import Chat
from .memory import MemoryService
from .playback import playback_command
from .voice_trials import _await, _check, _distance, _pcm, _words

SOURCE = {
    "kind": "video",
    "title": "The printing press",
    "url": "https://study.invalid/press",
}
CAPTION = "Rollers move each sheet under the plate."
INK = ("Ink transfers the image.", "Fresh ink coats the letters before each print.")
PAPER = ("Rollers move the paper.", "They pull each sheet through the press.")
INPUT = ("Changing the input can change the print.",)
OPENING = (
    "How does a language model use input text? "
    "The hardware stays the same, but my mental picture changes. "
    "I picture ink going through a printing press. For the next print to look different"
)
CONTINUATION = "would the press itself have to change or could the input explain it?"


class _Tutor(Chat):
    """Exercise Host.generate and Chat.stream with a fixed, local transport."""

    model = "fixture"
    quick = None

    def __init__(self):
        self.requests = []
        self.grounded = 0

    @property
    def calls(self):
        return len(self.requests)

    def for_turn(self, request):
        self.request = request
        return self

    def _stream(self, question, history, image, stopped, style):
        self.requests.append(self.request)
        self.grounded += int(CAPTION in question and image is None)
        words = _words(self.request)
        answer = INPUT if "input" in words else PAPER if "paper" in words else INK
        for phrase in answer:
            yield phrase + " "


class _Course:
    def __init__(self, trial, service, speaker, sink, wake):
        self.trial, self.speaker, self.sink = trial, speaker, sink
        self.metrics = trial.case_metrics
        self.metrics.update(
            steps=[],
            extra_requests=0,
            duplicate_requests=0,
            lost_requests=0,
            premature=0,
        )
        self.sent = []
        self.tutor = trial.recording = _Tutor()
        # Never construct a speaker that could consult real audio settings.
        with patch.object(course_host, "Speaker", return_value=speaker):
            self.host = course_host.Host(service, self.sent.append, cloud=self.tutor)
        self.host.dispatch({"op": "open", "source": SOURCE, "planAware": True})
        activity = self.host.activity
        # Two simulated seconds of a captioned course at 1.5x, then pause
        # at the question. No browser, native messaging or player is opened.
        clock = activity.started_at
        activity.timer = lambda: clock
        for seq, at in enumerate((24, 27)):
            self.post(
                "sample", seq=seq, at=at, rate=1.5, playing=not seq, caption=CAPTION
            )
            clock += 2
        self.post("read_aloud", enabled=True)
        listener = self.host.listener
        if trial.real:
            listener.engine = trial.listener.engine
            self.metrics["false_interruptions"] = 0
        with patch.object(listener, "start", lambda mode: listener.stop.clear()):
            self.post("mic_mode", mode="conversation" if wake else "chat")
        self.actions = 0
        execute = self.host.actions.execute

        def audit(*args, **kwargs):
            self.actions += 1
            return execute(*args, **kwargs)

        self.host.actions.execute = audit

    def post(self, op, **fields):
        activity = self.host.activity
        event = dict(op=op, session=activity.session, epoch=activity.epoch, **fields)
        if op != "sample":
            event["commandId"] = self.host.command_id + 1
        self.host.dispatch(event)
        return event

    def drain(self):
        while not self.host.queue.empty():
            self.host.dispatch(self.host.queue.get_nowait())

    def submit(self, text):
        # Stand in for the panel's routing only. The host still interprets the
        # actual words, claims the submission and assembles the course prompt.
        if playback_command(text):
            self.post("playback", text=text)
            return
        serial = self.host.last_submission_id + 1
        self.post(
            "coordinate", action="interpret", id=serial, query=text, mode="follow"
        )
        if self.sent[-1]["op"] != "ordinary":
            return
        self.post("cancel", replace=True, id=serial)
        packet = self.post("ask", id=serial, question=text, mode="follow")
        # A duplicate delivery must not cause another call or checkpoint.
        self.host.dispatch(packet)
        worker = getattr(self.host, "inference", None)
        if worker:
            worker.join(5)
            _check(not worker.is_alive(), "The fixture reply stalled.")
        self.drain()

    def latency(self, row, kind, start, end):
        if not self.trial.realtime:
            return
        delay = round((end - start) * 1000)
        _check(delay >= 0, "Reply started before the end of the utterance.")
        row[kind + "_ms"] = delay
        self.trial.latencies.setdefault(kind, []).append(delay)

    def speak(
        self,
        name,
        text,
        actor,
        *,
        expected=None,
        required=(),
        audio=None,
        clean=None,
        detector=None,
        earliest=0,
        wake_start=None,
    ):
        """One intended turn, even if recognition produces zero or many sends."""
        trial, sink = self.trial, self.sink
        before, played = self.tutor.calls, len(sink.played)
        first = len(sink.signals)
        step = {"name": name, "actor": actor if trial.real else "scripted"}
        self.metrics["steps"].append(step)
        inputs, onsets = [], []

        def observe(key, value, offset, start):
            if key in ("holding", "ack", "resumed", "parked", "failed"):
                step.setdefault("draft_events", []).append(key)
            if key == "onset":
                onsets.append((monotonic(), start))
                if not text or (wake_start is not None and offset < wake_start):
                    self.metrics["false_interruptions"] += 1
            if key == "voice":
                inputs.append(value)
                if name in ("resume", "repeat"):
                    step["playback"] = playback_command(value)
                self.metrics["premature"] += int(offset < earliest)
                if trial.real:
                    step.setdefault("voice_at_input_ms", []).append(round(offset / 16))
                    if offset < earliest:
                        step["before_continuation_ms"] = round((earliest - offset) / 16)
            seen = len(self.sent)
            listener = self.host.listener
            self.host.queue_mic(listener.stop, key, value)
            self.drain()
            for event in self.sent[seen:]:
                if event["op"] == "mic" and event["key"] == "voice":
                    self.submit(event["text"])

        if trial.real:
            if audio is None:
                audio = trial._render(text, actor)
            trial._listen(
                audio,
                listener=self.host.listener,
                detector=detector,
                observe=observe,
                reference=clean,
            )
        else:
            for key, value in (("ready", "chat"), ("onset", ""), ("voice", text)):
                observe(key, value, 0, 0)

        requests = self.tutor.requests[before:]
        wanted = int(expected is not None)
        step.update(
            onsets=len(onsets),
            submissions=len(inputs),
            requests=len(requests),
            word_errors=_distance(_words(text), _words(" ".join(inputs))),
            reference_words=len(_words(text)),
        )
        self.metrics["extra_requests"] += max(0, len(requests) - wanted)
        self.metrics["duplicate_requests"] += len(requests) - len(set(requests))
        self.metrics["lost_requests"] += max(0, wanted - len(requests))
        if trial.real:
            trial.metrics["word_errors"] += step["word_errors"]
            trial.metrics["reference_words"] += step["reference_words"]
            trial.metrics["premature_submissions"] += self.metrics["premature"]
            trial.metrics["missed_turns"] += int(bool(text) and not inputs)
            trial.metrics["false_interruptions"] += self.metrics["false_interruptions"]
        if wanted:
            # One request must contain the essential clauses in order.
            words = iter(_words(requests[0])) if requests else iter(())
            step["intact"] = all(word in words for word in required)
        _check(
            not self.metrics.get("false_interruptions"),
            "Non-learner audio interrupted playback.",
        )
        _check(
            "ack" not in step.get("draft_events", ()), "Unrequested acknowledgement."
        )
        _check(
            not self.metrics["premature"], "The listener submitted during the pause."
        )
        _check(
            len(inputs) == int(bool(text)), "Unexpected number of final voice events."
        )
        _check(len(requests) == wanted, "Missing or extra course request.")
        _check(step.get("intact", True), "Lost or reordered part of a course question.")
        if not text:
            return
        # A draft can have two real speech onsets but only one submission.
        _check(
            1 <= len(onsets) <= (2 if earliest else 1),
            "Unexpected learner onset count.",
        )
        if detector:
            _await(lambda: len(sink.played) > played, "No wake feedback.")
            _check(sink.played[played].text == "Yes?", "Missing wake feedback.")
            self.latency(step, "wake_to_cue", onsets[0][0], sink.signals[first][1])
            played += 1
            first += 1
        _await(
            lambda: len(sink.played) > played or sink.errors,
            "No meaningful course reply.",
        )
        _check(len(sink.played) > played, "Course speech failed.")
        if expected:
            _check(sink.played[played].text == expected, "Wrong first course answer.")
        if trial.realtime:
            kind = "course_answer" if wanted else "replay"
            if "pause_seconds" in self.metrics:
                kind = "held_answer"
            self.latency(step, kind, trial.last_end, sink.signals[first][1])
            if name == "correction":
                import numpy as np

                begin = np.flatnonzero(np.abs(clean.astype("int32")) > 300)[0]
                detected, start = onsets[0]
                self.latency(
                    step, "speech_to_stop", start + int(begin) / 16000, sink.stop_time
                )
                self.latency(step, "onset_to_stop", detected, sink.stop_time)

    def close(self):
        host = self.host
        host.stop_mic()
        host.cancel()
        activity = host.activity
        activity.stop()
        host.resources.close()
        with host.lib.transaction() as conn:
            other = conn.execute(
                "SELECT COUNT(*) FROM documents WHERE kind != 'activity'"
            ).fetchone()[0]
        # Read persisted playback and question positions in a fresh invitation.
        fresh = Activity(host.lib, SOURCE)
        try:
            questions = fresh.state["questions"]
            point = fresh.return_point()
            self.metrics.update(
                requests=self.tutor.calls,
                grounded=self.tutor.grounded,
                actions=self.actions,
                extra_documents=other,
                bookmarks=len(fresh.state["bookmarks"]),
                pending=bool(host.actions.pending),
                saved_at=fresh.saved,
                speed=fresh.state["speed"],
                questions_at=[q["at"] for q in questions],
                return_at=point["at"] if point else None,
            )
            _check(
                not (
                    self.actions
                    or other
                    or fresh.state["bookmarks"]
                    or host.actions.pending
                ),
                "Unexpected course action, pending review or saved document.",
            )
            _check(
                fresh.saved == 27
                and fresh.state["speed"] == 1.5
                and fresh.state["covered"] == [[24, 27]]
                and (
                    not questions
                    or (
                        point
                        and point["at"] == 27
                        and point["id"] == questions[-1]["id"]
                    )
                )
                and all(q["at"] == 27 for q in questions),
                "Lost course position.",
            )
            _check(
                self.tutor.grounded == self.tutor.calls
                and [q["question"] for q in questions] == self.tutor.requests,
                "Missing, repeated or ungrounded course question.",
            )
        finally:
            fresh.stop()


def _nuisance(rng):
    """Two damped desk impacts, then an exhale over a quiet noise floor."""
    import numpy as np

    t = np.arange(32000) / 16000
    noise = rng.normal(0, 24, len(t))
    for when in (0.08, 0.32):
        x = np.maximum(0, t - when)
        noise += (
            18000 * np.sin(2 * np.pi * 91 * x) + 6000 * np.sin(2 * np.pi * 260 * x)
        ) * np.exp(-48 * x)
    breath = np.sin(np.pi * np.clip((t - 0.85) / 0.95, 0, 1)) ** 2
    noise += breath * rng.normal(0, 620, len(t))
    return noise.astype("<i2")


def _recovery(course, resume_actor="am_michael"):
    trial, sink, speaker = course.trial, course.sink, course.speaker
    correction = "No, I meant the paper. Why does the paper move?"
    clean = trial._render(correction, "af_bella") if trial.real else None
    sink.block_at = 1
    course.speak(
        "opening",
        "Why does the press need ink?",
        "am_michael",
        expected=INK[0],
        required=("press", "ink"),
    )
    _check(sink.partial.wait(8), "The second phrase never started.")
    interrupted = speaker.reply
    audio = None
    if trial.real:
        import numpy as np

        course.speak("desk and breath", "", "noise", audio=_nuisance(trial.rng))
        _check(speaker.speaking.is_set(), "Playback stopped during background noise.")
        # Feed back only the prefix the virtual output actually consumed.
        echo = _pcm(sink.fragment)
        audio = clean.astype("float32")
        n = min(len(echo), len(audio))
        audio[:n] += 0.018 * echo[:n]
        audio = np.clip(audio, -32768, 32767).astype("<i2")
        course.metrics["overlap_ms"] = round(n / 16)
    sink.block_at = None
    sink.disconnect_at = 2
    course.speak(
        "correction",
        correction,
        "af_bella",
        audio=audio,
        clean=clean,
        expected=PAPER[0],
        required=("paper", "move"),
    )
    _await(lambda: sink.errors, "Disconnect never surfaced.")
    course.metrics.update(
        cursor_interrupted=interrupted.cursor,
        cursor_disconnected=speaker.reply.cursor,
        output_failures=sink.faults,
    )
    _check(
        sink.stop_time is not None and interrupted.cursor == 1,
        "Interrupted output advanced the cursor.",
    )
    _check(
        speaker.reply.cursor == 1
        and "Resume" in sink.errors.pop()
        and sink.faults == len(speaker._OUTPUT_RETRY),
        "Incorrect disconnect recovery.",
    )
    sink.disconnect_at = None
    course.speak("resume", "Resume speech.", resume_actor)
    _await(lambda: speaker.reply.cursor == 2, "Resume lost the incomplete sentence.")
    course.metrics["cursor_resumed"] = speaker.reply.cursor
    course.speak("repeat", "Repeat the last sentence.", "bm_george")
    course.metrics["cursor_repeated"] = speaker.reply.cursor
    _check(
        speaker.reply.cursor == 2
        and [clip.text for clip in sink.played] == [INK[0], *PAPER, PAPER[-1]],
        "Replay skipped, duplicated or leaked stale audio.",
    )


def _quiet(course):
    import numpy as np

    trial = course.trial
    if not all(
        (voice.ROOT / name).is_file()
        for name, (source, _) in voice.FILES.items()
        if source == voice.WAKE
    ):
        raise FileNotFoundError("Wake detector")
    silence = np.zeros(20800, dtype="<i2")
    media = trial._render("Remember this video idea, puzzle games.", "am_michael")
    wake = trial._render("Hey Jarvis!", "af_heart")
    before = np.concatenate((silence, media, silence))
    prefix = np.concatenate((before, wake, silence))
    left = trial._render("Why does the paper", "bf_emma")
    right = trial._render("move through the press?", "bf_emma")
    gap = np.zeros(6400, dtype="<i2")
    learner = np.concatenate((left, gap, right))
    quiet = learner * 0.13
    background = trial.rng.normal(0, 26, len(quiet))
    n = min(len(media), len(quiet))
    background[:n] += 0.008 * media[:n]
    mixed = np.clip(quiet + background, -32768, 32767).astype("<i2")
    power = np.mean(quiet**2)
    course.metrics.update(
        learner_rms_dbfs=round(10 * np.log10(power / 32768**2), 1),
        mixture_snr_db=round(10 * np.log10(power / np.mean(background**2)), 1),
        overlap_ms=round(n / 16),
    )
    course.speak(
        "quiet question",
        "Why does the paper move through the press?",
        "bf_emma",
        expected=PAPER[0],
        required=("paper", "move", "press"),
        audio=np.concatenate((prefix, mixed)),
        clean=np.pad(learner, (len(prefix), 0)),
        detector=voice.wake_detector(),
        earliest=len(prefix) + len(left) + len(gap),
        wake_start=len(before),
    )


def _pause(course, seconds):
    import numpy as np

    trial = course.trial
    left = trial._render(OPENING, "bm_george")
    right = trial._render(CONTINUATION, "bm_george")
    # Trim synthesis padding so the inserted pause has a known duration.
    left = left[: np.flatnonzero(np.abs(left.astype("int32")) > 300)[-1] + 1]
    right = right[np.flatnonzero(np.abs(right.astype("int32")) > 300)[0] :]
    gap = np.zeros(16000 * seconds, dtype="<i2")
    course.metrics["pause_seconds"] = seconds
    course.speak(
        "combined question",
        OPENING + " " + CONTINUATION,
        "bm_george",
        expected=INPUT[0],
        required=(
            "language",
            "input",
            "hardware",
            "picture",
            "press",
            "different",
            "press",
            "change",
            "input",
            "explain",
        ),
        audio=np.concatenate((left, gap, right)),
        earliest=len(left) + len(gap),
    )


def _session(trial, exercise, *, wake=False):
    with TemporaryDirectory() as work, trial.playback() as (speaker, sink):
        root = Path(work)
        with closing(MemoryService(root / "vault", root / "index.db", {})) as service:
            course = _Course(trial, service, speaker, sink, wake)
            try:
                exercise(course)
            finally:
                course.close()


def course_cases(trial):
    trial.case("course interruption and reconnect", lambda: _session(trial, _recovery))
    if trial.real:
        # Keep a paired control. A single word added by recognition can
        # turn a playback request into a new discussion.
        trial.case(
            "course reconnect with Emma",
            lambda: _session(trial, lambda course: _recovery(course, "bf_emma")),
        )
        trial.case(
            "course quiet speech and overlap",
            lambda: _session(trial, _quiet, wake=True),
        )
        for pause in (2, 5, 12):
            trial.case(
                f"course pause {pause}s",
                lambda p=pause: _session(trial, lambda course: _pause(course, p)),
            )
