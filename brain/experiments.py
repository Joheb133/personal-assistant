"""A single, evidence-backed creative proposal. No model calls or background actions."""

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import retrieval
from .library import digest
from .models import now

_LEARNING = (
    "interest",
    "resource",
    "question",
    "discussion",
    "quote",
    "media",
    "activity",
    "note",
    "idea",
)
_WORK = ("project", "idea", "problem", "legacy")
_MEDIA = {
    "game": "game|puzzle|gameplay|player|multiplayer|boardgame",
    "video": "video|youtube|documentary|film|shorts",
    "world": "worldbuilding|world building|fiction|novel|stories|story|kingdom",
    "app": "app|application|software|tool|plugin|dashboard|website|tracker",
}
# An explicit link or a distinctive shared subject also works for topics
# outside this small set of complementary concepts and creative formats.
_BRIDGES = (
    (
        r"searle|chinese room|symbol grounding",
        "game",
        "A rulebook can turn the question of understanding into a two-player puzzle.",
        (
            "Spend 3 minutes drawing four unfamiliar symbols and a rulebook for answering them. "
            "For 5 minutes, one player uses the rulebook while the other probes whether they understand the symbols. "
            "Use 2 minutes to invent one question the rules cannot cover."
        ),
        "What result would actually change your view?",
    ),
    (
        r"backpropagation|back propagation|chain rule|gradient descent",
        "game",
        "A chain of moves gives the player a way to trace how a change affects the final score.",
        (
            "Spend 3 minutes drawing three moves that each scale a score. For 5 minutes, change the first move and predict "
            "the final difference by working backwards. Use 2 minutes to check the prediction with a forward playthrough."
        ),
        "Where did your prediction diverge from the score?",
    ),
    (
        r"spaced repetition|retrieval practice|forgetting curve|active recall",
        "app",
        "A recall prompt could change when the app shows an answer.",
        (
            "Spend 3 minutes picking a real item and drawing a reveal screen. Take 5 minutes to draw a second version "
            "that asks for a prediction first. Use 2 minutes to try both paths and count the extra steps."
        ),
        "Which extra step would earn its place in the app?",
    ),
    (
        r"rain shadow|prevailing winds|tectonics|water cycle|climate",
        "world",
        "A physical constraint could explain where people settle.",
        (
            "Spend 3 minutes sketching two towns separated by a mountain. Take 5 minutes to trace the available water "
            "and one trade route. Use 2 minutes to move the mountain and check which settlement would have to change."
        ),
        "Which custom would disappear if the constraint changed?",
    ),
    (
        r"identity|migration|homecoming|nostalgia|personal growth",
        "video",
        "Revisiting one place can show a change of perspective on camera.",
        (
            "Spend 3 minutes choosing one location. Take 5 minutes to storyboard the same shot twice, once from your "
            "earlier perspective and once from today's. Use 2 minutes to remove the narration and compare the shots."
        ),
        "What visible detail carries the change without explanation?",
    ),
)
_FORMATS = {
    "game": "sketch one rule and play a turn with and without it",
    "app": "sketch the same screen with two different defaults and count the steps",
    "video": "storyboard two openings and predict the question each leaves the viewer with",
    "world": "write two versions of one scene with different consequences for the same choice",
}
_FILLER = {
    "about",
    "actually",
    "after",
    "again",
    "also",
    "another",
    "assistant",
    "before",
    "better",
    "build",
    "building",
    "change",
    "compare",
    "conversation",
    "could",
    "create",
    "creating",
    "different",
    "discuss",
    "explore",
    "first",
    "from",
    "have",
    "help",
    "idea",
    "ideas",
    "interesting",
    "into",
    "just",
    "know",
    "learn",
    "learning",
    "like",
    "make",
    "making",
    "maybe",
    "more",
    "need",
    "next",
    "notes",
    "other",
    "personal",
    "project",
    "projects",
    "prototype",
    "prototypes",
    "question",
    "really",
    "related",
    "should",
    "some",
    "something",
    "start",
    "talk",
    "test",
    "that",
    "their",
    "there",
    "these",
    "think",
    "this",
    "through",
    "together",
    "using",
    "want",
    "wanted",
    "what",
    "when",
    "where",
    "which",
    "with",
    "would",
    "work",
    "working",
    "your",
}


def _words(text):
    return set(re.findall(r"[^\W\d_]{4,}", text.casefold())) - _FILLER


def _matches(pattern, text):
    return re.search(r"\b(?:" + pattern + r")s?\b", text, re.IGNORECASE)


def _active(status, meta):
    if status == "deferred":
        until = meta.get("until")
        try:
            return bool(until and datetime.fromisoformat(until) <= now())
        except (TypeError, ValueError):
            return False
    return status != "archived"


@dataclass
class Source:
    ref: str
    kind: str
    title: str
    excerpt: str
    revision: str
    links: set
    words: set
    medium: str | None

    def evidence(self):
        return {
            "ref": self.ref,
            "kind": self.kind,
            "title": self.title,
            "excerpt": self.excerpt,
        }

    @classmethod
    def read(cls, row):
        meta = json.loads(row["meta"])
        if (
            str(meta.get("origin")).casefold() == "assistant"
            or meta.get("evidence")
            or not _active(row["status"], meta)
        ):
            return None
        # The rendered activity mixes learner and assistant turns. Only use
        # durable source labels and learner words, never the transient buffer.
        if row["kind"] == "activity":
            activity = meta.get("activity", {})
            point = activity.get("return_point") or {}
            parts = [activity.get("heading", "")]
            if (
                not point.get("unverified")
                and point.get("status") in {"open", "candidate"}
                and (
                    not point.get("revision")
                    or point["revision"] == activity.get("revision")
                )
            ):
                parts.append(point["question"])
            for q in reversed(activity.get("questions", [])[-2:]):
                if q["question"] not in parts:
                    parts.append(q["question"])
        else:
            parts = [row["body"], meta.get("motivation")]
        title = " ".join(row["title"].split())[:120]
        excerpt = " ".join(" ".join(str(p) for p in parts if p).split())[:280] or title
        text = title + " " + excerpt
        medium = next((k for k, p in _MEDIA.items() if _matches(p, text)), None)
        return cls(
            row["ref"],
            row["kind"],
            title,
            excerpt,
            row["revision"],
            set(meta.get("links", [])),
            _words(text),
            medium,
        )


def _read(conn, refs):
    if not refs:
        return []
    rows = conn.execute(
        "SELECT ref,title,substr(body,1,1000) AS body,meta,status,kind,revision FROM documents WHERE ref IN ("
        + ",".join("?" for _ in refs)
        + ") ORDER BY captured_at DESC,ref",
        tuple(refs),
    )
    return [
        s
        for row in rows
        if row["kind"] in _LEARNING + _WORK and (s := Source.read(row))
    ]


def _sources(conn, context, ref):
    """Include older candidates using the same offline index as ordinary recall."""
    refs = set()
    if ref:
        refs.add(ref)
        refs.update(
            r[0]
            for r in conn.execute(
                """SELECT src FROM links WHERE dst=?
                    UNION SELECT dst FROM links WHERE src=? LIMIT 32""",
                (ref, ref),
            )
        )
    truncated = False
    for kinds in (_LEARNING, _WORK):
        rows = conn.execute(
            "SELECT ref FROM documents WHERE status!='archived' AND kind IN ("
            + ",".join("?" for _ in kinds)
            + ") ORDER BY captured_at DESC,ref LIMIT 33",
            kinds,
        ).fetchall()
        truncated |= len(rows) > 32
        refs.update(r[0] for r in rows[:32])
    sources = _read(conn, refs)
    if truncated:
        anchor = next((s for s in sources if s.ref == ref or not ref), None)
        query = context or (anchor.title + " " + anchor.excerpt if anchor else "")
        # A lesson about Searle does not have to contain the word "game".
        for pattern, medium, *_ in _BRIDGES:
            if _matches(pattern, query):
                query += " " + _MEDIA[medium].replace("|", " ")
            elif anchor and anchor.medium == medium:
                query += " " + pattern.replace("|", " ")
        if query:
            hits = retrieval.search(conn, query, limit=32)["results"]
            sources.extend(_read(conn, {item["ref"] for item in hits} - refs))
    return sources


def _plan(learning, work):
    linked = learning.ref in work.links or work.ref in learning.links
    shared = learning.words & work.words
    for pattern, medium, why, steps, question in _BRIDGES:
        if work.medium == medium and _matches(
            pattern, learning.title + " " + learning.excerpt
        ):
            return 8 + int(linked), why, steps, question, (pattern, medium)
    if linked:
        why = "The two notes are directly linked."
    else:
        subjects = sorted(
            (w for w in shared if not any(_matches(p, w) for p in _MEDIA.values())),
            key=lambda w: (-len(w), w),
        )
        if not subjects or (len(subjects) == 1 and len(subjects[0]) < 8):
            return None
        why = "Both notes mention " + " and ".join(subjects[:2]) + "."
    action = _FORMATS.get(
        work.medium,
        "draw two versions of the smallest useful change and try each on one example",
    )
    steps = f"Spend 2 minutes choosing a constraint from “{learning.title[:70]}”. Take 6 minutes to {action}. Use 2 minutes to record which version better fits the constraint."
    return (
        6 if linked else 3,
        why,
        steps,
        "Which observation would make you choose the other version?",
        None,
    )


def _available(prefs, key, proactive):
    feedback = prefs["feedback"].get(digest(key))
    if feedback and (
        feedback["action"] != "snoozed"
        or datetime.fromisoformat(feedback["until"]) > now()
    ):
        return False
    return not proactive or not any(
        item["id"] == key
        and datetime.fromisoformat(item["at"]) > now() - timedelta(days=1)
        for item in prefs.get("shown", [])
    )


def current(service, offer):
    """Recheck a displayed card against both notes and cross-client feedback."""
    key = offer["suggestion_id"]
    with service.transaction() as conn:
        prefs = service.prefs
        if (
            prefs["paused"]
            or digest(offer["ref"]) in prefs["excluded"]
            or not _available(prefs, key, False)
        ):
            return False
        row = conn.execute(
            "SELECT status,meta,body FROM documents WHERE ref=?", (offer["ref"],)
        ).fetchone()
        if row:
            meta = json.loads(row["meta"])
            if (
                not _active(row["status"], meta)
                or meta.get("experiment_id") != key
                or row["body"] != offer["experiment"]
            ):
                return False
        # A progress-only checkpoint can invalidate a derived note on disk.
        # Never pass stale excerpts or substitute another pair to recover it.
        refs = [s["ref"] for s in offer["sources"]]
        sources = {s.ref: s for s in _read(conn, refs)}
        if (
            len(sources) != 2
            or [sources[r].evidence() for r in refs] != offer["sources"]
        ):
            return False
        plan = _plan(*(sources[r] for r in refs))
        return bool(
            plan
            and plan[1] == offer["why"]
            and f"{plan[2]}\n\n{plan[3]}" == offer["experiment"]
        )


def suggest(
    service, context: str = "", ref: str | None = None, *, proactive: bool = False
) -> dict | None:
    """Find one relevant experiment. Use proactive=True for unsolicited appearances."""
    context = context.strip()[:1000]
    terms = _words(context)
    if context and not terms:
        return None
    with service.transaction() as conn:
        if service.prefs["paused"]:
            return None
        sources = _sources(conn, context, ref)
        candidates = []
        for a in sources:
            if a.kind not in _LEARNING:
                continue
            for b in sources:
                if (
                    b.kind not in _WORK
                    or a.ref == b.ref
                    or (ref and ref not in (a.ref, b.ref))
                ):
                    continue
                if b.kind == "legacy" and not b.medium:
                    continue
                match = terms & (a.words | b.words)
                if context and not match:
                    continue
                plan = _plan(a, b)
                if plan:
                    candidates.append((plan[0] + len(match), a, b, plan))
        for _, a, b, plan in sorted(candidates, key=lambda item: item[0], reverse=True):
            # Feedback follows the proposed exercise across alternate sources.
            # A bespoke exercise belongs to the pair regardless of edits.
            _, why, steps, question, theme = plan
            pair = sorted([a.ref, b.ref])
            key = digest(json.dumps(["experiment", theme or pair]))
            if not _available(service.prefs, key, proactive):
                continue
            retry = "experiment:" + digest(json.dumps(pair))
            proposed = "personal:" + digest("capture:" + retry)[:32]
            if digest(proposed) in service.prefs["excluded"]:
                continue
            title = f"10-minute experiment · {a.title[:48]} × {b.title[:48]}"
            body = f"{steps}\n\n{question}"
            suggestion = service._create(
                conn,
                body,
                "suggestion",
                title,
                "assistant",
                retry,
                [a.ref, b.ref],
                {a.ref: a.revision, b.ref: b.revision},
                experiment_id=key,
                why=why,
                follow_up=question,
                minutes=10,
            )
            saved = conn.execute(
                "SELECT * FROM documents WHERE ref=?", (suggestion["ref"],)
            ).fetchone()
            meta = json.loads(saved["meta"])
            if meta.get("experiment_id") != key or not _active(saved["status"], meta):
                continue
            shown = service.prefs.setdefault("shown", [])
            shown.append({"id": key, "at": now().isoformat(), "reason": "experiment"})
            service.prefs["shown"] = shown[-100:]
            service.save_preferences(service.prefs)
            return {
                "suggestion_id": key,
                "ref": saved["ref"],
                "title": saved["title"],
                "experiment": saved["body"],
                "why": meta["why"],
                "follow_up": meta["follow_up"],
                "minutes": 10,
                "sources": [a.evidence(), b.evidence()],
            }
    return None
