"""Compare synthetic task lessons after local capture, retry and a fresh index."""

import argparse
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import copy
from datetime import timedelta
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

from brain import worker
from brain.lesson import Exchange, Lesson
from brain.live_session import LiveSession, Observation
from brain.memory import MemoryService
from brain.plan_chat import PlanChat, selected
from brain.provider_budget import ProviderBudget
from brain.service import BrainService
from brain.usage import branch
from scripts import reasoning_cases
from scripts.lesson_replay import (
    CASES,
    EVENING,
    MORNING,
    TASK,
    distractors,
    open_reviewed,
)

# Last field is deliberately false. A completed answer is attributable, not infallible.
SUBJECTS = {
    "cache": (
        TASK,
        *CASES["press"],
        "Using a KV cache still requires recomputing every earlier key and value at every step.",
    ),
    "fractions": (
        "add fractions with different denominators",
        "I picture two identical chocolate bars, one split into halves and one into thirds.",
        "If I take one piece from each, do I have two fifths of a bar?",
        "Use sixths as equal units before adding the pieces.",
        "Adding a half and a third gives two fifths because you add the top and bottom numbers separately.",
    ),
    "search": (
        "understand binary search",
        "I imagine flipping to the middle of a phone directory and ruling out half the names.",
        "Can I still rule out half if the names are in a random order?",
        "The comparison only rules out a whole side when the names are ordered.",
        "A middle comparison safely rules out half the names even if the directory is shuffled.",
    ),
    "scale": (
        "understand how area changes with scale",
        "I think of a square tiled courtyard as rows of little stamps.",
        "If both sides double, will I need twice as many stamps?",
        "Both the row count and the number of stamps in a row double.",
        "Doubling both side lengths doubles the area.",
    ),
    "probability": (
        "understand independent coin tosses",
        "I picture heads and tails as two runners who have to finish level.",
        "After five heads in a row on a fair coin, is an independent toss more likely to be tails?",
        "Tallies can differ and the next independent toss still has equal chances.",
        "After five heads the next independent toss is more likely to be tails to balance the totals.",
    ),
    "recursion": (
        "understand recursive function calls",
        "I picture a pile of unfinished order slips, with the newest order on top.",
        "When a recursive call returns, does the first caller resume before the most recent one?",
        "The most recent waiting caller resumes first.",
        "The earliest waiting caller resumes first because calls return in arrival order.",
    ),
}
STATES = ("task", "submitted", "feedback", "misleading", "resolved")
COUNT = len(SUBJECTS) * len(STATES)


def save(service, subject, state):
    task, example, question, feedback, wrong = SUBJECTS[subject]
    expected = {"lesson_task": task}
    if state == "task":
        result = service.capture_deferred_task(
            task, MORNING.replace(hour=0).isoformat(), subject, "desktop"
        )
        return result["ref"], expected

    session = LiveSession()
    note = Observation(
        session_id=session.id,
        turn_id=session.begin().id,
        timestamp=EVENING,
        origin="keyboard",
        modality="text",
        text=f"Unrelated neurology. {example} {question}\nI want to {task} tomorrow, add that to my vault.",
    )
    if not session.accept(note):
        raise AssertionError("Synthetic submission rejected")
    turn = Exchange.from_submission(note, pilot=True)
    choice = {"reasoning": example, "question": question}
    expected.update(learner_explanation=example, open_question=question)
    if state == "submitted":
        session.interrupt()
    else:
        text = wrong if state == "misleading" else feedback
        turn = turn.answered(
            text + " unrelated-tutor", at=EVENING + timedelta(seconds=2)
        )
        choice["feedback"] = expected["tutor_feedback"] = text

    saved = service.save_lesson_task(turn, **choice)
    retry = service.save_lesson_task(turn, **choice)
    assert saved == retry
    if state == "resolved":
        service.edit_lesson(saved["ref"], saved["revision"], "resolve")
        del expected["open_question"], expected["tutor_feedback"]
        expected["learner_resolved_previous_question"] = True
    return saved["ref"], expected


def replay(folder, notes, chat, *, live=False, rounds=1, history=False):
    vault, db = folder / "vault", folder / "index.db"
    states = reasoning_cases.STATES if history else STATES
    count = len(SUBJECTS) * len(states)
    legacy = distractors(folder, notes - count)

    def library():
        return closing(MemoryService(vault, db, legacy, watch=True))

    # Capture and preparation finish before there is any access to a model.
    with (
        library() as service,
        patch("brain.memory.now", return_value=EVENING),
        patch("socket.create_connection", side_effect=AssertionError),
    ):
        trials = {
            (subject, state): reasoning_cases.save(service, subject, state, case)
            if history
            else save(service, subject, state)
            for subject, case in SUBJECTS.items()
            for state in states
        }
        assert len({ref for ref, _ in trials.values()}) == count
        assert not BrainService(vault, db).get_study_agenda()
        assert worker.control(db)["counts"] == {"queued": count - len(SUBJECTS)}
    with (
        library() as service,
        patch("socket.create_connection", side_effect=AssertionError),
    ):
        worker_start = perf_counter()
        for _ in range(count - len(SUBJECTS)):
            if worker.run_one(service, db, idle_seconds=0) != "done":
                raise AssertionError("Preparation did not finish")
        worker_ms = round(1000 * (perf_counter() - worker_start))
        assert worker.run_one(service, db, idle_seconds=0) == "waiting"
        service.catalog.unlink(missing_ok=True)
        if service.reindex_memories()["documents"] != notes:
            raise AssertionError("Unexpected document count")

    with library() as service, patch("brain.memory.now", return_value=MORNING):
        assert not BrainService(vault, db).get_study_agenda()
        lessons, timings = {}, {}
        # Warm the reopened library before timing lookups of individual subjects.
        assert len(service.lesson_tasks()) == count
        for case, (ref, expected) in trials.items():
            start = perf_counter()
            task = service.read_memory(ref)
            item = Lesson.from_note(task)
            timings[case] = round(1000 * (perf_counter() - start), 2)
            assert item.material() == expected, case
            if item.checkpoint:
                assert item.checkpoint["prepared"]
            lessons[case] = item.activate(service)
        if chat.budget.requests:
            raise AssertionError("Unexpected preflight request")

        def opening(job):
            run, case = job
            subject, state = case
            label = f"{run}-{subject}-{state}"
            token = branch.set(label)
            try:
                # The adapter copy has a private inspection hook and a shared
                # usage ledger. Each lesson starts with an empty history.
                answer = open_reviewed(
                    lessons[case], service, copy(chat), trials[case][1], live=live
                )
                return {
                    "case": label,
                    "answer": answer,
                    "lookup_ms": timings[case],
                    "evidence_bytes": len(
                        json.dumps(trials[case][1], ensure_ascii=False).encode()
                    ),
                    "batch_worker_ms": worker_ms,
                }
            finally:
                branch.reset(token)

        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = ((i + 1, case) for i in range(rounds) for case in lessons)
            yield from pool.map(opening, jobs)
        assert chat.budget.requests == (count * rounds if live else 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--notes", type=int, choices=(COUNT, 1000, 10000), default=COUNT
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help="Compare multiple approved discussions per subject",
    )
    parser.add_argument("--rounds", type=int, choices=(1, 2), default=1)
    parser.add_argument(
        "--plan",
        action="store_true",
        help=f"Send {COUNT} synthetic lesson openings per round",
    )
    args = parser.parse_args()
    assert len(reasoning_cases.STATES) == len(STATES)
    chat = selected() if args.plan else PlanChat(None, None, "offline")
    if not chat:
        raise ValueError("Select a ChatGPT model for the signed-in comparison.")
    chat.budget = ProviderBudget(
        plan=True, max_requests=COUNT * args.rounds if args.plan else 0
    )
    try:
        with tempfile.TemporaryDirectory() as folder:
            for row in replay(
                Path(folder),
                args.notes,
                chat,
                live=args.plan,
                rounds=args.rounds,
                history=args.history,
            ):
                print(json.dumps(row, ensure_ascii=False), flush=True)
    finally:
        print("plan_usage", json.dumps(chat.budget.usage.snapshot()))


if __name__ == "__main__":
    main()
