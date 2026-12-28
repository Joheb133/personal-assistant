import json
import wave

import pytest

from brain import voice
from brain import voice_trials as trials
from brain.capabilities import Dispatcher


def test_offline_voice_regression_is_reproducible_without_settings_devices_or_models(
    monkeypatch,
):
    def forbidden(*args, **kwargs):
        pytest.fail("Voice trial touched a real device, preference or model")

    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.setenv("AI_TEACHER_LEGACY_VAULTS", "invalid personal configuration")
    monkeypatch.setattr(voice, "preferences", forbidden)
    monkeypatch.setattr(voice, "synthesizer", forbidden)
    monkeypatch.setattr(voice.Listener, "start", forbidden)
    report = trials.run_voice_trials(seed=9)
    assert report == trials.run_voice_trials(seed=9)
    assert report["status"] == "passed" and report["mode"] == "scripted"
    assert all(case["status"] == "passed" for case in report["cases"])
    assert all("median_ms" not in name for name in report["metrics"])
    cases = {case["name"]: case["metrics"] for case in report["cases"]}
    assert cases["headphone disconnect and local replay"]["simulated_disconnects"] == 4
    assert report["metrics"]["turns"] == len(report["events"]) == 7
    assert [event["operation"] for event in report["events"]] == [
        "help",
        "capture_memory",
        "recall",
        "get_briefing",
        "revise_memory",
        "revise_memory",
        "speech_speed",
    ]
    assert report["events"][-2]["status"] == "cancelled"


def test_failed_dispatch_cannot_pass_silently(monkeypatch):
    def failed(*args, **kwargs):
        raise RuntimeError("sensitive exception detail")

    monkeypatch.setattr(Dispatcher, "dispatch", failed)
    report = trials.run_voice_trials()
    assert report["status"] == "failed"
    assert "sensitive" not in json.dumps(report)
    assert any(case["message"] == "RuntimeError" for case in report["cases"])


def test_models_are_opt_in_and_missing_assets_are_skipped(monkeypatch, tmp_path):
    with pytest.raises(ValueError):
        trials.run_voice_trials(realtime=True)
    with pytest.raises(ValueError):
        trials.run_voice_trials(fixtures=tmp_path)
    monkeypatch.setattr(trials._ParakeetOnly, "prepare", lambda self: False)
    report = trials.run_voice_trials(real=True)
    assert report["status"] == "skipped"
    assert report["cases"][0]["status"] == "skipped"


def test_word_errors_count_insertions_deletions_and_substitutions():
    ref = trials._words("Which Siren?")
    assert trials._distance(ref, ["which", "siren"]) == 0
    assert trials._distance(ref, ["which", "iron"]) == 1
    assert trials._distance(ref, ["siren", "song"]) == 2
    assert trials._distance(ref, []) == 2


def test_fixtures_are_limited_transcription_only_and_do_not_leak(monkeypatch, tmp_path):
    pytest.importorskip("numpy")
    trial = trials._Trial(1, False, False)
    label = tmp_path / "private.txt"
    label.write_text("Forget that note.", encoding="utf-8")
    with wave.open(str(tmp_path / "private.wav"), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        file.writeframes(bytes(16000))
    called = []

    def record(text, *, audio):
        called.append((text, len(audio)))

    monkeypatch.setattr(trial, "actor", record)
    trial.case("fixture", lambda: trial.human(tmp_path))
    assert called == [("Forget that note.", 8000)]
    report = trial.report(1)
    assert report["status"] == "passed"
    assert all(word not in json.dumps(report) for word in ("Forget", "private"))
    label.write_text("a" * 4097, encoding="utf-8")
    with pytest.raises(trials.TrialFailure, match="Oversized"):
        trial.human(tmp_path)
    assert len(called) == 1


def test_realtime_answer_excludes_unused_trailing_silence(monkeypatch):
    np = pytest.importorskip("numpy")
    trial = trials._Trial(1, False, True)
    clock = [0]
    monkeypatch.setattr(trials, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        trials, "sleep", lambda delay: clock.__setitem__(0, clock[0] + delay)
    )

    def deliver(mode, blocks, capture, detector, stop):
        for i, block in enumerate(blocks):
            assert len(block) == 640
            if i == 49:
                capture("voice", "Hello")

    trial.listener = voice.Listener(None)
    monkeypatch.setattr(trial.listener, "consume", deliver)
    events = trial._listen(np.full(3200, 1000, dtype="<i2"))
    assert events == [("voice", "Hello")]
    assert trial.last_end == pytest.approx(0.5)
    assert clock[0] == pytest.approx(1.0)
