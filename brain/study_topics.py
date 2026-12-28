"""Local Study Along summaries. No transcript, model or global note search.

Each group belongs to one source revision, speaker and continuous stretch of
playback. Keep independently timed sketches so a rewind can trim a group.
"""

import re

MAX_TOPICS = 160
LIVE_SPAN = 120
MAX_SPAN = 300
MAX_MARKS = 5
MAX_SUMMARIES = 3

_STOP = {
    "about",
    "after",
    "also",
    "and",
    "are",
    "because",
    "before",
    "can",
    "could",
    "course",
    "does",
    "for",
    "from",
    "have",
    "here",
    "how",
    "into",
    "just",
    "like",
    "now",
    "our",
    "please",
    "that",
    "the",
    "their",
    "then",
    "there",
    "these",
    "they",
    "this",
    "those",
    "use",
    "was",
    "what",
    "when",
    "where",
    "which",
    "will",
    "with",
    "would",
    "you",
    "your",
}
_WORD = re.compile(r"[^\W\d_][\w’-]*")
_TOKEN = re.compile(r"[+-]?\d+(?:[.,/]\d+)*%?|[^\W\d_][\w’'/-]*")
_CHANGE = re.compile(
    r"\b(?:correction|corrected|actually|instead|rather than)\b", re.IGNORECASE
)
_RELATION = re.compile(
    r"^(.{1,54}?)\s+(is|are|means|equals?|refers to|represents?|depends on|"
    r"becomes?|measures?|describes?|uses?|requires?|gives?|causes?|travels?)\s+(.+)$",
    re.IGNORECASE,
)


def clock(sec):
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02}:{s:02}"


def _terms(text):
    return {w for w in _WORD.findall(text.casefold()) if len(w) > 2 and w not in _STOP}


def sketch(text):
    """Select short phrases and measurements, never store a rolling caption."""
    # Keep one short relationship if the source states it. No invented
    # predicate, no stitching sentences together, no dropping "not" or units.
    lines = re.split(r"(?<=[.!?])\s+|\n+", text[:1500].strip())
    line = next((s for s in reversed(lines) if _CHANGE.search(s)), lines[0])
    line = re.sub(r"^(?:and |now |the |so )+", "", line.strip(), flags=re.IGNORECASE)
    change = _CHANGE.search(line)
    if found := _RELATION.match(line):
        subject, verb, obj = found.groups()
        obj = obj.rstrip(".!?")
        if len(obj) <= 68 and len(obj.split()) <= 9:
            verb = verb.lower()
            if verb in ("is", "are", "means"):
                verb = ""
            else:
                verb += " "
            return f"{subject} — {verb}{obj}"

    # Less structured speech gets a short topic label with measurements.
    words = _TOKEN.findall(line)
    parts = []
    i = 0
    while i < len(words) and len(parts) < 7:
        word = words[i]
        i += 1
        key = word.casefold()
        if key in _STOP or len(word) > 36:
            continue
        if word[0].isdigit() or word[0] in "+-":
            if (
                i < len(words)
                and not words[i][0].isdigit()
                and words[i].casefold() not in _STOP
            ):
                word += " " + words[i][:18]
                i += 1
        elif len(word) < 3 and not word.isupper() and key != "no":
            continue
        if word not in parts:
            parts.append(word)
    if change and not _CHANGE.search(" ".join(parts)):
        parts.insert(0, "Correction")
    return " · ".join(parts)[:124]


def interval(state, position):
    return next(((a, b) for a, b in state["covered"] if a <= position <= b), None)


def turn_available(state, item, at):
    """Can this discussion turn inform an answer at the given position?"""
    if not isinstance(item, dict) or state.get("type") not in ("video", "article"):
        return False  # A legacy question string has no verifiable locator.
    if item.get("revision", "") != state.get("revision", ""):
        return False
    if state["type"] == "article":
        return True
    when = item.get("at")
    if when is None:  # Older video questions stored a clock, without seconds.
        match = re.fullmatch(r"(\d+):(\d\d):(\d\d)", item.get("location", ""))
        if not match:
            return False
        h, m, s = map(int, match.groups())
        when = h * 3600 + m * 60 + s
    return when <= at


def recent_questions(state, at):
    return [q for q in state["questions"] if turn_available(state, q, at)][-2:]


def _sample(marks, limit):
    """Keep both ends and spaced observations between them."""
    if len(marks) <= limit:
        return marks
    start, end = marks[0][0], marks[-1][0]
    pick = {0, len(marks) - 1}
    for j in reversed(range(1, len(marks) - 1)):
        if _CHANGE.search(marks[j][1]):
            pick.add(j)
            break
    for i in range(1, limit - 1):
        if len(pick) == limit:
            break
        target = start + i * (end - start) / (limit - 1)
        pick.add(min(range(len(marks)), key=lambda j: abs(marks[j][0] - target)))
    return [marks[i] for i in sorted(pick)]


def _trim(state):
    topics = state["topics"]
    if len(topics) <= MAX_TOPICS:
        return
    point = state.get("return_point") or {}
    pos = point.get("at", -1)
    # Preserve the group at a deliberately kept question even on a long course.
    index = 0
    if point.get("status") == "open":
        if state["type"] == "article":
            if topics[0]["anchor"] == point.get("anchor"):
                index = 1
        elif topics[0]["marks"][0][0] <= pos <= topics[0]["marks"][-1][0] + 20:
            index = 1
    del topics[index]


def _crosses_question(state, before, after):
    point = state.get("return_point")
    return bool(
        point
        and point["status"] in ("open", "candidate")
        and before <= point["at"] < after
    )


def article(state, heading, anchor, text):
    """A heading is a section boundary. A selected passage stays transient."""
    if not state["revision"] or not (heading or anchor):
        return
    detail = sketch(text)
    if not detail:
        return
    topics = state["topics"]
    topics[:] = [t for t in topics if (t["heading"], t["anchor"]) != (heading, anchor)]
    topics.append({"heading": heading, "anchor": anchor, "summary": detail})
    _trim(state)


def video(state, at, origin, text, chapter, run_start):
    """Accept only a timed observation in the current confirmed playback run."""
    detail = sketch(text)
    if not detail or origin not in ("caption", "speech"):
        return
    topics = state["topics"]
    mark = [at, detail]
    # Replace an observation at the same instant, leaving later evidence
    # independently selectable when playback gets there again.
    i = len(topics)
    while i and topics[i - 1]["marks"][0][0] > at:
        i -= 1
    if i and topics[i - 1]["marks"][-1][0] >= at:
        old = topics.pop(i - 1)
        i -= 1
        earlier = [m for m in old["marks"] if m[0] < at]
        later = [m for m in old["marks"] if m[0] > at]
        if earlier:
            topics.insert(i, dict(old, marks=earlier))
            i += 1
        if later:
            topics.insert(i, dict(old, marks=later))
    prev = topics[i - 1] if i else None
    if prev:
        marks = prev["marks"]
        start, lead = marks[0]
        end, last = marks[-1]
        if (
            start >= run_start
            and prev["origin"] == origin
            and prev["chapter"] == chapter
            and at - start <= LIVE_SPAN
            and at - end <= 20
            and not _crosses_question(state, end, at)
            and (at - start < 15 or _terms(detail) & _terms(lead + " " + last))
        ):
            prev["marks"] = _sample([*marks, mark], 3)
            _trim(state)
            return
    topics.insert(i, {"origin": origin, "chapter": chapter, "marks": [mark]})
    while len(topics) > MAX_TOPICS:
        _trim(state)


def consolidate(state, check):
    """Coalesce adjacent related pieces only within a played interval."""
    result = []
    for group in state["topics"]:
        check()
        marks = group["marks"]
        start, lead = marks[0]
        span = interval(state, start)
        if not span or marks[-1][0] > span[1]:
            continue
        if result:
            prev = result[-1]
            last = prev["marks"]
            if (
                prev["origin"] == group["origin"]
                and prev["chapter"] == group["chapter"]
                and span[0] <= last[0][0]
                and 0 <= start - last[-1][0] <= 20
                and marks[-1][0] - last[0][0] <= MAX_SPAN
                and not _crosses_question(state, last[-1][0], start)
                and _terms(last[-1][1]) & _terms(lead)
            ):
                prev["marks"] = _sample(last + marks, MAX_MARKS)
                continue
        result.append(dict(group))
    return result


def _card(group, at):
    if "heading" in group:
        return {
            "speaker": "article",
            "location": group["heading"] or group["anchor"],
            "anchor": group["anchor"],
            "summary": group["summary"],
        }
    marks = [m for m in group["marks"] if m[0] <= at]
    if not marks:
        return None
    start = marks[0][0]
    end = marks[-1][0]
    # A correction takes priority over an earlier example in the same segment.
    details = []
    for _, detail in marks:
        if _CHANGE.search(detail):
            details.clear()
        if detail not in details:
            details.append(detail)
    return {
        "speaker": "course captions"
        if group["origin"] == "caption"
        else "course audio (transcribed)",
        "location": clock(start) if start == end else f"{clock(start)}–{clock(end)}",
        "summary": " → ".join(details[-2:]),
        "at": start,
        "through": end,
    }


def retrieve(state, at, question=""):
    """Match the current section first and earlier evidence only by relevance."""
    groups = state.get("topics", [])
    if not groups or state.get("type") not in ("video", "article"):
        return []  # Older position-only checkpoints have no timed evidence.
    if state["type"] == "article":
        if not state.get("revision"):
            return []
        for g in reversed(groups):
            if (g["heading"], g["anchor"]) == (
                state.get("heading"),
                state.get("anchor"),
            ):
                return [_card(g, at)]
        return []
    span = interval(state, at)
    if not span:
        return []
    terms = _terms(question)
    ranked = []
    chapter = state.get("chapter")
    current = None
    for group in reversed(groups):
        start, end = group["marks"][0][0], group["marks"][-1][0]
        if start > at or start < span[0] or end > span[1]:
            continue
        card = _card(group, at)
        nearby = at - end <= 20
        if chapter and chapter["start"] <= at < chapter["end"]:
            nearby = nearby and start >= chapter["start"]
        if nearby and current is None:
            current = card
            if not terms:
                break
            continue
        overlap = len(terms & _terms(card["summary"]))
        if overlap:
            ranked.append((overlap, card))
    ranked.sort(key=lambda hit: hit[0], reverse=True)
    cards = [current] if current else []
    cards.extend(card for _, card in ranked[: MAX_SUMMARIES - len(cards)])
    return cards


def block(state):
    """Render a bounded, readable part of the checkpoint, separate from discussion."""
    rows = []
    for group in state.get("topics", [])[-12:]:
        card = _card(group, float("inf"))
        rows.append(f"- {card['location']} · {card['speaker']} — {card['summary']}")
    return "## Lesson topics (local summaries)\n" + "\n".join(rows) if rows else ""
