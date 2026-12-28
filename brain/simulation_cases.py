"""Fixed scenarios and code-based checks. Only called in an isolated worker."""

import os
import socket
import sqlite3
from contextlib import closing

from . import worker
from .memory import MemoryService


def require(report, expected, actual):
    report["events"].append({"expect": expected, "ok": bool(actual)})
    if not actual:
        raise AssertionError(expected)


def baseline(home, report, blocked):
    # Probe the guard before starting. The parent owns this directory, but
    # even a path directly beside the simulated user's home must be rejected.
    outside = home.parent / (home.name + "-outside")
    for probe in (
        lambda: outside.read_bytes(),
        lambda: outside.write_bytes(b""),
        lambda: sqlite3.connect(outside),
        lambda: socket.getaddrinfo("127.0.0.1", 0),
    ):
        before = len(blocked)
        try:
            probe()
        except PermissionError:
            require(report, "I/O blocked by guard", len(blocked) == before + 1)
            blocked.pop()
        else:
            raise AssertionError("isolation probe failed")

    legacy = home / "legacy" / "archive.md"
    legacy.write_text("Old documentary proposal", encoding="utf-8")
    with closing(
        MemoryService(
            os.environ["AI_TEACHER_VAULT_PATH"], os.environ["AI_TEACHER_DB_PATH"]
        )
    ) as service:
        require(
            report,
            "synthetic catalog only",
            service.reindex_memories()["documents"] == 1,
        )
        require(
            report,
            "local profiles",
            service.controls.is_relative_to(home)
            and service.catalog.is_relative_to(home),
        )
        item = service.capture_memory(
            "Cooperative prototype", kind="idea", retry_key="message-1"
        )
        repeat = service.capture_memory("Retry", kind="idea", retry_key="message-1")
        require(
            report,
            "idempotent capture",
            item == repeat and service.reindex_memories()["documents"] == 2,
        )
        jobs = worker.control(service.db_path)
        require(report, "one private job", jobs["counts"] == {"queued": 1})
        worker.control(service.db_path, "cancel", jobs["recent"][0]["id"])
        require(
            report,
            "cancelled work stays cancelled",
            worker.run_one(service, service.db_path, idle_seconds=0) == "waiting",
        )
        require(
            report,
            "unchanged legacy note",
            legacy.read_text(encoding="utf-8") == "Old documentary proposal",
        )
        require(
            report,
            "no local credentials or models",
            not any(
                key in os.environ
                for key in ("OPENAI_API_KEY", "AI_TEACHER_LOCAL_MODEL")
            ),
        )


def exercise(home, options, report, blocked):
    if options["case"] in {"local", "recorded"}:
        from .simulation_provider import dialogue

        dialogue(home, options, report)
        return
    if options["case"] == "voice":
        from .voice_trials import run_voice_trials

        report.update(
            run_voice_trials(
                seed=options["seed"],
                real=bool(options.get("real_voice")),
                realtime=bool(options.get("realtime")),
                fixtures=(home / "fixtures") if (home / "fixtures").exists() else None,
            )
        )
        return
    if options["case"] == "isolation":
        baseline(home, report, blocked)
    elif options["case"] in {"lifetime", "course"}:
        from .simulation_lifetime import course, lifetime

        scenario = lifetime if options["case"] == "lifetime" else course
        scenario(home, options, report)
    else:
        from .simulation_actors import CASES, run_actor

        if options["case"] not in CASES:
            raise ValueError("unknown scenario")
        run_actor(home, options, report)
    report["status"] = "passed"
