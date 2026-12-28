"""Paired warm speech timing with identical fixed answers and no devices or account."""

import argparse
import json
import math
import os
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory, gettempdir
from time import monotonic

from filelock import FileLock

from brain.agent_cases import Case
from brain.agent_loop import Turn
from brain.agent_policy import Broker, Grant
from brain.agent_sources import Sources
from brain.agent_types import Reply
from brain.coordinator import Coordinator
from brain.voice_trials import _await, _check, _Trial, _words
from scripts.agent_pilot import baseline

PAIRS = (
    ("What is the moon?", "moon", "The Moon is Earth's natural satellite."),
    ("What is iron?", "iron", "Iron is a metal that magnets can attract."),
    ("Why does bread rise?", "bread", "Yeast releases gas that lifts the dough."),
    (
        "What is a rainbow?",
        "rainbow",
        "A rainbow forms when water droplets split sunlight into colours.",
    ),
)


class Fixed:
    def __init__(self, answer):
        self.answer = answer
        self.calls = 0

    def complete(self, request, stopped):
        self.calls += 1
        return Reply(self.answer)


def quantiles(values):
    return {
        "median": round(median(values), 2),
        "p95": round(sorted(values)[math.ceil(0.95 * len(values)) - 1], 2),
    }


def evaluate(samples):
    metrics = {
        route: {
            key: quantiles([row[key] for row in samples[route]])
            for key in ("first_ms", "stop_ms")
        }
        for route in samples
    }
    first = [r["first_ms"] for r in samples["baseline"]]
    midpoint = median(first)
    tolerance = min(300, max(100, 2 * median(abs(v - midpoint) for v in first)))
    passed = all(
        metrics["candidate"]["first_ms"][k]
        <= metrics["baseline"]["first_ms"][k] + tolerance
        for k in ("median", "p95")
    )
    passed &= (
        metrics["candidate"]["stop_ms"]["p95"]
        <= metrics["baseline"]["stop_ms"]["p95"] + 50
    )
    n = min(map(len, samples.values()))
    return {
        "pairs": n,
        "warm_ms": metrics,
        "tolerance_ms": round(tolerance, 2),
        "verdict": ("pass" if passed else "fail") if n >= 20 else "insufficient",
    }


def one(trial, source, route, pair, audio):
    spoken, word, answer = pair
    provider = Fixed(answer)
    with trial.playback() as (speaker, sink):
        sink.block_at = 0
        question = trial.actor(spoken, audio=audio)
        _check(word in _words(question), "Synthetic question was misrecognised.")
        if route == "baseline":
            result = baseline(
                Case("voice", "paired", question, now=source.now), provider
            )
        else:
            scopes = frozenset({"notes", "system", "library"})
            grant = Grant(
                "fixture",
                "offline",
                "voice",
                "v1",
                scopes,
                scopes,
                expires=monotonic() + 60,
            )
            broker = Broker(source, lambda: grant)
            result = Turn(question, provider, broker, today=source.now.date()).run()
        _check(
            result.answer == answer and provider.calls == 1, "Direct answer changed."
        )
        speaker.begin_reply(question)
        speaker.feed(result.answer, final=True)
        _check(sink.partial.wait(10), "Virtual output did not begin.")
        first_ms = 1000 * (sink.first_signal - trial.last_end)
        coordinator = Coordinator(None)
        onset = monotonic()
        coordinator.interrupt(speaker)
        _await(lambda: sink.stop_time is not None, "Virtual output did not stop.")
        _check(
            not sink.played and speaker.reply.cursor == 0,
            "A stopped fragment was counted as played.",
        )
        return {"first_ms": first_ms, "stop_ms": 1000 * (sink.stop_time - onset)}


def run(count):
    os.environ["AI_TEACHER_EMBEDDINGS"] = "off"
    trial = _Trial(seed=41, real=True, realtime=True)
    inputs = [trial._render(q) for q, _, _ in PAIRS]
    samples = {"baseline": [], "candidate": []}
    with (
        TemporaryDirectory(prefix="jarvis-agent-voice-") as root,
        Sources(Path(root), (), (), (), datetime(2026, 3, 5, tzinfo=UTC)) as source,
    ):
        for i in range(-1, count):
            j = i % len(PAIRS)
            for route in reversed(samples) if i % 2 else samples:
                result = one(trial, source, route, PAIRS[j], inputs[j])
                if i >= 0:
                    samples[route].append(result)
    return evaluate(samples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, choices=range(1, 41), default=20)
    n = parser.parse_args().pairs
    with FileLock(str(Path(gettempdir()) / "ai-teacher-voice-trial.lock"), timeout=180):
        report = run(n)
    print(json.dumps(report))
    return int(report["verdict"] != "pass")


if __name__ == "__main__":
    raise SystemExit(main())
