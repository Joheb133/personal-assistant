"""Accelerated five-hour replay. Only --plan sends two synthetic questions."""

import argparse
import json
import tempfile
import time
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from brain import worker
from brain.activity import Activity
from brain.course_host import Host
from brain.memory import MemoryService
from brain.provider_budget import ProviderBudget
from brain.study_topics import MAX_TOPICS

SOURCE = {
    "kind": "video",
    "title": "Synthetic replay",
    "url": "https://study.invalid/trace",
}
QUESTION = "Why do the carriage and screen rates multiply?"


def moment(i):
    if 9990 <= i < 10010:
        return "The pendulum period is 4 seconds.", 8991, 9009
    if i >= 19970:
        if i < 19985:
            return "The carriage calibration is 99 mm per tick.", 17973, 18001
        return "Correction: carriage calibration is 7 mm per tick.", 17973, 18001
    return f"Example {i // 4} uses partial derivatives and local gradients.", None, None


def replay(service, notes):
    wall = time.perf_counter()
    cpu = time.process_time()
    tick = 0
    peak = 0
    a = Activity(service, SOURCE, timer=lambda: tick)
    for i in range(20_001):
        tick = round(i * 0.6, 2)
        caption, start, end = moment(i)
        accepted = a.observe(
            {
                "seq": i,
                "at": round(i * 0.9, 2),
                "rate": 1.5,
                "session": a.session,
                "epoch": 0,
                "playing": True,
                "caption": caption,
                "duration": 18001,
                "chapter": {"start": start, "end": end} if end else None,
            }
        )
        assert accepted
        peak = max(peak, len(a.recent))
    assert a.state["covered"] == [[0, 18000]]
    assert peak <= 240 and len(a.state["topics"]) <= MAX_TOPICS
    a.update_question(a.begin_question(QUESTION), "open")
    a.stop()
    assert not a.recent
    print(
        "Media seconds",
        a.position,
        "simulated wall seconds",
        tick,
        "peak cues",
        peak,
        "topic groups",
        len(a.state["topics"]),
        "elapsed",
        round(time.perf_counter() - wall, 2),
        "CPU seconds",
        round(time.process_time() - cpu, 2),
        flush=True,
    )
    if worker.run_one(service, service.db_path, idle_seconds=0) != "done":
        raise RuntimeError("The local topic job did not finish")
    before = time.perf_counter()
    rebuilt = service.reindex_memories()
    assert rebuilt["documents"] == notes
    print(
        "Notes rebuilt", notes, "elapsed", round(time.perf_counter() - before, 2), "s"
    )
    assert not service.recall(kind="transcript")["results"]


def check_turn(host, sent, question, required, excluded, *, live):
    a = host.activity
    assert not a.turns
    # Inspect the exact prompt at the generation boundary before allowing
    # a signed-in request. Silent observation and the offline mode never infer.
    generate = host.generate

    def inspect(prompt, image, label, history):
        if (
            image
            or history
            or "Distractor" in prompt
            or "813 mm" in prompt
            or "617 seconds" in prompt
            or not all(item in prompt for item in required)
            or any(item in prompt for item in excluded)
        ):
            raise AssertionError("Unexpected lesson evidence")
        if live:
            generate(prompt, image, label, history)

    sent.clear()
    with patch.object(host, "generate", side_effect=inspect) as call:
        host.dispatch(
            {
                "op": "ask",
                "session": a.session,
                "epoch": a.epoch,
                "question": question,
                "mode": "follow",
            }
        )
        call.assert_called_once()
    if live:
        while not sent or sent[-1]["op"] not in ("answer", "error"):
            host.dispatch(host.queue.get(timeout=60))
        if sent[-1]["op"] == "error":
            raise RuntimeError(sent[-1]["text"])
        print(a.location(), sent[-1]["text"], flush=True)
    else:
        host.dispatch({"op": "cancel", "session": a.session})


def resume(service, chat):
    sent = []
    host = Host(service, sent.append, cloud=chat)
    start = time.perf_counter()
    host.dispatch({"op": "open", "source": dict(SOURCE, at=18000), "planAware": True})
    print(
        "Fresh host open (ms)", round(1000 * (time.perf_counter() - start)), flush=True
    )
    a = host.activity
    try:
        assert sent[-1]["return_point"]["question"] == QUESTION
        assert sent[-1]["topics"] and not host.budget.requests
        check_turn(
            host,
            sent,
            "What corrected calibration did we reach and what question did I leave open?",
            ("7 mm", QUESTION, "course captions"),
            ("99 mm", "pendulum"),
            live=bool(chat),
        )
        host.dispatch(
            {
                "op": "sample",
                "session": a.session,
                "seq": 1,
                "at": 9000,
                "epoch": 1,
                "rate": 1.5,
            }
        )
        check_turn(
            host,
            sent,
            "What period was the demonstration using here?",
            ("4 seconds", "pendulum"),
            ("7 mm", "99 mm", QUESTION, "carriage"),
            live=bool(chat),
        )
        assert host.budget.requests == (2 if chat else 0)
        print("PASS rebuilt lesson, open question and rewind", flush=True)
    finally:
        host.cancel()
        a.stop()
        host.speaker.close()
        if chat:
            print("plan_usage", json.dumps(host.budget.usage.snapshot()))


def main(folder, *, plan=False, notes=1):
    vault = folder / "vault"
    db = folder / "replay.db"
    if any(folder.iterdir()):
        raise ValueError("Use an empty disposable folder.")
    legacy = {}
    if notes > 1:
        # Plausible lexical matches from other lessons have no authority over
        # this video's calibration, even after reopening a large vault.
        legacy["archive"] = folder / "archive"
        for i in range(notes - 1):
            batch = legacy["archive"] / str(i // 500)
            if i % 500 == 0:
                batch.mkdir(parents=True)
            (batch / f"{i}.md").write_text(
                f"Distractor {i}. Carriage calibration is 813 mm per tick. "
                "The pendulum period is 617 seconds.",
                encoding="utf-8",
            )
    with patch(
        "socket.create_connection", side_effect=AssertionError("Unexpected network")
    ):
        with closing(MemoryService(vault, db, legacy, watch=True)) as service:
            replay(service, notes)
        if not plan:
            with closing(MemoryService(vault, db, legacy, watch=True)) as service:
                resume(service, None)
            return
    from brain.plan_chat import selected

    chat = selected()
    if not chat:
        raise ValueError("Select a ChatGPT model for the signed-in trial.")
    chat.budget = ProviderBudget(plan=True, max_requests=2)
    with closing(MemoryService(vault, db, legacy, watch=True)) as service:
        resume(service, chat)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--notes",
        type=int,
        choices=(1, 1000, 10000),
        default=1,
        help="Total notes including the lesson and disposable conflicting notes",
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Send two synthetic turns to the selected ChatGPT plan model",
    )
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as t:
        main(Path(t), plan=args.plan, notes=args.notes)
