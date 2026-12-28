"""Run a bounded synthetic assistant evaluation with no personal profile."""

import argparse
import json
import math
import re
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from threading import Event

from filelock import FileLock, Timeout

from brain.capabilities import CAPABILITIES
from brain.desktop import local_runtime
from brain.simulation import ROOT, environment, isolated
from brain.simulation_provider import TOPICS

REGRESSION = (
    "isolation",
    "contracts",
    "controls",
    "failures",
    "return_home",
    "projects",
    "lesson",
    "devices",
)
MODES = {
    "quick": REGRESSION[:4],
    "conversation": REGRESSION[2:],
    "regression": REGRESSION,
    "voice": ("voice",),
    "lifetime": ("lifetime", "course", "return_home"),
    "overnight": (*REGRESSION, "lifetime", "course", "voice"),
    "local": ("local",),
    "recorded": ("recorded",),
}


def evaluate(results):
    """Use observed tool events, never the number of registered names, as coverage."""
    coverage = {
        name: {"effect": spec.effect, "success": [], "negative": []}
        for name, spec in CAPABILITIES.items()
    }
    tasks = Counter()
    friction = Counter()
    request_counts = []
    for trial in results:
        label = trial["name"]
        # A killed local worker may already have sent requests. Its missing
        # report cannot establish zero usage. Offline scenarios send none.
        unknown = label == "local" and trial["status"] == "failed"
        request_counts.append(
            trial.get("metrics", {}).get("provider_requests", None if unknown else 0)
        )
        for name, contract in trial.get("contracts", {}).items():
            if contract["invalid_arguments"] in ("failed", "unavailable"):
                coverage[name]["negative"] = ["contracts"]
        if trial.get("metrics", {}).get("turns"):
            tasks[trial["status"]] += 1
        for event in trial.get("events", []):
            name = event.get("operation")
            if name in coverage:
                status = event["status"]
                if status in ("failed", "cancelled", "unavailable"):
                    dest = coverage[name]["negative"]
                elif status == "done" and trial["status"] == "passed":
                    dest = coverage[name]["success"]
                else:
                    dest = []
                if label not in dest:
                    dest.append(label)
            if event.get("status") == "pending":
                friction[
                    "clarifications" if name == "media_control" else "confirmations"
                ] += 1
            reply = event.get("reply", "")
            for key, pattern in (
                ("button", r"\b(?:click|press|tap) (?:on |the )?"),
                ("commands", r"\b(?:look up|type|enter) (?:a |the )?command"),
                ("filing", r"\b(?:manually (?:save|file)|file this yourself)"),
                ("os_step", r"\b(?:windows settings|system permissions)\b"),
            ):
                if re.search(pattern, reply, re.IGNORECASE):
                    friction[key] += 1

    gaps = [
        name
        for name, checks in coverage.items()
        if not checks["success"] or not checks["negative"]
    ]
    tasks_total = tasks.total()
    avoidable = sum(friction[k] for k in ("button", "commands", "filing"))
    return {
        "scenario_status": dict(Counter(case["status"] for case in results)),
        "conversation_goals": dict(tasks),
        "requested_interventions": dict(friction),
        "avoidable_requests_per_goal": round(avoidable / tasks_total, 3)
        if tasks_total
        else None,
        "registry": coverage,
        "missing_positive_or_negative": gaps,
        "provider_requests": None if None in request_counts else sum(request_counts),
        "paid_spend": 0,
        "unverified": [
            "physical audio and headset",
            "real browsers and T3",
            "real games and protected media",
            "cloud provider quality",
        ],
    }


def run(
    mode="quick",
    *,
    seed=41,
    workers=2,
    rounds=1,
    seconds=600,
    notes=1000,
    real_voice=False,
    realtime=False,
    fixtures=None,
    model=None,
    actor_model=None,
    review_model=None,
    topic="recursion",
    portable=False,
    max_requests=0,
    recording=None,
    progress=None,
):
    if (
        mode not in MODES
        or not 1 <= workers <= 4
        or not 1 <= rounds <= 1000
        or not 0 <= seed <= 2**31
    ):
        raise ValueError("Check mode, workers (1–4), rounds (1–1000) and seed")
    if (
        not math.isfinite(seconds)
        or not 0 < seconds <= 86400
        or not 1 <= notes <= 200000
    ):
        raise ValueError(
            "Duration must be positive and at most one day. Choose 1–200000 distractors."
        )
    if ((realtime or fixtures) and not real_voice) or (
        real_voice and "voice" not in MODES[mode]
    ):
        raise ValueError(
            "Voice fixtures and real-time trials require voice or overnight with --real-voice"
        )
    if topic not in TOPICS or (
        topic != "recursion" and mode not in ("local", "recorded")
    ):
        raise ValueError("Choose a supported local dialogue topic")
    models = [item for item in (model, actor_model, review_model) if item]
    if mode == "local":
        if (
            not model
            or not 1 <= max_requests <= 5
            or rounds != 1
            or any("cloud" in item.lower() for item in models)
        ):
            raise ValueError(
                "Select one installed local Ollama model and --max-requests 1–5 for one round"
            )
    elif models or max_requests or portable:
        raise ValueError("Only local mode accepts provider settings")
    if (mode == "recorded") != bool(recording):
        raise ValueError("Supply --recording only in recorded mode")
    if recording and (
        not isinstance(recording, list)
        or len(recording) > 5
        or not all(isinstance(item, dict) for item in recording)
    ):
        raise ValueError("Invalid recorded dialogue")
    results = []
    start = time.monotonic()
    stop = Event()
    config = {
        "seed": seed,
        "workers": workers,
        "rounds": rounds,
        "seconds": seconds,
        "notes": notes,
        "real_voice": real_voice,
        "realtime": realtime,
        "human_fixtures": bool(fixtures),
        "model": model,
        "actor_model": actor_model,
        "review_model": review_model,
        "topic": topic,
        "portable": portable,
        "max_requests": max_requests,
    }

    def remaining():
        return start + seconds - time.monotonic()

    def trial(name):
        opts = {"seed": seed + cycle, "notes": notes}
        if name in ("local", "recorded"):
            opts.update(
                model=model,
                actor_model=actor_model,
                review_model=review_model,
                topic=topic,
                max_requests=max_requests,
                recording=recording,
            )
        if name == "local" and portable:
            with TemporaryDirectory(prefix="assistant-runtime-") as directory:
                try:
                    with local_runtime(
                        sandbox=environment(Path(directory).resolve()),
                        deadline=start + seconds,
                    ) as (port, installed):
                        if any(item not in installed for item in models):
                            return {
                                "name": name,
                                "status": "skipped",
                                "reason": "Model is not installed",
                            }
                        return isolated(
                            name, opts | {"port": port}, remaining(), stopped=stop
                        )
                except (ImportError, OSError, RuntimeError) as exc:
                    return {
                        "name": name,
                        "status": "failed",
                        "reason": "Portable runtime: " + type(exc).__name__,
                    }
        if name == "voice":
            opts.update(real_voice=real_voice, realtime=realtime, fixtures=fixtures)
            try:
                with FileLock(
                    str(Path(gettempdir()) / "ai-teacher-voice-trial.lock"), timeout=0
                ):
                    return isolated(name, opts, remaining(), stopped=stop)
            except Timeout:
                return {
                    "name": name,
                    "status": "skipped",
                    "reason": "voice worker busy",
                }
        return isolated(name, opts, remaining(), stopped=stop)

    def collect(result):
        result.setdefault("seed", seed + cycle)
        results.append(result)
        if progress:
            progress(result)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        try:
            for cycle in range(rounds):
                # No competing worker during speech or a live local model trial.
                queued = [
                    name for name in MODES[mode] if name not in ("voice", "local")
                ]
                for result in pool.map(trial, queued):
                    collect(result)
                for name in ("voice", "local"):
                    if name in MODES[mode]:
                        collect(trial(name))
                if remaining() <= 0 or any(item.get("blocked") for item in results):
                    break
        except BaseException:
            stop.set()
            raise
    summary = evaluate(results)
    expected = len(MODES[mode]) * rounds
    complete = len(results) == expected and all(
        item["status"] == "passed" for item in results
    )
    return {
        "mode": mode,
        "settings": config,
        "seconds": round(time.monotonic() - start, 3),
        "complete": complete,
        "not_run": expected - len(results),
        "summary": summary,
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=MODES, nargs="?", default="quick")
    parser.add_argument("--topic", choices=TOPICS, default="recursion")
    parser.add_argument(
        "--actor-model", help="Optional separate installed local user model"
    )
    parser.add_argument(
        "--review-model", help="Optional separate installed local evaluation model"
    )
    parser.add_argument("--seed", type=int, default=41)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--rounds", type=int, default=1)
    parser.add_argument(
        "--seconds", type=int, default=600, help="Wall time limit for the entire run"
    )
    parser.add_argument("--notes", type=int, default=1000)
    parser.add_argument(
        "--real-voice", action="store_true", help="Enable offline speech engines in RAM"
    )
    parser.add_argument("--realtime", action="store_true")
    parser.add_argument(
        "--fixtures",
        type=Path,
        help="Authorised WAV and TXT pairs for recognition only",
    )
    parser.add_argument(
        "--model",
        help="Installed Ollama GGUF model at 127.0.0.1:11434, local mode only",
    )
    parser.add_argument(
        "--portable",
        action="store_true",
        help="Run the bundled Windows Ollama on an isolated temporary port and exit",
    )
    parser.add_argument(
        "--max-requests",
        type=int,
        default=0,
        help="Maximum local generations, including actor and review",
    )
    parser.add_argument(
        "--recording", type=Path, help="Prior local report for offline dialogue replay"
    )
    parser.add_argument("--output", type=Path, help="New JSON report file")
    options = vars(parser.parse_args())
    output = options.pop("output")
    if not output:
        reports = ROOT / "data" / "simulation-reports"
        reports.mkdir(parents=True, exist_ok=True)
        output = reports / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")

    def progress(case):
        print(f"{case['name']}  {case['status']}  {case.get('reason', '')}", flush=True)

    try:
        if output.exists():
            raise ValueError("Choose a new report filename")
        if recording := options["recording"]:
            if recording.stat().st_size > 500_000:
                raise ValueError("Oversized recording")
            prior = json.loads(recording.read_text(encoding="utf-8-sig"))["results"][0]
            options["recording"] = prior["recording"]
            options["topic"] = prior.get("topic", "recursion")
        report = run(**options, progress=progress)
        with output.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2, ensure_ascii=False)
    except (ValueError, TypeError, KeyError, IndexError, OSError) as exc:
        parser.error(str(exc))
    print(report["summary"]["scenario_status"], f"({report['seconds']} s)")
    print("Report", output.resolve())
    if not report["complete"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
