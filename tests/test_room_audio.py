"""Study room audio commands with a disposable settings file and synthetic drivers."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from brain import room_audio, voice, workspace
from brain.live import Value


@pytest.fixture
def room(tmp_path, monkeypatch):
    monkeypatch.setattr(voice, "ROOT", tmp_path)
    device = {
        "name": "Demo <stereo>",
        "hostapi": 0,
        "max_input_channels": 2,
        "max_output_channels": 2,
    }
    sd = SimpleNamespace(
        query_hostapis=Mock(return_value=[{"name": "Demo API"}]),
        query_devices=Mock(return_value=[device]),
        check_input_settings=Mock(),
        check_output_settings=Mock(),
        PortAudioError=RuntimeError,
    )
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    client = Mock(
        closed=False,
        practice=False,
        cloud=False,
        turbo_setup=room_audio.TurboSetup(),
        listener=voice.Listener(None),
        terms=Value(""),
        waiting_cue=Value("Off"),
        preload=Value(False),
        status=Value(""),
        playback_status=Value(""),
    )
    client.apply_wake.side_effect = lambda name: setattr(
        client.listener, "wake_phrase", name
    )
    publish = Mock()
    monkeypatch.setattr(workspace, "publish", publish)

    def send(action, **data):
        publish.reset_mock()
        workspace.Workspace.dispatch(client, action, {"request": 3, **data})
        publish.assert_called_once()
        assert publish.call_args.args == ("audio",)
        assert publish.call_args.kwargs["request"] == 3
        return publish.call_args.kwargs

    return client, sd, send


CHOICES = {
    "input": "Demo <stereo>",
    "output": "Demo <stereo>",
    "voice": "George (UK)",
    "channel": "2",
    "pause": "Relaxed",
    "recognizer": "Whisper",
    "wake": "Blue   Moon",
    "test": False,
}


def test_open_only_lists_devices_and_preserves_pending_approvals(room, tmp_path):
    client, sd, send = room
    result = send("audioOptions")
    assert result["choices"]["input"] == {
        "selected": "System default",
        "options": ["System default", "Demo <stereo>"],
    }
    assert result["session"] == {"preload": False, "terms": "", "cue": "Off"}
    client.discard_proposals.assert_not_called()
    sd.check_input_settings.assert_not_called()
    sd.check_output_settings.assert_not_called()
    client.stop_and_cancel.assert_not_called()
    client.speaker.feed.assert_not_called()
    assert not list(tmp_path.iterdir())


def test_save_validates_persists_disarms_and_tests_only_on_request(room):
    client, sd, send = room
    assert send("audioSave", **CHOICES) == {
        "request": 3,
        "wake": "Blue Moon",
        "test": False,
    }
    client.stop_and_cancel.assert_called_once()
    client.speaker.feed.assert_not_called()
    assert client.status.get() == "Audio saved · mic off"
    assert client.speaker.voice == voice.VOICES[CHOICES["voice"]]
    assert voice.configured_wake() == client.listener.wake_phrase == "Blue Moon"
    sd.check_input_settings.assert_called_once_with(
        device=0, channels=2, samplerate=16000, dtype="int16"
    )
    saved = send("audioOptions")["choices"]
    for key in ("channel", "pause", "recognizer", "voice"):
        assert saved[key] == CHOICES[key]
    for key in ("input", "output"):
        assert saved[key]["selected"] == CHOICES[key]
    assert send("audioSave", **(CHOICES | {"test": True}))["test"]
    assert client.stop_and_cancel.call_count == 2
    client.speaker.feed.assert_called_once_with(
        "This is your selected audio output.", True
    )


def test_turbo_is_explicit_and_unavailable_save_preserves_previous_choice(
    room, monkeypatch, tmp_path
):
    from brain import speech_models, turbo_assets

    client, _, send = room
    monkeypatch.setattr(speech_models, "DATA", tmp_path)
    monkeypatch.setattr(turbo_assets, "supported", lambda: True)
    options = send("audioOptions")["choices"]
    assert options["recognizer"] == "Automatic"
    assert options["recognizers"] == ["Automatic", "Whisper", "Whisper Large v3 Turbo"]
    send("audioSave", **CHOICES)
    previous = voice.preferences()
    choice = CHOICES | {"recognizer": turbo_assets.NAME}
    assert "Set up" in send("audioSave", **choice)["error"]
    assert voice.preferences() == previous
    client.stop_and_cancel.assert_called_once()
    monkeypatch.setattr(turbo_assets, "available", lambda root: True)
    send("voiceSession", terms="Kepler", preload=False, cue="Off")
    send("audioSave", **choice)
    assert send("audioOptions")["choices"]["recognizer"] == turbo_assets.NAME
    assert "Kepler" not in (tmp_path / "audio.json").read_text()


def test_cancelled_retry_cannot_clear_a_failed_gpu_check(room, monkeypatch):
    from brain import speech_models, turbo_assets

    client, _, send = room
    job = client.turbo_setup
    monkeypatch.setattr(turbo_assets, "supported", lambda: True)
    monkeypatch.setattr(turbo_assets, "available", lambda root: True)
    monkeypatch.setattr(turbo_assets, "setup", Mock())
    probe = Mock(side_effect=turbo_assets.TurboError("GPU unavailable"))
    monkeypatch.setattr(speech_models, "load_turbo", probe)
    choice = CHOICES | {"recognizer": turbo_assets.NAME}
    job._install()
    assert job.failed

    def cancel_probe(*, stop):
        stop.set()
        raise turbo_assets.TurboError(turbo_assets.CANCELLED)

    probe.side_effect = cancel_probe
    job._install()
    assert job.command("status")["failed"]
    assert "Retry verification" in send("audioSave", **choice)["error"]
    assert "recognizer" not in voice.preferences()
    client.stop_and_cancel.assert_not_called()
    job.stop.clear()
    probe.side_effect = None
    job._install()
    assert not job.failed
    assert "error" not in send("audioSave", **choice)


def test_practice_keeps_the_shared_wake_phrase_private_and_unchanged(room):
    client, _, send = room
    voice.save_wake("Saved Name")
    client.practice = True
    assert send("audioOptions")["choices"]["wake"] == voice.DEFAULT_WAKE
    send("audioSave", **CHOICES)
    assert send("audioOptions")["choices"]["wake"] == "Blue Moon"
    assert voice.configured_wake() == "Saved Name"


def test_output_test_failure_reports_the_completed_save(room):
    client, _, send = room
    client.speaker.feed.side_effect = RuntimeError("private driver details")
    result = send("audioSave", **(CHOICES | {"test": True}))
    assert "saved" in result["error"] and "private" not in result["error"]
    assert result["wake"] == voice.configured_wake() == "Blue Moon"
    client.stop_and_cancel.assert_called_once()


@pytest.mark.parametrize(
    "change",
    [
        {"input": "stale"},
        {"output": None},
        {"channel": 1},
        {"channel": "3"},
        {"input": "System default", "channel": "2"},
        {"voice": []},
        {"voice": "unknown"},
        {"pause": "0.1"},
        {"recognizer": "online"},
        {"wake": "bad!"},
        {"test": "yes"},
        {"test": 1},
    ],
)
def test_invalid_save_neither_tests_nor_replaces_settings(room, change):
    client, _, send = room
    voice.save_wake("Existing")
    before = voice.preferences()
    assert send("audioSave", **(CHOICES | {"test": True} | change))["error"]
    assert voice.preferences() == before
    client.stop_and_cancel.assert_not_called()
    client.speaker.feed.assert_not_called()


def test_device_changes_and_driver_errors_are_recoverable(room):
    client, sd, send = room
    send("audioSave", **CHOICES)
    sd.query_devices.return_value = []
    assert send("audioOptions")["choices"]["input"]["selected"].endswith(
        "(unavailable)"
    )
    assert "changed" in send("audioSave", **CHOICES)["error"]
    sd.check_input_settings.side_effect = RuntimeError("native error")
    defaults = CHOICES | {
        "input": "System default",
        "output": "System default",
        "channel": "Auto",
    }
    assert "format unavailable" in send("audioSave", **defaults)["error"]
    sd.query_devices.side_effect = OSError("private path")
    result = send("audioOptions")
    assert "unavailable" in result["error"] and "session" in result
    assert "private path" not in send("audioSave", **defaults)["error"]
    client.stop_and_cancel.assert_called_once()
    client.speaker.feed.assert_not_called()


def test_conversation_settings_are_local_even_without_audio_drivers(room, tmp_path):
    client, sd, send = room
    sd.query_devices.side_effect = OSError
    assert "text" in send(
        "voiceSession", terms=" Io , Europa ", cue="Tone", preload=True
    )
    sd.query_devices.assert_not_called()
    client.discard_proposals.assert_called_once()
    assert client.listener.engine.hotwords == "Io, Europa"
    assert send("audioOptions")["session"] == {
        "terms": "Io, Europa",
        "cue": "Tone",
        "preload": True,
    }
    client.warmup.start.assert_not_called()
    send("voiceSession", terms="", cue="Off", preload=False)
    client.warmup.cancel.assert_called_once()
    assert client.listener.engine.hotwords is None
    assert not client.terms.get()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "change",
    [
        {"cue": "on"},
        {"preload": 1},
        {"terms": None},
        {"terms": "!" * 600},
        {"terms": "word," * 9},
        {"terms": "x" * 33},
        {"terms": "Bad\0term"},
    ],
)
def test_rejected_conversation_update_is_atomic(room, change):
    client, _, send = room
    settings = {"terms": "Kepler", "preload": True, "cue": "Tone"}
    send("voiceSession", **settings)
    replacement = {"terms": "Athena", "preload": False, "cue": "Off"}
    assert send("voiceSession", **(replacement | change))["error"]
    assert send("audioOptions")["session"] == settings
    assert client.listener.engine.hotwords == "Kepler"


def test_cloud_never_preloads_and_rejects_bad_requests(room):
    client, _, send = room
    client.cloud = True
    client.preload.set(True)
    assert send("audioOptions")["session"]["preload"] is False
    assert "local" in send("voiceSession", terms="", cue="Off", preload=True)["error"]
    assert "text" in send("voiceSession", terms="Io", cue="Tone", preload=False)
    client.warmup.start.assert_not_called()
    client.warmup.cancel.assert_called_once()
    with pytest.raises(ValueError):
        send("audioSave", request=True, **CHOICES)
    client.stop_and_cancel.assert_not_called()
