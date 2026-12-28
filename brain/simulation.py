"""Run trusted synthetic assistant trials in disposable processes.

The audit hook catches accidental host I/O from Python. It is not a security
boundary for hostile plugins, native extensions or arbitrary Python scripts.
"""

import ctypes
import json
import os
import socket
import subprocess
import sys
import time
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from .provider_budget import local_limit_environment

ROOT = Path(__file__).resolve().parents[1]


def environment(home):
    # Allowlist instead of removing individual known account variables.
    env = {
        key: os.environ[key]
        for key in ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE")
        if key in os.environ
    }
    env.update(local_limit_environment())
    for key in (
        "HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "TEMP",
        "TMP",
        "TMPDIR",
    ):
        env[key] = str(home)
    return dict(
        env,
        AI_TEACHER_VAULT_PATH=str(home / "vault"),
        AI_TEACHER_DB_PATH=str(home / "brain.db"),
        AI_TEACHER_LEGACY_VAULTS=json.dumps({"sample": str(home / "legacy")}),
        AI_TEACHER_LOCAL_ONLY="1",
        AI_TEACHER_PRACTICE="1",
        AI_TEACHER_OUTLINES_ONLY="1",
        AI_TEACHER_EMBEDDINGS="off",
        HF_HUB_OFFLINE="1",
        OMP_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
    )


def install_guard(home, *, real_voice=False, local_port=None):
    """Process-local. Only the trial subprocess may install this hook."""
    read_roots = [
        Path(sys.prefix).resolve(),
        Path(sys.base_prefix).resolve(),
        ROOT / "brain",
        ROOT / "ai_teacher_brain.egg-info",
    ]
    if real_voice:
        read_roots += [ROOT / "data" / "voice", ROOT / "data" / "parakeet-v3"]
    # urllib3 otherwise probes IPv6 with a real bind when wake detection imports.
    socket.has_ipv6 = False
    socket.gethostname = lambda: "simulated-desktop"
    touched = []

    def reject(operation):
        touched.append(operation)
        raise PermissionError("Blocked trial I/O: " + operation)

    def verify(path, operation, *, write=False):
        if isinstance(path, int):
            return
        path = Path(os.fsdecode(path)).resolve()
        if path.is_relative_to(home):
            return
        if not write:
            if path == ROOT and operation in ("os.listdir", "os.scandir"):
                return
            if any(path.is_relative_to(root) for root in read_roots) and (
                not path.is_relative_to(ROOT / "data")
                or path.suffix in (".onnx", ".bin")
                or path.name in ("config.json", "vocab.txt")
                or (operation in ("os.scandir", "os.listdir") and path in read_roots)
            ):
                return
            if path == Path(os.devnull):
                return
        reject(operation)

    def audit(event, args):
        if event == "open":
            flags = args[2]
            verify(
                args[0],
                event,
                write=bool(
                    flags
                    & (os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC)
                ),
            )
        elif event in ("os.listdir", "os.scandir"):
            verify(args[0] or ".", event)
        elif event == "sqlite3.connect" and args[0] != ":memory:":
            verify(args[0], event, write=True)
        elif event in ("os.rename", "os.link"):
            for path in args[:2]:
                verify(path, event, write=True)
        elif event in (
            "os.remove",
            "os.rmdir",
            "os.mkdir",
            "os.utime",
            "os.chmod",
            "os.chdir",
        ):
            verify(args[0], event, write=True)
        elif event.startswith("socket.") and event != "socket.__new__":
            if local_port and (
                (event == "socket.connect" and args[1] == ("127.0.0.1", local_port))
                or (
                    event == "socket.getaddrinfo"
                    and args[:2] == ("127.0.0.1", local_port)
                )
            ):
                return
            reject(event)
        elif event.startswith(("subprocess.", "os.exec", "os.spawn")) or event in (
            "os.system",
            "os.startfile",
            "os.symlink",
            "winreg.SetValue",
            "winreg.DeleteKey",
        ):
            reject(event)

    sys.addaudithook(audit)
    return touched


def stage_fixtures(directory, home):
    """Only copy explicitly selected recordings. Never forward a host path."""
    root = Path(directory)
    clips = sorted(root.glob("*.wav"))
    if root.is_symlink() or not 1 <= len(clips) <= 12:
        raise ValueError("Select 1â€“12 authorised WAV fixtures")
    target = home / "fixtures"
    target.mkdir()
    for i, clip in enumerate(clips):
        for suffix, limit in ((".wav", 1_000_000), (".txt", 4096)):
            source = clip.with_suffix(suffix)
            if (
                source.is_symlink()
                or source.resolve().parent != root.resolve()
                or not source.is_file()
                or source.stat().st_size > limit
            ):
                raise ValueError("Invalid fixture pair")
            (target / f"clip{i}{suffix}").write_bytes(source.read_bytes())


def isolated(case, options, timeout, *, stopped=None):
    """One clean user, including profile and SQLite queues, per process."""
    if timeout <= 0:
        return {"name": case, "status": "skipped", "reason": "duration limit"}
    deadline = time.monotonic() + timeout
    stopped = stopped or Event()
    with TemporaryDirectory(prefix="assistant-trial-") as directory:
        home = Path(directory).resolve()
        for name in ("vault", "legacy", "browser", "desktop"):
            (home / name).mkdir()
        job = dict(options, case=case)
        env = environment(home)
        if case == "local":
            env["AI_TEACHER_OLLAMA_PORT"] = str(job.get("port", 11434))
        fixtures = job.pop("fixtures", None)
        if fixtures and case == "voice":
            stage_fixtures(fixtures, home)
        (home / "input.json").write_text(json.dumps(job), encoding="utf-8")
        bootstrap = (
            f"import sys; sys.path.insert(0, {str(ROOT)!r}); "
            "from brain.simulation import _child; _child()"
        )
        with subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", bootstrap],
            cwd=home,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as process:
            try:
                while process.poll() is None:
                    left = deadline - time.monotonic()
                    if stopped.is_set() or left <= 0:
                        return {
                            "name": case,
                            "status": "failed",
                            "reason": "cancelled"
                            if stopped.is_set()
                            else "trial exceeded duration limit",
                        }
                    try:
                        process.wait(timeout=min(0.2, left))
                    except subprocess.TimeoutExpired:
                        pass
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        result = home / "result.json"
        if process.returncode or not result.exists():
            return {
                "name": case,
                "status": "failed",
                "reason": "worker exited",
                "exit_code": process.returncode,
            }
        return json.loads(result.read_text(encoding="utf-8"))


def _peak_mib():
    if sys.platform == "win32":
        counters = (ctypes.c_size_t * 10)()
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.c_void_p(-1), ctypes.byref(counters), ctypes.sizeof(counters)
        )
        return round(counters[1] / (1024**2), 1) if ok else None
    import resource

    return round(
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        / (1024**2 if sys.platform == "darwin" else 1024),
        1,
    )


def _child():
    home = Path.cwd().resolve()
    if not home.name.startswith("assistant-trial-") or os.getenv(
        "AI_TEACHER_DB_PATH"
    ) != str(home / "brain.db"):
        raise RuntimeError("Run via the test launcher")
    options = json.loads((home / "input.json").read_text(encoding="utf-8"))
    case = options["case"]
    blocked = install_guard(
        home,
        real_voice=case == "voice" and options.get("real_voice"),
        local_port=int(os.environ["AI_TEACHER_OLLAMA_PORT"])
        if case == "local"
        else None,
    )
    start = time.monotonic()
    report = {
        "name": case,
        "seed": options["seed"],
        "status": "failed",
        "metrics": {},
        "events": [],
    }
    try:
        from .simulation_cases import exercise

        exercise(home, options, report, blocked)

    except Exception as exc:  # noqa: BLE001 - report the failed trial and clean up
        # Keep diagnostics reproducible without copying provider errors or host paths.
        report.update(
            status="failed",
            reason=type(exc).__name__,
            trace=[
                f"{Path(item.filename).name}:{item.lineno}"
                for item in traceback.extract_tb(exc.__traceback__)[-6:]
            ],
        )
    if blocked:
        report.update(status="failed", blocked=blocked)
    report["seconds"] = round(time.monotonic() - start, 3)
    report["metrics"].update(
        peak_rss_mib=_peak_mib(), cpu_seconds=round(time.process_time(), 3)
    )
    (home / "result.json").write_text(json.dumps(report), encoding="utf-8")
