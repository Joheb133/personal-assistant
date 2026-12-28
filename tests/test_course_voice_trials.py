import json

import pytest

from brain import course_host, voice
from brain import course_voice_trials as course
from brain import voice_trials as trials


@pytest.fixture
def trial(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("The synthetic course reached a device, provider or local setting.")

    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.setenv("AI_TEACHER_LEGACY_VAULTS", "invalid personal configuration")
    monkeypatch.setattr(voice, "preferences", forbidden)
    monkeypatch.setattr(voice, "synthesizer", forbidden)
    monkeypatch.setattr(voice.Listener, "start", forbidden)
    monkeypatch.setattr(course_host, "LocalChat", forbidden)
    monkeypatch.setattr(course_host, "local_runtime", forbidden)
    return trials._Trial(41, False, False)


def test_scripted_recovery_checks_real_calls_clips_and_reopened_lesson(trial):
    course.course_cases(trial)
    result = trial.report(41)
    assert result["status"] == "passed"
    assert result["metrics"]["recorded_responses"] == 2
    metrics = result["cases"][0]["metrics"]
    assert [step["requests"] for step in metrics["steps"]] == [1, 1, 0, 0]
    assert metrics["output_failures"] == 4
    assert metrics["cursor_interrupted"] == metrics["cursor_disconnected"] == 1
    assert metrics["cursor_resumed"] == metrics["cursor_repeated"] == 2
    assert metrics["questions_at"] == [27, 27]
    assert metrics["saved_at"] == metrics["return_at"] == 27
    assert metrics["speed"] == 1.5
    assert metrics["requests"] == metrics["grounded"] == 2
    assert not (
        metrics["actions"] or metrics["extra_documents"] or metrics["bookmarks"]
    )
    assert not (
        metrics["lost_requests"] or metrics["extra_requests"] or metrics["pending"]
    )
    assert "false_interruptions" not in metrics
    assert "_ms" not in json.dumps(result)


def test_repeating_the_wrong_phrase_fails_even_with_two_correct_requests(
    trial, monkeypatch
):
    replay = voice.Speaker.replay

    def broken(speaker, command):
        return replay(speaker, "restart" if command == "last 1" else command)

    monkeypatch.setattr(voice.Speaker, "replay", broken)
    course.course_cases(trial)
    case = trial.cases[0]
    assert case["status"] == "failed"
    assert case["metrics"]["requests"] == 2
    assert "stale audio" in case["message"]


def _deliver(trial, events, **kwargs):
    """Local final events through the same mic and action path, without engines."""
    trial.listener = voice.Listener(None)
    trial.create = trials._Trial(41, False, False).create
    trial.real = True
    trial.metrics.update(
        word_errors=0,
        reference_words=0,
        premature_submissions=0,
        missed_turns=0,
        false_interruptions=0,
    )

    def listen(audio, *, observe, **_):
        for key, text, sample in events:
            observe(key, text, sample, 0)

    trial._listen = listen
    trial.case(
        "course",
        lambda: course._session(
            trial,
            lambda session: session.speak(
                "fixture", actor="fixture", audio=b"", **kwargs
            ),
        ),
    )
    return trial.cases[0]


@pytest.mark.parametrize("split", [True, False])
def test_timed_pause_checks_requests_even_when_the_words_are_perfect(trial, split):
    full = course.OPENING + " " + course.CONTINUATION
    events = [("onset", "", 0)]
    if split:
        events += [("voice", course.OPENING, 16000), ("onset", "", 36000)]
    else:
        events += [("holding", "", 16000), ("resumed", "", 36000)]
    events.append(("voice", course.CONTINUATION if split else full, 64000))
    result = _deliver(
        trial,
        events,
        text=full,
        expected=course.INPUT[0],
        required=("language", "different", "press", "change", "explain"),
        earliest=32000,
    )
    metrics = result["metrics"]
    assert result["status"] == ("failed" if split else "passed")
    assert metrics["steps"][0]["word_errors"] == 0
    assert metrics["steps"][0]["intact"] is (not split)
    assert metrics["premature"] == metrics["extra_requests"] == int(split)
    assert metrics["duplicate_requests"] == 0
    assert metrics["questions_at"] == [27] * (1 + split)


@pytest.mark.parametrize("copies", [0, 2])
def test_missing_or_twice_submitted_question_cannot_pass(trial, copies):
    text = "Why does the paper move?"
    events = [("onset", "", 0), ("voice", text, 16000)] * copies
    result = _deliver(
        trial, events, text=text, expected=course.PAPER[0], required=("paper",)
    )
    assert result["status"] == "failed"
    metrics = result["metrics"]
    assert metrics["lost_requests"] == int(not copies)
    assert (
        metrics["duplicate_requests"] == metrics["extra_requests"] == int(copies == 2)
    )


def test_a_false_media_command_is_counted_even_if_the_host_saves_it(trial):
    events = [
        ("onset", "", 0),
        ("voice", "Remember this video idea, puzzle games.", 16000),
    ]
    result = _deliver(trial, events, text="")
    assert result["status"] == "failed"
    metrics = result["metrics"]
    assert metrics["false_interruptions"] == 1
    assert metrics["extra_documents"] == metrics["actions"] == 1
    assert "puzzle games" not in json.dumps(result)


def test_overlap_clock_uses_learner_only_and_keeps_draining_after_submission(
    monkeypatch,
):
    np = pytest.importorskip("numpy")
    trial = trials._Trial(41, False, True)
    listener = voice.Listener(None)
    clock = [0]
    monkeypatch.setattr(trials, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        trials, "sleep", lambda delay: clock.__setitem__(0, clock[0] + delay)
    )

    def consume(mode, blocks, capture, detector, stop):
        for i, block in enumerate(blocks):
            assert len(block) == 640
            if i in (49, 74):
                capture("voice", "Synthetic")

    monkeypatch.setattr(listener, "consume", consume)
    received = []
    mixed = np.full(16000, 800, dtype="<i2")
    clean = np.pad(mixed[:3200], (0, 12800))
    trial._listen(
        mixed,
        listener=listener,
        reference=clean,
        observe=lambda *event: received.append(event),
    )
    assert trial.last_end == pytest.approx(0.5)
    assert [event[2] for event in received] == [11200, 19200]
    assert clock[0] == pytest.approx(3.3)
    with pytest.raises(trials.TrialFailure, match="Misaligned"):
        trial._listen(mixed, listener=listener, reference=clean[:-1])


def test_acceleration_preserves_frame_spacing_during_async_decode_only(
    trial, monkeypatch
):
    np = pytest.importorskip("numpy")
    listener = voice.Listener(None)
    waits = []
    monkeypatch.setattr(trials, "sleep", waits.append)

    def consume(mode, blocks, capture, detector, stop):
        for i, block in enumerate(blocks):
            if i in (15, 30):
                capture("decoding")
            elif i == 19:
                capture("holding")
            elif i == 32:
                capture("voice", "Done.")

    monkeypatch.setattr(listener, "consume", consume)
    trial._listen(np.zeros(16000, dtype="<i2"), listener=listener)
    assert waits == [0.02] * 6
    assert not any(trial.latencies.values())
