"""Local explanations and previews for the evidence the learner chose to keep."""

import json
from uuid import uuid4

from . import lesson
from .models import now
from .operations import Result
from .task_evidence import Exchange

LESSON_EDITS = {"remove", "forget_feedback", "forget_question", "correct_explanation"}
MODE_CHANGES = {"pause", "resume", "private", "end_private"}


def _records(conn, command, focus, query):
    sql = """SELECT * FROM documents WHERE status <> 'archived'"""
    params = ()
    if command == "inspect":
        sql = "SELECT * FROM documents WHERE ref=?"
        params = (focus["ref"],)
    elif command == "interests":
        sql += " AND kind='interest'"
    elif command == "open":
        sql += """ AND (kind='question' OR (kind='task' AND
                 json_extract(meta,'$.lesson_evidence.excerpts.question') IS NOT NULL))"""
    else:
        if not query.strip():
            raise ValueError("Choose a topic.")
        sql += """ AND (instr(lower(title),?) OR instr(lower(body),?) OR
                  instr(lower(json_extract(meta,'$.lesson_evidence.excerpts.reasoning')),?))"""
        params = (query.lower(),) * 3
        if command == "changes":
            sql += """ AND (json_type(meta,'$.lesson_evidence')='object' OR
                       json_type(meta,'$.corrected_at')='text' OR kind='progress')"""
    return conn.execute(
        sql
        + """ ORDER BY coalesce(json_extract(meta,'$.lesson_evidence.submitted'),
            json_extract(meta,'$.corrected_at'), captured_at) DESC, ref LIMIT 6""",
        params,
    ).fetchall()


def _describe(conn, row, full):
    meta = json.loads(row["meta"])
    body = row["body"] if full else row["body"][:300]
    origin = meta.get("origin", "legacy")
    date = str(meta.get("corrected_at") or row["captured_at"])[:10]
    lines = [f"{date} · {row['title']}"]
    if origin == "assistant":
        lines.append("Assistant interpretation, unconfirmed · " + body)
        for source in conn.execute(
            """SELECT d.title,d.captured_at FROM evidence e JOIN documents d
               ON d.ref=e.dst WHERE e.src=? ORDER BY d.ref""",
            (row["ref"],),
        ):
            lines.append(f"Based on {source['title']} · {source['captured_at'][:10]}")
    elif origin == "legacy":
        lines.append("Read-only source · " + body)
    elif origin == "shared discussion":
        lines.append("Explicitly saved discussion · " + body)
    else:
        label = "Corrected note" if meta.get("corrected_at") else "Saved " + row["kind"]
        lines.append(f"{label} · {body}")
    if (
        row["kind"] == "task"
        and row["vault"] == "personal"
        and (data := lesson.evidence(row, meta.get("lesson_evidence")))
    ):
        words = data["excerpts"]
        source = data.get("events", [{}])[0].get("source", "manual selection")
        label = "Your correction" if data.get("corrected") else "Your explanation"
        lines.append(f"{label} · {data['submitted'][:10]} · {source}")
        lines.append(words["reasoning"] if full else words["reasoning"][:300])
        if words.get("question"):
            lines.append("Your open question · " + words["question"])
        if words.get("feedback"):
            lines.append("Tutor feedback · " + words["feedback"])
        if data.get("resolved"):
            lines.append("You marked the question resolved.")
        lines.append(
            "You approved these words for this task. They do not establish mastery."
        )
    return "\n".join(lines)


def inspect_records(service, command, focus, query):
    """Count current records only. Never store a second profile or a query result."""
    if command == "inspect" and not focus:
        return None, "Find or open a saved note first."
    with service.transaction() as conn:
        for _ in range(2):
            rows = _records(conn, command, focus, query)
            if not service.verify_sources(conn, (row["ref"] for row in rows)):
                break
        else:
            raise ValueError("The evidence changed.")
        if not rows:
            return None, "I have no matching saved evidence."
        first = rows[0]
        if command == "inspect" and first["revision"] != focus["revision"]:
            return None, "That selection changed. Find the note again."
        selected = {k: first[k] for k in ("ref", "revision", "kind", "title")}
        lines = []
        if command != "inspect":
            count = "5 most recent" if len(rows) > 5 else str(len(rows))
            lines.append(
                f"Matching saved records · {count}. The first one is selected."
            )
        if command == "changes":
            lines.append(
                "These are dated records. I can’t infer learning from a correction alone."
            )
        lines.extend(_describe(conn, row, command == "inspect") for row in rows[:5])
        return selected, "\n\n".join(lines)


def control(dispatcher, command, query):
    service = dispatcher.service
    if command in MODE_CHANGES:
        if command in ("pause", "resume"):
            service.pause_observations(command == "pause")
        else:
            dispatcher.private = command == "private"
        dispatcher.clear()
    if command == "status" or command in MODE_CHANGES:
        paused, _ = service.memory_state()
        state = "paused" if paused else "set to explicit selection"
        mode = "Private session" if dispatcher.private else "Standard session"
        text = f"{mode}. Vault discussion memory is {state}. Automatic capture is off."
        if dispatcher.private or paused:
            text += " New discussion excerpts and automatic note lookup are off."
        text += " Explicit note saves, opening lessons and model requests still work."
    else:
        dispatcher.focus, text = inspect_records(
            service, command, dispatcher.focus, query
        )
    return Result("memory_control", "done", text)


def lesson_preview(target, updates, args, event_id, private, paused):
    action = args["action"]
    point = target.get("lesson")
    if not point:
        return None
    if action == "correct_explanation":
        if private or paused:
            return None
        updates.update(
            event=event_id or uuid4().hex,
            submitted=now().isoformat(),
            origin="reviewed-voice" if args["reviewed_voice"] else "keyboard",
            body=args["body"],
        )
        correction(updates).select(reasoning=args["body"])
        question = f"Replace your explanation with “{args['body']}” and remove the previous question and feedback"
    elif action == "forget_feedback" and point.get("tutor_feedback"):
        question = "Forget only the tutor feedback and keep your own words"
    elif action == "forget_question" and point.get("open_question"):
        question = "Forget the open question and its feedback, keeping your explanation"
    elif action == "remove":
        question = "Forget the explanation, question and tutor feedback"
    else:
        return None
    updates["action"] = action
    return (
        f"{question} for “{target['title']}” ({target['ref'][-6:]})? "
        "This removes dependent summaries and pending work. "
        "The task, reminder and formal reviews stay."
    )


def correction(updates):
    return Exchange(
        updates["event"],
        updates["submitted"],
        updates["body"],
        origin=updates["origin"],
    )


def apply_lesson_edit(service, updates):
    args = {}
    action = updates["action"]
    if action == "correct_explanation":
        action = "correct"
        args = {"exchange": correction(updates), "reasoning": updates["body"]}
    return service.edit_lesson(updates["ref"], updates["revision"], action, **args)
