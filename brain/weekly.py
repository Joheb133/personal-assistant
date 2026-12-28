"""On-demand weekly return suggestion, independent of study scheduling."""

import json
import re
from datetime import datetime, timedelta
from uuid import uuid4

from . import retrieval
from .library import digest
from .models import now

WEEK = timedelta(days=7)
_KINDS = {
    "activity",
    "resource",
    "interest",
    "question",
    "project",
    "task",
    "problem",
    "goal",
    "idea",
    "next_action",
}
_ACTIVE = {"saved", "curious", "studying", "active", "open", "in_progress"}


def _due(value, at):
    try:
        return datetime.fromisoformat(value) <= at
    except (ValueError, TypeError):
        return False


def _eligible(row, meta, at):
    return (
        row["vault"] == "personal"
        and not meta.get("evidence")
        and str(meta.get("origin", "")).casefold() != "assistant"
        and (
            row["status"] in _ACTIVE
            or row["status"] == "deferred"
            and _due(meta.get("until"), at)
        )
    )


def _terms(title):
    return set(re.findall(r"[^\W\d_]{9,}", title[:180].casefold())) - {
        "prototype",
        "something",
        "interesting",
        "development",
        "understand",
        "application",
        "assistant",
        "discussion",
        "important",
        "remember",
    }


def _related(conn, project, at):
    """Prefer explicit links. For an inferred match require shared title evidence."""
    focus = (
        [project]
        if project
        else conn.execute(
            """SELECT ref,title,meta,status,vault,revision FROM documents
           WHERE vault='personal' AND captured_at>? AND captured_at<=?
           AND kind IN ('activity','project','goal','task','problem','progress',
                        'discussion','decision','question','idea','next_action')
           ORDER BY captured_at DESC,ref LIMIT 12""",
            ((at - WEEK).isoformat(), at.isoformat()),
        )
    )
    links = {}
    topics = {}
    for row in focus:
        if not _eligible(row, json.loads(row["meta"]), at):
            continue
        ref = row["ref"]
        for (src,) in conn.execute(
            """SELECT src FROM links WHERE dst=? UNION SELECT dst FROM links
               WHERE src=? LIMIT 64""",
            (ref, ref),
        ):
            links.setdefault(src, dict(row))
        if not project:
            for word in sorted(_terms(row["title"]), key=lambda w: (-len(w), w))[:3]:
                topics.setdefault(word, row)
    if not project and topics:
        # A bounded lookup also reaches old unlinked items. Never base a
        # reminder on an embedding alone or on archived transcript text.
        hits = retrieval.search(
            conn,
            " ".join(list(topics)[:12]),
            vault="personal",
            until=(at - WEEK).isoformat(),
            limit=24,
        )["results"]
        for hit in hits:
            matches = sorted(
                _terms(hit["title"]) & topics.keys(), key=lambda w: (-len(w), w)
            )
            if matches and hit["ref"] not in links:
                word = matches[0]
                links[hit["ref"]] = dict(topics[word], word=word)
    return links


def _lesson(state):
    from .activity import clock, seconds, source_key
    from .memory import _activity_url

    source = state["source"]
    if source_key(source) != source:
        return None
    video = state["type"] == "video"
    pin = state.get("detour")
    point = state.get("return_point") or {}
    if pin or point.get("status") == "open":
        target = pin or point
        if (
            target.get("revision") != state.get("revision")
            or pin
            and pin["source"] != source
        ):
            return None
        pos = seconds(target["replay_at"] if pin else target["at"])
        url = _activity_url(source, pos, target.get("anchor"))
        prompt = (
            "Return from your teaching detour"
            if pin
            else "Revisit the question you kept open"
        )
        return (prompt + (f" at {clock(pos)}." if video else "."), url, None)
    pos = seconds(state["position"])
    duration = seconds(state["duration"]) if state.get("duration") else None
    # A mere invitation or seek is not evidence that the lesson was started.
    if (
        not video
        or not state.get("covered")
        or pos <= 0
        or duration
        and pos >= duration - 1
    ):
        return None
    left = None
    chapter = state.get("chapter")
    if isinstance(chapter, dict) and chapter.get("origin") == "player":
        try:
            start, end = seconds(chapter["start"]), seconds(chapter["end"])
            if start <= pos < end and (not duration or end <= duration):
                left = int(end - pos) or None
        except (ValueError, KeyError, TypeError, OverflowError):
            pass
    step = f"Pick up at {clock(pos)}."
    if left:
        step += f" The player showed {clock(left)} left in that chapter."
    return step, _activity_url(source, pos, None), left


def _next(row, meta):
    if row["kind"] == "activity":
        try:
            return _lesson(meta["activity"])
        except (ValueError, TypeError, KeyError, OverflowError, AttributeError):
            return None
    if row["kind"] in {"resource", "interest", "question"}:
        return "Reopen the saved note and choose one question to explore.", None, None
    if row["kind"] in {"task", "next_action"}:
        return "Check whether this step still matters before starting.", None, None
    return "Reopen the note and choose one small thing to try.", None, None


def _candidates(conn, project, ledger, at):
    related = _related(conn, project, at)
    later = ledger.get("later", {})
    cutoff = at - WEEK
    refs = set(related)
    if not project:
        refs.update(later)
        refs.update(
            r[0]
            for r in conn.execute(
                """SELECT ref FROM documents WHERE vault='personal'
               AND (kind='activity' AND captured_at<=? OR status='deferred' AND
                    json_extract(meta,'$.until')<=?)
               ORDER BY captured_at DESC,ref LIMIT 96""",
                (cutoff.isoformat(), at.isoformat()),
            )
        )
    if not refs:
        return
    rows = conn.execute(
        "SELECT ref,title,kind,status,meta,vault,revision,captured_at FROM documents"
        " WHERE ref IN ("
        + ",".join("?" for _ in refs)
        + ") ORDER BY captured_at DESC,ref",
        tuple(refs),
    )
    for row in rows:
        ref = row["ref"]
        if row["kind"] not in _KINDS or project and ref == project["ref"]:
            continue
        meta = json.loads(row["meta"])
        if not _eligible(row, meta, at):
            continue
        seen = ledger.get("seen", {}).get(digest(ref), {})
        if seen == "drop" or ref in later and not _due(later[ref], at):
            continue
        linked = related.get(ref)
        context = linked["ref"] if linked else ""
        evidence = {"revision": row["revision"], "context": digest(context)}
        if ref in later:
            rank, why = 6, "You asked to see this again later."
        elif (
            not _due(meta.get("updated", row["captured_at"]), cutoff)
            and row["status"] != "deferred"
        ) or (
            seen.get("revision") == row["revision"]
            and (seen == evidence or not context)
        ):
            continue
        elif row["status"] == "deferred":
            rank, why = 5, "Your chosen deferral has ended."
        elif linked:
            title = linked["title"][:90]
            if "word" in linked:
                rank, why = (
                    2,
                    f"Both titles mention {linked['word']}, including “{title}”.",
                )
            else:
                rank, why = (
                    4,
                    f"Linked to {'this project' if project else 'recent work'} on “{title}”.",
                )
        elif row["kind"] == "activity":
            rank, why = 1, "You left a place to return to at least a week ago."
        else:
            continue
        step = _next(row, meta)
        if step:
            yield rank, row, why, step, evidence, linked


def offer(service, conn, project):
    """Issue one card per rolling week, shared across clients and project scopes."""
    prefs = service.prefs
    ledger = prefs.setdefault("weekly", {})
    at = now()
    if prefs["paused"] or "at" in ledger and not _due(ledger["at"], at - WEEK):
        return None
    selected = max(
        _candidates(conn, project, ledger, at), key=lambda x: x[0], default=None
    )
    if not selected:
        return None
    _, row, why, (step, url, left), evidence, linked = selected
    context = linked["ref"] if linked else None
    key = uuid4().hex
    ref = row["ref"]
    # Persist only opaque identifiers, digests and feedback, never an excerpt.
    ledger.update(
        at=at.isoformat(),
        pending={
            "id": key,
            "ref": ref,
            "revision": row["revision"],
            "context": context,
            "context_revision": linked["revision"] if linked else None,
        },
    )
    ledger.setdefault("seen", {})[digest(ref)] = evidence
    ledger.setdefault("later", {}).pop(ref, None)
    stats = ledger.setdefault("counts", {})
    stats["shown"] = stats.get("shown", 0) + 1
    service.save_preferences(prefs)
    return {
        "suggestion_id": key,
        "ref": ref,
        "kind": row["kind"],
        "title": row["title"][:160],
        "why": why,
        "next_step": step,
        "resume_url": url,
        "chapter_remaining_seconds": left,
        "context_ref": context,
    }


def respond(service, conn, key, action):
    if action not in {"continue", "later", "drop"}:
        raise ValueError("Choose continue, later or drop")
    prefs = service.prefs
    ledger = prefs.get("weekly", {})
    card = ledger.get("pending")
    at = now()
    if (
        prefs["paused"]
        or not card
        or key != card["id"]
        or _due(ledger["at"], at - WEEK)
    ):
        raise ValueError("This weekly card is no longer available")
    ref = card["ref"]
    row = conn.execute("SELECT * FROM documents WHERE ref=?", (ref,)).fetchone()
    if not row or row["revision"] != card["revision"]:
        raise ValueError("The item changed. Check the latest note.")
    if card["context"]:
        other = conn.execute(
            "SELECT * FROM documents WHERE ref=?", (card["context"],)
        ).fetchone()
        if not other or other["revision"] != card["context_revision"]:
            raise ValueError("The weekly context changed")
    step, url, _ = _next(row, json.loads(row["meta"]))
    until = None
    if action == "drop":
        ledger["seen"][digest(ref)] = "drop"
    elif action == "later":
        until = (at + WEEK).isoformat()
        ledger["later"][ref] = until
    stats = ledger["counts"]
    stats[action] = stats.get(action, 0) + 1
    del ledger["pending"]
    service.save_preferences(prefs)
    return {
        "action": action,
        "ref": ref,
        "title": row["title"][:160],
        "until": until,
        "next_step": step if action == "continue" else None,
        "resume_url": url if action == "continue" else None,
    }


def forget(prefs, ref):
    ledger = prefs.get("weekly", {})
    ledger.get("later", {}).pop(ref, None)
    seen = ledger.get("seen", {})
    key = digest(ref)
    seen.pop(key, None)
    for source, evidence in list(seen.items()):
        if isinstance(evidence, dict) and evidence.get("context") == key:
            del seen[source]
    pending = ledger.get("pending", {})
    if ref in (pending.get("ref"), pending.get("context")):
        del ledger["pending"]
