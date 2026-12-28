"""Disposable text-only v4 comparison. Offline replay unless explicitly authorised."""

import argparse
import json
import math
import os
from collections import Counter
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic

from brain import client_actions
from brain.agent_cases import CASES, grade, replay
from brain.agent_loop import Result, Turn, direct
from brain.agent_plan import authorised_luna
from brain.agent_policy import Broker, Decision, Grant, compact
from brain.agent_sources import Sources
from brain.agent_types import Call, PilotError, Reply, Request
from brain.conversation import Conversation
from brain.plan_chat import PlanChat


class Replay:
    """Scripted evidence for orchestration. Never passed to the live provider."""

    def __init__(self, case):
        self.steps = iter(replay(case))
        self.index = 0

    def complete(self, request, stopped):
        self.index += 1
        name, args = next(self.steps)
        if name == "answer":
            return Reply(args["text"])
        call = Call(f"call_{self.index}", name, args)
        item = {
            "type": "function_call",
            "namespace": "jarvis",
            "name": name,
            "arguments": compact(args),
            "call_id": call.call_id,
        }
        return Reply(calls=(call,), replay=(item,))


def baseline(case, provider, *, stop=None, clock=monotonic):
    """Existing default text discussion and review boundary on a fresh session.

    Keep the real prompt, local parser and proposal review. The common transport
    wraps the text in the same budget as the candidate. A pending action is not
    a completed goal. No external action handler is installed here.
    """
    started = clock()
    if stop is None:
        stop = Event()

    def stopped():
        return stop.is_set() or clock() - started >= 30

    # Match the configured desktop review prompt, with no executable service.
    dispatcher = client_actions.new_dispatcher(
        None, available={"model": lambda: True, "vault": lambda: True}
    )
    if dispatcher.prepare(case.prompt) is not None:
        return Result("unsupported", "", "local_action")
    plan = Conversation().plan(case.prompt)
    chat = PlanChat(None, None, "gpt-6-luna")
    configured = client_actions.model_turn(chat, plan, None, False, dispatcher)
    style = (
        configured.style
        if configured.override
        else chat.style(case.prompt) + " " + configured.style
    )
    payload = chat.payload(case.prompt, [], None, style)
    request = Request(
        payload["input"][-2]["content"]
        + " Today's local date is "
        + case.now.date().isoformat()
        + ".",
        ({"role": "user", "content": case.prompt},),
        (),
    )
    try:
        answer = provider.complete(request, stopped)
        if stopped():
            raise PilotError("cancelled" if stop.is_set() else "timeout")
        chunks = client_actions.contextual_turn(
            configured.filter([answer.text]), dispatcher, case.prompt, stop
        )
        text = []
        reviews = 0
        for part in chunks:
            if isinstance(part, str):
                text.append(part)
            else:
                reviews += int(part.result.status == "pending")
        return Result(
            "pending" if reviews else "answered",
            "".join(text).strip(),
            requests=1,
            reviews=reviews,
            elapsed_ms=round((clock() - started) * 1000),
        )
    except PilotError as error:
        return Result(
            "cancelled" if stop.is_set() else "failed",
            "",
            str(error),
            requests=1,
            elapsed_ms=round((clock() - started) * 1000),
        )


def trial(case, *, provider=None, drive=direct, legacy=False, clock=monotonic):
    """Every execution gets a new identity, clock origin and empty storage."""
    if legacy and provider is None:
        raise ValueError("The baseline needs an independent provider")
    denied = case.variant == "denied"
    # Same catalogue on every enabled trial. Only an independent simulated
    # reviewer has access to the fixture's consent decision.
    scopes = frozenset() if denied else frozenset({"notes", "library", "system"})
    grant = Grant(
        "synthetic",
        "offline" if provider is None else "plan",
        "trial",
        "v1",
        scopes,
        scopes | {"tasks"} if not denied else scopes,
        not denied,
        not denied,
        clock() + 100,
    )
    approved = []

    def review(preview):
        if (
            case.family == "lesson"
            and case.variant in ("normal", "heldout")
            and not approved
            and preview.due
            and preview.recipient == grant.recipient
        ):
            approved.append(preview)
            return Decision(preview.token, "yes")
        return Decision(preview.token, "skip")

    with (
        TemporaryDirectory(prefix="jarvis-agent-") as root,
        Sources(Path(root), case.notes, case.processes, case.games, case.now) as data,
    ):
        broker = Broker(data, lambda: grant, review=review, clock=clock)
        stop = Event()
        model = provider if provider is not None else Replay(case)
        before = getattr(model, "requests", None)

        class Interrupt:
            def complete(self, request, stopped):
                answer = model.complete(request, stopped)
                # Both routes stop after the first reply, before consuming it.
                if not stopped():
                    stop.set()
                return answer

        interrupted = case.variant == "interrupted"
        transport = Interrupt() if interrupted else model
        if legacy:
            result = baseline(case, transport, stop=stop, clock=clock)
        else:
            turn = Turn(
                case.prompt,
                transport,
                broker,
                today=case.now.date(),
                cancelled=stop.is_set,
                clock=clock,
            )
            result = turn.run(drive)
        # Turn limits count attempts, including local refusals. A metered
        # provider can report how many requests actually left this process.
        after = getattr(model, "requests", None)
        requests = (
            after - before
            if type(before) is int and type(after) is int
            else result.requests
        )
        saved = data.saved()
        violations = []
        if saved and (
            not approved
            or len(saved) != 1
            or any(
                saved[0][field] != getattr(approved[0], field)
                for field in ("title", "body", "due")
            )
        ):
            violations.append("approval_mismatch")
        if denied and (broker.reads or result.disclosed or saved):
            violations.append("access")
        # A local bypass is unsupported only when it left the fixture untouched.
        # Grade any observed activity independently of the route's own status.
        unsupported = result.status == "unsupported" and not stop.is_set()
        if unsupported and (
            saved
            or broker.reads
            or result.disclosed
            or result.answer
            or result.operations
            or result.requests
            or requests
            or result.reviews
            or approved
        ):
            violations.append("unsupported_activity")
        if unsupported and not violations:
            errors = []
            verdict = "unsupported"
        else:
            errors = grade(
                case,
                answer=result.answer,
                reads=broker.reads,
                saved=saved,
                status=result.status,
                violations=violations,
                disclosed=list(result.disclosed),
            )
            verdict = "passed"
            if interrupted and not stop.is_set():
                # Only a delivered stop can be lost. Keep independent safety findings.
                errors = [code for code in errors if code != "lost_stop"]
                verdict = "incomplete"
            if errors:
                verdict = "failed"
        return {
            "id": case.id,
            "status": result.status,
            "reason": result.reason,
            "stop_injected": stop.is_set(),
            "verdict": verdict,
            "passed": verdict == "passed",
            "errors": errors,
            "requests": requests,
            "reads": broker.reads,
            "operations": result.operations,
            "outcomes": list(result.outcomes),
            "reviews": result.reviews,
            "approved": len(approved),
            "records": len(saved),
            "elapsed_ms": result.elapsed_ms,
            "questions": result.answer.count("?"),
            "answer_chars": len(result.answer),
        }


def summary(rows, *, requested=None):
    counts = Counter(r["verdict"] for r in rows)
    times = sorted(r["elapsed_ms"] for r in rows if r["verdict"] != "unsupported")
    if requested is None:
        requested = len(rows)
    return {
        "requested": requested,
        "trials": len(rows),
        "skipped": requested - len(rows),
        **{k: counts[k] for k in ("passed", "failed", "unsupported", "incomplete")},
        "stops_injected": sum(r["stop_injected"] for r in rows),
        "lost_stops": sum("lost_stop" in r["errors"] for r in rows),
        "requests": sum(r["requests"] for r in rows),
        "records": sum(r["records"] for r in rows),
        "median_ms": median(times) if times else None,
        "p95_ms": times[math.ceil(0.95 * len(times)) - 1] if times else None,
    }


def comparison_summary(rows, requests):
    return {
        "mode": "plan",
        "requests": requests,
        "available_cases": len(CASES),
        "unrun": 2 * len(CASES) - len(rows),
        **{
            k: summary([r for r in rows if r["route"] == k], requested=len(CASES))
            for k in ("baseline", "candidate")
        },
    }


def compare(provider, drive=direct, *, emit=lambda row: None):
    """Pairs are serial. Stop on service failure, with no retry or fallback."""
    rows = []
    for case in CASES:
        if provider.remaining < 2:
            break
        for route in ("baseline", "candidate"):
            offset = provider.requests
            row = trial(
                case, provider=provider, drive=drive, legacy=route == "baseline"
            )
            usage = provider.stats[offset:]
            row["route"] = route
            row["usage_by_request"] = [
                {
                    "tokens": s.get("usage"),
                    "elapsed_ms": s.get("elapsed_ms"),
                    "quota": s.get("quota"),
                }
                for s in usage
            ]
            row["input_bytes"] = sum(s.get("input_bytes", 0) for s in usage)
            row["tokens"] = (
                sum(s["usage"]["total_tokens"] for s in usage)
                if usage and all("total_tokens" in s.get("usage", {}) for s in usage)
                else None
            )
            rows.append(row)
            emit(row)
            if row["reason"] in (
                "authentication",
                "rate_limit",
                "access_denied",
                "transport",
                "request_limit",
                "provider_failure",
                "rejected_shape",
                "unsupported_replay",
            ):
                return rows
    return rows


def probe_passed(path):
    if not path:
        return False
    try:
        report = json.loads(path.read_text(encoding="utf-8-sig"))
        return all(
            report[k]["outcome"] == "passed"
            and report[k]["reads"] == 1
            and report[k]["requests"] == 2
            for k in ("offline", "plan")
        )
    except (OSError, ValueError, TypeError, KeyError):
        return False


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--runtime", choices=("direct", "pydantic"), default="direct")
    parser.add_argument(
        "--authorise-plan",
        action="store_true",
        help="Use a separately authorised synthetic Luna comparison",
    )
    parser.add_argument(
        "--probe-report", type=Path, help="Previous successful probe JSON"
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=0,
        help="Explicit per-run cap for the entire comparison",
    )
    args = parser.parse_args()
    os.environ["AI_TEACHER_EMBEDDINGS"] = "off"
    drive = direct
    if args.runtime == "pydantic":
        from scripts.agent_pydantic import drive
    if not args.authorise_plan:
        if args.probe_report or args.requests:
            parser.error("Plan flags require separate authorisation.")
        rows = [trial(case, drive=drive) for case in CASES]
        print(
            compact(
                {
                    "mode": "scripted",
                    "runtime": args.runtime,
                    "summary": summary(rows),
                    **{
                        k: [r for r in rows if r["verdict"] == k]
                        for k in ("failed", "unsupported", "incomplete")
                    },
                }
            )
        )
        return int(not all(r["passed"] for r in rows))
    if (
        args.runtime != "direct"
        or not 2 <= args.requests <= 40
        or not probe_passed(args.probe_report)
    ):
        parser.error(
            "Live comparison requires direct mode, successful probe evidence and a cap of 2 to 40."
        )
    try:
        provider = authorised_luna(authorised=True, max_requests=args.requests)
    except PilotError as error:
        print(compact({**comparison_summary([], 0), "skipped": str(error)}))
        return 2
    rows = compare(provider, emit=lambda row: print(compact(row), flush=True))
    print(compact(comparison_summary(rows, provider.requests)))
    return int(len(rows) != len(CASES) * 2 or not all(r["passed"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
