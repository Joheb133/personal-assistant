"""Launch the Windows client with the user's selected discussion provider."""

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from pathlib import Path

from .live_session import LOCAL_TEXT_MODEL, LOCAL_VISION_MODEL

PORTABLE = Path(__file__).resolve().parents[1] / "data" / "worker"
WORKSPACE = Path(__file__).resolve().parents[1] / "desktop"


def _trial_job(server):
    """Keep only the test server and its inference children in our job."""
    import win32api
    import win32con
    import win32job

    job = win32job.CreateJobObject(None, "")
    info = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, info)
    limits["BasicLimitInformation"]["LimitFlags"] |= (
        win32job.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    win32job.SetInformationJobObject(job, info, limits)
    handle = win32api.OpenProcess(
        win32con.PROCESS_SET_QUOTA | win32con.PROCESS_TERMINATE, False, server.pid
    )
    try:
        win32job.AssignProcessToJobObject(job, handle)
    finally:
        handle.Close()
    return job


def _close_trial_job(job):
    """Wait for Ollama runners to release files in their temporary profile."""
    import win32job

    try:
        win32job.TerminateJobObject(job, 0)
        until = time.monotonic() + 5
        info = win32job.JobObjectBasicAccountingInformation
        while win32job.QueryInformationJobObject(job, info)["ActiveProcesses"]:
            if time.monotonic() >= until:
                raise TimeoutError("Local model workers did not stop in time.")
            time.sleep(0.05)
    finally:
        job.Close()


@contextmanager
def local_runtime(*, sandbox=None, deadline=None):
    executable = PORTABLE / "ollama.exe"
    if not executable.is_file():
        raise FileNotFoundError(
            "Portable Ollama not installed. Start Assistant can still use local tools."
        )
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    profile = Path(sandbox["USERPROFILE"]) if sandbox else PORTABLE / "profile"
    env = dict(
        sandbox if sandbox else os.environ,
        OLLAMA_HOST=f"127.0.0.1:{port}",
        OLLAMA_MODELS=str(PORTABLE / "models"),
        OLLAMA_NO_CLOUD="1",
        OLLAMA_KEEP_ALIVE="60s",
        OLLAMA_MAX_LOADED_MODELS="1",
        USERPROFILE=str(profile),
        APPDATA=str(profile / "appdata"),
        LOCALAPPDATA=str(profile / "local"),
    )
    with subprocess.Popen(
        [str(executable), "serve"],
        env=env,
        cwd=PORTABLE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    ) as server:
        job = None
        try:
            if sandbox:
                job = _trial_job(server)
            for _ in range(120):
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(
                        "Local model server startup exceeded the trial budget."
                    )
                if server.poll() is not None:
                    raise RuntimeError("Portable model server stopped during startup.")
                conn = HTTPConnection("127.0.0.1", port, timeout=1)
                try:
                    conn.request("GET", "/api/tags")
                    models = [
                        m["name"] for m in json.load(conn.getresponse())["models"]
                    ]
                    break
                except OSError:
                    time.sleep(0.25)
                finally:
                    conn.close()
            else:
                raise TimeoutError("Local model server did not start.")
            yield port, models
        finally:
            if job:
                _close_trial_job(job)
            if server.poll() is None:
                server.terminate()


def electron_path():
    shell = WORKSPACE / "node_modules" / "electron" / "dist" / "electron.exe"
    if not shell.is_file():
        raise SystemExit(
            "Athena needs Electron. Install Node.js, run npm ci --prefix desktop "
            "from the project folder, then reopen Start Assistant."
        )
    return shell


def launch_room(flags, env):
    shell = electron_path()
    env["AI_TEACHER_UI_ARGS"] = json.dumps(flags)
    env["AI_TEACHER_UI_PYTHON"] = sys.executable
    env.pop("ELECTRON_RUN_AS_NODE", None)
    try:
        subprocess.run([str(shell), str(WORKSPACE)], env=env, check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        raise SystemExit(
            "Athena could not start Electron. Run npm ci --prefix desktop from "
            "the project folder and retry. " + str(exc)
        ) from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--workspace",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--model", help="Choose an installed local model")
    parser.add_argument(
        "--worker",
        action="store_true",
        help="Also run the idle worker during this session",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="List local models and exit without opening a vault",
    )
    parser.add_argument(
        "--exclude", action="append", default=["KeePass.exe", "1Password.exe"]
    )
    args = parser.parse_args()
    if not args.check:
        electron_path()
    from .plan_chat import selected

    flags = [arg for app in args.exclude for arg in ("--exclude", app)]
    env = os.environ.copy()
    with ExitStack() as cleanup, ExitStack() as resources:
        if not (args.model or args.check) and selected():
            flags.append("--plan")
            env.pop("AI_TEACHER_LOCAL_MODEL", None)
            env["AI_TEACHER_OUTLINES_ONLY"] = "1"
        elif not (args.model or args.check) and not (PORTABLE / "ollama.exe").is_file():
            # A fresh checkout can still open the room, inspect a local lesson
            # or choose a provider. Practice must never switch to a plan.
            env.pop("AI_TEACHER_LOCAL_MODEL", None)
            env["AI_TEACHER_OUTLINES_ONLY"] = "1"
        else:
            port, models = resources.enter_context(local_runtime())
            if args.check:
                print(json.dumps(models))
                return
            model = args.model or next(
                (
                    m
                    for m in (LOCAL_VISION_MODEL, "qwen3:4b", LOCAL_TEXT_MODEL)
                    if m in models
                ),
                None,
            )
            if model not in models:
                parser.error("Choose an installed model from " + ", ".join(models))
            env["AI_TEACHER_OLLAMA_PORT"] = str(port)
            flags.extend(["--model", model])
            if (
                not args.model
                and LOCAL_TEXT_MODEL in models
                and model != LOCAL_TEXT_MODEL
            ):
                flags.extend(["--text-model", LOCAL_TEXT_MODEL])
            if args.worker:
                env["AI_TEACHER_LOCAL_MODEL"] = (
                    "qwen3:4b" if "qwen3:4b" in models else model
                )
        if args.worker:
            child = subprocess.Popen(
                [sys.executable, "-m", "brain.worker", "run", "--stop-on-eof"],
                stdin=subprocess.PIPE,
                env=env,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            # Signal EOF first. Closing the model server unblocks outstanding
            # requests before we wait for the worker, even on a launch failure.
            cleanup.callback(child.wait, timeout=70)
            resources.callback(child.stdin.close)
        launch_room(flags, env)


if __name__ == "__main__":
    main()
