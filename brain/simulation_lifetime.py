"""Simulate elapsed days for the application, never for the runner's clocks."""

from contextlib import ExitStack, closing
from datetime import UTC, datetime, timedelta
from time import perf_counter
from unittest.mock import patch

from . import memory, scheduler, service, weekly
from .activity import Activity
from .conversation import Conversation
from .memory import MemoryService
from .service import BrainService
from .simulation_cases import require


def course(home, options, report):
    # The same 1.5x clock as scripts.course_replay, with a durable resume check.
    with closing(
        MemoryService(home / "vault", home / "brain.db", {}, watch=True)
    ) as lib:
        second = 0
        lesson = Activity(
            lib,
            {
                "kind": "video",
                "url": "https://study.invalid/trace",
                "title": "Synthetic replay",
            },
            timer=lambda: second,
        )
        peak = 0
        for seq in range(20001):
            second = round(seq * 0.6, 2)
            event = {
                "seq": seq,
                "at": round(seq * 0.9, 2),
                "rate": 1.5,
                "session": lesson.session,
                "epoch": 0,
                "playing": True,
                "caption": f"Example {seq // 4} uses partial derivatives and local gradients.",
            }
            if not lesson.observe(event):
                raise AssertionError(f"rejected event {seq}")
            peak = max(peak, len(lesson.recent))
        require(
            report,
            "5h coverage, bounded cues",
            lesson.state["covered"] == [[0, 18000]] and peak <= 240,
        )
        lesson.stop()
        try:
            accepted = lesson.observe(event | {"seq": 20001})
        except ValueError:
            accepted = False
        require(report, "late input rejected", not lesson.recent and not accepted)
        report["metrics"].update(peak_cues=peak, simulated_seconds=second)
    with closing(MemoryService(home / "vault", home / "brain.db", {})) as lib:
        require(
            report, "restart at 5h", lib.recent_activities()[0]["position"] == 18000
        )


def lifetime(home, options, report):
    """Simulated six-month history, including a real index rebuild and grading."""
    at = datetime(2030, 1, 1, tzinfo=UTC)
    metrics = report["metrics"]
    size = options["notes"]
    with ExitStack() as stack:
        # Patch import sites independently of SQLite wall time and process limits.
        for module in (memory, scheduler, service, weekly):
            stack.enter_context(patch.object(module, "now", lambda: at))

        root = home / "vault"
        db = home / "brain.db"
        legacy = home / "legacy"
        view = stack.enter_context(closing(MemoryService(root, db, {})))
        tutor = BrainService(root, db)
        view.capture_memory(
            "Abandoned project about bicycle wheels", kind="project", retry_key="wheels"
        )
        article = view.capture_memory("Read about recursion", kind="interest")
        view.start_learning(article["ref"], "recursion", "Recursion")
        require(
            report,
            "reading does not grade",
            tutor.read_note("recursion")["frontmatter"]["mastery"] == 0,
        )
        pref = view.capture_memory("Prefer recipes with cumin", kind="preference")[
            "ref"
        ]
        view.revise_memory(pref, "correct", "Prefer recipes with mint")
        lesson = view.capture_memory("Publish a telescope guide", kind="task")
        view.revise_memory(
            lesson["ref"], "defer", until=(at + timedelta(days=14)).isoformat()
        )
        Conversation(view).plan("Remember that I prefer brief answers.")
        for month in range(1, 7):
            at += timedelta(days=30)
            view.close()
            view = stack.enter_context(closing(MemoryService(root, db, {})))
            tutor = BrainService(root, db)
            view.capture_memory(
                f"Return home idea {month}, study architecture.", kind="idea"
            )
            tutor.record_review(
                "recursion", 3, min(5, month), "Worked example", f"example-{month}"
            )
            if month <= 2:
                card = view.get_briefing()["weekly"]
                require(
                    report,
                    f"month {month} due item",
                    card and card["ref"] == lesson["ref"],
                )
                view.weekly_action(
                    card["suggestion_id"], "later" if month == 1 else "drop"
                )
            else:
                card = view.get_briefing()["weekly"]
                require(
                    report,
                    "dropped reminder stays hidden",
                    not card or card["ref"] != lesson["ref"],
                )
        require(report, "six durable reviews", tutor.reindex_vault()["reviews"] == 6)
        require(
            report,
            "mastery persists",
            tutor.read_note("recursion")["frontmatter"]["mastery"] == 5,
        )
        view.close()

        # Keep distant distractors as independent Markdown files so reindexing
        # exercises directory traversal and the actual catalogue and FTS logic.
        start = perf_counter()
        topics = [
            "home restoration",
            "gardening",
            "bike trails",
            "photography",
            "game design",
            "personal growth",
        ]
        for i in range(size):
            folder = legacy / str(i // 500)
            if i % 500 == 0:
                folder.mkdir()
            (folder / f"{i}.md").write_text(
                f"Draft {i} on {topics[(i + options['seed']) % len(topics)]}.",
                encoding="utf-8",
            )
        view = stack.enter_context(
            closing(MemoryService(root, db, {"archive": legacy}, watch=True))
        )
        metrics.update(simulated_days=180, distractors=size)
        count = view.reindex_memories()["documents"]
        require(
            report,
            "brief answers setting persisted",
            Conversation(view).defaults.get("depth") == "brief",
        )
        metrics.update(
            notes=count, populate_and_index_s=round(perf_counter() - start, 3)
        )
        with view.transaction() as conn:
            seeded = conn.execute(
                "select count(*) from documents where vault='archive'"
            ).fetchone()[0]
        require(
            report,
            "all synthetic notes imported once",
            seeded == size and count >= size + 10,
        )
        require(
            report,
            "old preference text gone",
            not view.recall("cumin", kind="preference")["results"],
        )
        start = perf_counter()
        result = view.recall("mint", kind="preference", limit=1)
        metrics.update(
            recall_ms=round((perf_counter() - start) * 1000, 2),
            semantic=result.get("semantic", False),
        )
        require(
            report,
            "corrected preference is first hit",
            result["results"] and result["results"][0]["ref"] == pref,
        )
        view.revise_memory(pref, "forget")
        require(
            report,
            "forget survives rebuilding",
            view.reindex_memories()["documents"] == count - 1
            and not view.recall(kind="preference")["results"],
        )
        metrics.update(index_bytes=view.catalog.stat().st_size, persisted_reviews=6)
