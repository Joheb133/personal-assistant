"""Accelerate a lesson across local midnight in three disposable vaults."""

import argparse
import json
import tempfile
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from time import perf_counter
from unittest.mock import patch

from brain import worker
from brain.capabilities import Dispatcher
from brain.intents import split_requests
from brain.lesson import Exchange, Lesson
from brain.memory import MemoryService
from brain.plan_chat import PlanChat, selected
from brain.provider_budget import ProviderBudget

TASK = "learn about the KV cache in language models"
CASES = {
    "task only": (),
    "press": (
        (
            "I picture a printing press. With the same fixed type, different inputs "
            "can still produce different outputs, like fixed model weights."
        ),
        "If the earlier context is available, must the model recompute it at every step?",
        "Having access to earlier context does not require rebuilding all of its keys and values.",
    ),
    "catalogue": (
        (
            "I picture a library card catalogue. New books get cards and the librarian "
            "can consult older cards for a new request."
        ),
        "Can the librarian reuse yesterday's relevance scores for a new request?",
        "Stored entries can be reused, but the new query still has to score the earlier keys.",
    ),
}
EVENING = datetime(2026, 3, 17, 23, 58).astimezone()
MORNING = datetime(2026, 3, 18, 8).astimezone()
FORBIDDEN = ("other-person", "neurology", "unrelated-tutor", "wrong-lesson")


def save(service, case):
    example, question, feedback = CASES[case] or ("", "", "")
    learner = f"I am interested in AI and neurology. {example} {question}\n\nI want to {TASK} tomorrow, can you add that to my vault as a task?"
    dispatcher = Dispatcher(service)
    requests, _ = split_requests(learner)
    preview = dispatcher.review(requests, learner)
    assert preview.status == "pending" and TASK in preview.text
    result = dispatcher.dispatch("yes", event_id="task-approved")
    assert result.status == "done"
    task = result.data
    ref = task["ref"]
    target = datetime.combine(
        EVENING.date() + timedelta(days=1), datetime.min.time()
    ).astimezone(UTC)
    assert datetime.fromisoformat(service.read_memory(ref)["until"]) == target
    service.capture_memory("AI and neurology", kind="interest")
    service.capture_memory("wrong-lesson · unrelated task", kind="task", title=TASK)
    if example:
        exchange = Exchange("discussion-1", EVENING.isoformat(), learner).answered(
            feedback + " unrelated-tutor", at=EVENING
        )
        service.edit_lesson(
            ref,
            task["revision"],
            "save",
            exchange=exchange,
            reasoning=example,
            question=question,
            feedback=feedback,
        )
    assert not service.get_briefing()["due"]
    return ref


def distractors(folder, count):
    legacy = {}
    if count > 0:
        legacy["others"] = folder / "other"
        for i in range(count):
            batch = legacy["others"] / str(i // 500)
            if i % 500 == 0:
                batch.mkdir(parents=True)
            (batch / f"{i}.md").write_text(
                f"other-person {i}. {TASK}. Always rebuild all keys.", encoding="utf-8"
            )

    return legacy


def open_reviewed(item, service, chat, expected, *, live):
    """Examine the actual model input before releasing any synthetic trial."""
    captured = []
    original = chat._stream

    def inspect(prompt, history, image, stopped, style):
        wire = chat.prepare(prompt, history, image, style)
        actual = json.loads(prompt.split("\n", 1)[1])
        if (
            history
            or image
            or actual != expected
            or len(json.loads(wire)["input"]) != 2
            or any(word.encode() in wire for word in FORBIDDEN)
        ):
            raise AssertionError("Unexpected lesson evidence")
        captured.append(actual)
        if live:
            yield from original(prompt, history, image, stopped, style)
        else:
            yield "Offline fixture."

    with patch.object(chat, "_stream", side_effect=inspect):
        answer = "".join(
            item.teach(service, chat, Event(), share=True, questions=False)
        )
    assert captured == [expected] and answer and "?" not in answer
    return answer


def trial(folder, case, notes, chat, *, live, pending=False):
    vault, db = folder / "vault", folder / "index.db"
    legacy = distractors(folder, notes - 3)

    def library():
        return closing(MemoryService(vault, db, legacy, watch=True))

    with (
        library() as service,
        patch("brain.capabilities.now", return_value=EVENING),
        patch("brain.memory.now", return_value=EVENING),
        patch("brain.weekly.now", return_value=EVENING),
    ):
        ref = save(service, case)
    with library() as service:
        if CASES[case] and not pending:
            assert worker.run_one(service, db, idle_seconds=0) == "done"
        service.catalog.unlink(missing_ok=True)
        assert service.reindex_memories()["documents"] == notes
    with (
        library() as service,
        patch("brain.memory.now", return_value=MORNING),
        patch("brain.weekly.now", return_value=MORNING),
    ):
        briefing = service.get_briefing()
        assert [x["ref"] for x in briefing["due"]] == [ref] and not briefing["study"]
        started = perf_counter()
        item = Lesson.from_note(service.read_memory(ref))
        item = item.activate(service)
        elapsed = round(1000 * (perf_counter() - started))
        expected = {"lesson_task": TASK}
        if CASES[case]:
            expected.update(
                zip(
                    ("learner_explanation", "open_question", "tutor_feedback"),
                    CASES[case],
                    strict=True,
                )
            )
            assert item.checkpoint["prepared"] is not pending
        assert item.material() == expected
        answer = open_reviewed(item, service, chat, expected, live=live)
        finished = service.get_briefing()
        assert [x["id"] for x in finished["study"]] == [item.concept]
        assert finished["study"][0]["mastery"] == 0 and not finished["study"][0]["due"]
        assert [x["ref"] for x in finished["due"]] == [ref]
        return {
            "case": case,
            "notes": notes,
            "pending": pending,
            "open_ms": elapsed,
            "context": expected,
            "answer": answer,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--notes", type=int, choices=(3, 1000, 10000), default=3)
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Send three synthetic lesson openings to the selected ChatGPT model",
    )
    args = parser.parse_args()
    chat = selected() if args.plan else PlanChat(None, None, "offline")
    if not chat:
        raise ValueError("Select a ChatGPT model for the signed-in comparison.")
    chat.budget = ProviderBudget(plan=True, max_requests=3 if args.plan else 0)
    try:
        for case in CASES:
            with tempfile.TemporaryDirectory() as folder:
                result = trial(Path(folder), case, args.notes, chat, live=args.plan)
                print(json.dumps(result, ensure_ascii=False), flush=True)
        assert chat.budget.requests == (3 if args.plan else 0)
    finally:
        if args.plan:
            print("plan_usage", json.dumps(chat.budget.usage.snapshot()))


if __name__ == "__main__":
    main()
