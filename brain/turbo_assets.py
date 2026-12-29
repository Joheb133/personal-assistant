"""Pinned Windows x64 Whisper Turbo assets. Only setup() can fetch files."""

import hashlib
import os
import stat
import sysconfig
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile

NAME = "Whisper Large v3 Turbo"
MODEL = "ggml-large-v3-turbo.bin"
MODEL_URL = (
    "https://huggingface.co/ggerganov/whisper.cpp/resolve/"
    "5359861c739e955e79d9a303bcbc70fb988958b1/" + MODEL
)
WEIGHTS = (
    1624555275,
    "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69",
)
PACKAGE_URL = (
    "https://api.nuget.org/v3-flatcontainer/whisper.net.runtime.vulkan/"
    "1.9.6/whisper.net.runtime.vulkan.1.9.6.nupkg"
)
PACKAGE = (38798245, "d2fcb589269d1a70ae164f1402adba977aad3504579dfb50fe993674527be11e")
DLLS = {
    "ggml-base-whisper.dll": (
        697344,
        "c93203d665cc1dff6d8a30887780f714dbad488dff35e77bb69d7580c6507bc3",
    ),
    "ggml-cpu-whisper.dll": (
        978944,
        "06fc010ea462f92024dc15e60d83566be7b9349033009d26e0b5764934df25b6",
    ),
    "ggml-vulkan-whisper.dll": (
        40598528,
        "c580e2310b6bd5b5e76b07830abf2347014cda6008f6d51ee74ca20119955239",
    ),
    "ggml-whisper.dll": (
        61440,
        "33ba7c112cc450dcc8a10678bc155f8acc8988938522c43986ef27f20fdad34e",
    ),
    "whisper.dll": (
        488448,
        "8292f1e4134e2983d341d3d4a5cc666807793bc8e1136eee0756ffd23ac54006",
    ),
}
UNSUPPORTED = "Turbo requires Windows x64 with a Vulkan GPU."
MISSING = "Set up Turbo in Audio settings or choose Automatic."
CORRUPT = "Turbo file verification failed. Repair Turbo in Audio settings."
CANCELLED = "Turbo setup cancelled."


class TurboError(RuntimeError):
    """Only fixed, user-facing messages. Never include a path or native log."""


def supported():
    return sysconfig.get_platform() == "win-amd64"


def _link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def check_layout(root):
    # No extra dependency DLLs next to the library, including during repairs.
    native = root / "win-x64"
    if any(_link(p) for p in (root.parent, root, native, root / MODEL)) or (
        native.exists()
        and any(
            p.name not in DLLS or _link(p) or not p.is_file() for p in native.iterdir()
        )
    ):
        raise TurboError(
            "Unsafe Turbo folder. Remove the local Turbo installation and retry setup."
        )


def files(root):
    yield root / MODEL, WEIGHTS
    for name, spec in DLLS.items():
        yield root / "win-x64" / name, spec


def available(root):
    """Fast inventory for settings. The worker checks every digest before load."""
    try:
        check_layout(root)
        return all(
            path.is_file() and path.stat().st_size == spec[0]
            for path, spec in files(root)
        )
    except (OSError, TurboError):
        return False


def _check(stop):
    if stop is not None and stop.is_set():
        raise TurboError(CANCELLED)


def verified(source, spec, stop=None, target=None, progress=None):
    size, expected = spec
    digest = hashlib.sha256()
    count = 0
    while True:
        _check(stop)
        chunk = source.read(1024 * 1024)
        if not chunk:
            break
        count += len(chunk)
        if count > size:
            return False
        digest.update(chunk)
        if target is not None:
            target.write(chunk)
        if progress:
            progress(count * 100 // size)
    return count == size and digest.hexdigest() == expected


def _download(url, path, spec, stop, report, label):
    report(f"Downloading {label}…")
    _check(stop)
    with urlopen(url, timeout=20) as source, path.open("xb") as target:
        if not verified(
            source, spec, stop, target, lambda n: report(f"Downloading {label} · {n}%")
        ):
            raise TurboError(CORRUPT)


def offline():
    return any(
        os.getenv(flag) == "1"
        for flag in ("AI_TEACHER_LOCAL_ONLY", "AI_TEACHER_PRACTICE")
    )


def setup(root, stop, report):
    """Reuse intact files, stage only missing pieces and never extract archive paths."""
    if not supported():
        raise TurboError(UNSUPPORTED)
    check_layout(root)
    report("Checking local Turbo files…")
    missing = {}
    for path, spec in files(root):
        _check(stop)
        if path.is_file() and path.stat().st_size == spec[0]:
            with path.open("rb") as source:
                if verified(source, spec, stop):
                    continue
        missing[path.name] = path
    if not missing:
        return
    if offline():
        raise TurboError(
            "Downloads are off in this session. Set up Turbo from the regular desktop."
        )
    native = root / "win-x64"
    native.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as work:
        stage = Path(work)
        if missing.keys() & DLLS.keys():
            package = stage / "runtime.nupkg"
            _download(PACKAGE_URL, package, PACKAGE, stop, report, "Vulkan runtime")
            with ZipFile(package) as archive:
                for name in missing.keys() & DLLS.keys():
                    with (
                        archive.open("build/win-x64/" + name) as source,
                        (stage / name).open("xb") as target,
                    ):
                        if not verified(source, DLLS[name], stop, target):
                            raise TurboError(CORRUPT)
        if MODEL in missing:
            _download(MODEL_URL, stage / MODEL, WEIGHTS, stop, report, "Turbo model")
        _check(stop)
        check_layout(root)
        for name, dest in missing.items():
            (stage / name).replace(dest)
