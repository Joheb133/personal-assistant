"""Per-user Study Along registration. Inspect all browsers before changing one."""

import json
import os
import struct
import subprocess
import tempfile
from pathlib import Path

NAME = "org.personal.study_along"
ORIGIN = "chrome-extension://icigdmfkoakehbblffgckbhnbkooeioj/"
ROOT = Path(__file__).resolve().parents[1]
BROWSERS = (r"Google\Chrome", r"Microsoft\Edge", "Chromium")


def _path(browser):
    return rf"Software\{browser}\NativeMessagingHosts\{NAME}"


def registrations():
    import winreg

    current = {}
    for browser in BROWSERS:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, _path(browser))
        except FileNotFoundError:
            current[browser] = None
            continue
        with key:
            value, kind = winreg.QueryValueEx(key, "")
            if kind != winreg.REG_SZ or not value:
                raise RuntimeError(f"Unexpected registration for {browser}.")
            current[browser] = Path(value)
    return current


def _set(browser, target):
    import winreg

    if target is None:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _path(browser))
    else:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _path(browser)) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(target))


def register(remove=False, *, confirmed=None):
    """Plain install and removal must never claim another checkout's registration."""
    manifest = ROOT / "data" / "study-host.json"
    previous = registrations()
    if confirmed is not None and confirmed != previous:
        raise RuntimeError("The browser registration changed. Check the paths again.")
    if (remove or confirmed is None) and any(
        p and p != manifest for p in previous.values()
    ):
        raise RuntimeError(
            "Host already registered to another checkout. Run Set up Study Along.cmd."
        )
    if not remove:
        manifest.parent.mkdir(exist_ok=True)
        config = {
            "name": NAME,
            "description": "Study Along local host",
            "path": str(ROOT / "scripts" / "course-host.cmd"),
            "type": "stdio",
            "allowed_origins": [ORIGIN],
        }
        with tempfile.NamedTemporaryFile(
            mode="w", dir=manifest.parent, encoding="utf-8", delete=False
        ) as handle:
            json.dump(config, handle, indent=2)
        try:
            Path(handle.name).replace(manifest)
        finally:
            Path(handle.name).unlink(missing_ok=True)
    target = None if remove else manifest
    changed = []
    try:
        for browser, old in previous.items():
            if old != target:
                _set(browser, target)
                changed.append(browser)
    except OSError:
        for browser in reversed(changed):
            _set(browser, previous[browser])
        raise
    if remove:
        manifest.unlink(missing_ok=True)


def check_launch():
    """Probe the real launcher with native framing and an empty disposable lesson."""

    def packet(**event):
        data = json.dumps(event).encode()
        return struct.pack("<I", len(data)) + data

    source = {
        "kind": "video",
        "url": "https://study.invalid/lesson",
        "title": "Test",
        "at": 0,
    }
    stream = packet(op="hello", reviewAck=True, spokenDraft=True) + packet(
        op="open", planAware=True, source=source
    )
    with tempfile.TemporaryDirectory() as folder:
        result = subprocess.run(
            [str(ROOT / "scripts" / "course-host.cmd"), ORIGIN],
            env=dict(
                os.environ,
                AI_TEACHER_DB_PATH=str(Path(folder) / "test.db"),
                AI_TEACHER_VAULT_PATH=str(Path(folder) / "vault"),
                AI_TEACHER_LEGACY_VAULTS="{}",
                AI_TEACHER_LOCAL_ONLY="1",
                AI_TEACHER_EMBEDDINGS="off",
            ),
            input=stream,
            capture_output=True,
            timeout=30,
            check=True,
        )
    raw = result.stdout
    for op, capability in (("hello", "spokenDraft"), ("ready", "quickPractice")):
        size = int.from_bytes(raw[:4], "little")
        if not 0 < size <= len(raw) - 4:
            raise RuntimeError("The local bridge did not complete setup.")
        reply = json.loads(raw[4 : 4 + size])
        if reply.get("op") != op or reply.get(capability) is not True:
            raise RuntimeError("Unexpected Study Along version. Check this checkout.")
        raw = raw[4 + size :]


def setup(*, check_only=False):
    check_launch()
    print("The local host opened a disposable lesson successfully.")
    previous = registrations()
    for browser, path in previous.items():
        print(browser, "->", path or "not registered")
    print("This checkout ->", ROOT / "data" / "study-host.json")
    if check_only:
        if any(path != ROOT / "data" / "study-host.json" for path in previous.values()):
            print(
                "This checkout is not active for all browsers. Run Set up Study Along.cmd to change that."
            )
        print("Check only. No settings changed.")
        return
    print("Close any Study Along sessions before continuing.")
    print("This will point all three browsers at this checkout for your Windows user.")
    print(
        "Old files, the vault, audio preferences and browser extensions stay in place."
    )
    if input("Type USE to continue or press Enter to cancel. ").strip() != "USE":
        print("Cancelled. No settings changed.")
        return
    register(confirmed=previous)
    print(
        "Load the unpacked extension from this folder, or reload it if already installed here."
    )
    print(ROOT / "browser")
