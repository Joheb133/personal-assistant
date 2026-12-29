"""Disposable assets and pipes only. No driver, downloads or native audio."""

import hashlib
import json
import sys
from contextlib import ExitStack
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from zipfile import ZipFile

import pytest

from brain import room_audio, speech_models, turbo, turbo_native, voice
from brain import turbo_assets as assets

PCM = b"\xff\x07" * 6400


def spec(data):
    return len(data), hashlib.sha256(data).hexdigest()


@pytest.fixture
def kit(tmp_path, monkeypatch):
    package = BytesIO()
    with ZipFile(package, "w") as archive:
        archive.writestr("build/win-x64/whisper.dll", b"native")
        archive.writestr("build/win-x64/spare.dll", b"ignore")
        archive.writestr("../../other", b"ignore")
    contents = {assets.PACKAGE_URL: package.getvalue(), assets.MODEL_URL: b"model"}
    fetch = Mock(side_effect=lambda url, timeout: BytesIO(contents[url]))
    monkeypatch.setattr(assets, "supported", lambda: True)
    monkeypatch.setattr(assets, "WEIGHTS", spec(b"model"))
    monkeypatch.setattr(assets, "DLLS", {"whisper.dll": spec(b"native")})
    monkeypatch.setattr(assets, "PACKAGE", spec(package.getvalue()))
    monkeypatch.setattr(assets, "urlopen", fetch)
    monkeypatch.setattr(speech_models, "DATA", tmp_path)
    for name in ("AI_TEACHER_PRACTICE", "AI_TEACHER_LOCAL_ONLY"):
        monkeypatch.delenv(name, raising=False)
    return speech_models.turbo_root(), fetch, contents


def test_setup_reuses_verified_files_and_only_repairs_damage(kit, monkeypatch):
    root, fetch, _ = kit
    with pytest.raises(assets.TurboError, match="Set up"):
        speech_models.load_turbo()
    fetch.assert_not_called()
    assets.setup(root, Event(), Mock())
    assert assets.available(root)
    assert sorted(p.name for p in root.rglob("*")) == sorted(
        [assets.MODEL, "win-x64", "whisper.dll"]
    )
    fetch.reset_mock()
    monkeypatch.setenv("AI_TEACHER_LOCAL_ONLY", "1")
    assets.setup(root, Event(), Mock())
    (root / assets.MODEL).write_bytes(b"other")
    with pytest.raises(assets.TurboError, match="Downloads are off"):
        assets.setup(root, Event(), Mock())
    fetch.assert_not_called()
    monkeypatch.delenv("AI_TEACHER_LOCAL_ONLY")
    assets.setup(root, Event(), Mock())
    assert fetch.call_count == 1 and fetch.call_args.args == (assets.MODEL_URL,)
    assert (root / assets.MODEL).read_bytes() == b"model"


@pytest.mark.parametrize(
    "url,bad",
    [
        (assets.MODEL_URL, b"large!"),
        (assets.MODEL_URL, b"other"),
        (assets.PACKAGE_URL, b"bad"),
    ],
)
def test_bad_download_never_publishes_files(kit, url, bad):
    root, _, contents = kit
    contents[url] = bad
    with pytest.raises(assets.TurboError, match="verification"):
        assets.setup(root, Event(), Mock())
    assert list(root.rglob("*")) == [root / "win-x64"]


def test_setup_cancellation_and_untrusted_library_directory(kit):
    root, _, _ = kit
    stop = Event()

    def report(message):
        if "model" in message:
            stop.set()

    with pytest.raises(assets.TurboError, match="cancelled"):
        assets.setup(root, stop, report)
    assert not assets.available(root)
    assert list(root.rglob("*")) == [root / "win-x64"]
    (root / "win-x64" / "version.dll").touch()
    with pytest.raises(assets.TurboError, match="Unsafe"):
        assets.setup(root, Event(), Mock())


@pytest.mark.parametrize("name", [assets.MODEL, "win-x64/whisper.dll"])
def test_worker_rechecks_even_same_size_substitutions_before_loading(
    kit, monkeypatch, name
):
    root, _, _ = kit
    assets.setup(root, Event(), Mock())
    path = root / name
    path.write_bytes(b"x" * path.stat().st_size)
    monkeypatch.setitem(sys.modules, "win32file", MagicMock())
    dll = Mock()
    monkeypatch.setattr(turbo_native.c, "CDLL", dll)
    with ExitStack() as stack, pytest.raises(assets.TurboError, match="verification"):
        turbo_native._library(root, stack)
    dll.assert_not_called()


def test_no_silent_cpu_fallback_when_vulkan_is_missing(kit, monkeypatch):
    root, _, _ = kit
    library = MagicMock()
    monkeypatch.setattr(turbo_native, "_library", lambda *_: library)
    monkeypatch.setattr(turbo_native.c, "WinDLL", Mock(), raising=False)
    monkeypatch.setattr(turbo_native.os, "chdir", Mock())
    with pytest.raises(assets.TurboError, match="Vulkan GPU"):
        turbo_native._serve(root)
    library.whisper_free.assert_called_once()
    library.whisper_full.assert_not_called()


def test_setup_status_and_private_failure(kit, monkeypatch):
    _, fetch, _ = kit
    job = room_audio.TurboSetup()
    assert job.poll() is None
    assert not job.command("status")["installed"]
    fetch.assert_not_called()
    with pytest.raises(ValueError):
        job.command("fetch arbitrary url")
    fetch.side_effect = OSError("private path")
    result = job.command("install")
    if result["busy"]:
        job.worker.join(2)
        result = job.poll()
    assert "failed" in result["message"] and "private" not in str(result)
    assert not result["busy"] and not result["installed"]


def test_listener_uses_only_current_terms_and_releases_gpu(kit, monkeypatch):
    sd = MagicMock()
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    monkeypatch.setattr(
        voice,
        "preferences",
        lambda: {"input": None, "channel": "Auto", "recognizer": assets.NAME},
    )
    model = Mock()
    model.words.side_effect = ["Io", "Europa", "clear"]
    monkeypatch.setattr(speech_models, "load_turbo", Mock(return_value=model))
    listener = voice.Listener(Mock())

    def consume(*_):
        assert not listener.engine.prepare()
        for terms in (["Io", "Io"], ["Europa"], []):
            listener.set_terms(terms)
            listener.engine.words(PCM)

    listener.consume = consume
    listener._run("once", Event())
    assert [c.kwargs["hotwords"] for c in model.words.call_args_list] == [
        "Io",
        "Europa",
        None,
    ]
    model.close.assert_called_once()
    assert listener.engine.turbo is None
    assert listener.engine.parakeet is listener.engine.model is None


def test_missing_model_never_opens_mic_or_downloads(kit, monkeypatch):
    _, fetch, _ = kit
    sd = MagicMock()
    monkeypatch.setitem(sys.modules, "sounddevice", sd)
    monkeypatch.setattr(
        voice, "preferences", lambda: {"input": None, "recognizer": assets.NAME}
    )
    listener = voice.Listener(Mock())
    listener._run("once", Event())
    sd.RawInputStream.assert_not_called()
    fetch.assert_not_called()
    assert listener.emit.call_args.args[1:] == ("failed", assets.MISSING)


def test_pipe_payload_is_bounded_and_never_appears_in_command(kit, monkeypatch):
    root, _, _ = kit
    assets.setup(root, Event(), Mock())
    process = Mock(stdin=BytesIO(), stdout=BytesIO(b'{"ready":true}\n{"text":"ok"}\n'))
    launch = Mock(return_value=process)
    monkeypatch.setattr(turbo.subprocess, "Popen", launch)
    monkeypatch.setattr(turbo.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    engine = speech_models.load_turbo()
    for bad in ("<|endoftext|>", "word," * 9, "x" * 33, "bad\0"):
        with pytest.raises(ValueError):
            engine.words(PCM, hotwords=bad)
    with pytest.raises(ValueError):
        engine.words(PCM + b"\x00")
    assert engine.words(PCM, hotwords="Io, Europa") == "ok"
    header, data = process.stdin.getvalue().split(b"\n", 1)
    assert json.loads(header) == [len(PCM), "Io, Europa"] and data == PCM
    assert "Europa" not in str(launch.call_args)
    with pytest.raises(assets.TurboError, match="stopped"):
        engine.words(PCM)
    assert process.stdin.closed and process.stdout.closed
    engine.close()


def test_stop_interrupts_stalled_worker(kit, monkeypatch):
    root, _, _ = kit
    assets.setup(root, Event(), Mock())
    stop, killed = Event(), Event()

    def stall(limit):
        stop.set()
        killed.wait(3)
        return b'{"ready": true}\n'

    process = Mock(stdout=SimpleNamespace(readline=stall, close=Mock()))
    process.kill.side_effect = killed.set
    monkeypatch.setattr(turbo.subprocess, "Popen", Mock(return_value=process))
    monkeypatch.setattr(turbo.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    with pytest.raises(assets.TurboError, match="cancelled"):
        speech_models.load_turbo(stop=stop)
    assert killed.is_set()
    process.wait.assert_called_once()
