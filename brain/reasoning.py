"""Local, extractive reading of a bounded sequence of reviewed discussions.

The worker writes labels and source ranges, never a second copy of the words.
Only an explicit revision or clear change of mind supersedes earlier claims.
"""

import re

from .task_evidence import LIMITS, fingerprint

MAX_TURNS = 12
MAX_PARTS = 8
VERSION = 1

# A clause break before "now" lets a correction survive without the old belief.
_BREAK = re.compile(
    r"(?<=[.!?])\s+|\n+|[,;]\s*(?:but\s+)?(?=(?:now I|I now|I no longer|instead I|actually)\b)"
    r"|\s+but\s+(?=(?:now I|I now|I no longer|instead I)\b)",
    re.IGNORECASE,
)
_PRIOR = re.compile(
    r"\b(?:I (?:used to (?:think|believe|assume)|previously (?:thought|believed)|once (?:thought|believed)|thought|assumed|believed)|my (?:previous|old) (?:belief|view))\b",
    re.IGNORECASE,
)
_CHANGE = re.compile(
    r"\b(?:(?:now I|I now|instead I|actually I) (?:think|believe|see|realise|realize|recognise|recognize)|I (?:no longer (?:think|believe)|changed my mind|was wrong)|my (?:new|revised) (?:view|understanding))\b",
    re.IGNORECASE,
)
_SELF = re.compile(
    r"\b(?:I (?:do(?:n't| not) |still |barely |finally |now )*(?:know|understand|get (?:this|it)|feel confident|struggle)|I(?:'m| am) (?:still )?(?:confused|lost|a beginner|unsure|not sure|confident))\b",
    re.IGNORECASE,
)
_HYPOTHESIS = re.compile(
    r"^(?:what if|if|suppose|perhaps|maybe|imagine that|let's assume)\b", re.IGNORECASE
)
_ANALOGY = re.compile(
    r"\b(?:I picture|I imagine|like (?:a|an|the)|reminds me of|analogy|I compare|think of .+ as)\b",
    re.IGNORECASE,
)
_COMPARISON = re.compile(
    r",\s+like\b|\b(?:just (?:as|like)|similarly|in (?:this|that) analogy)\b",
    re.IGNORECASE,
)
_MECHANISM = re.compile(
    r"\b(?:because|therefore|which means|that means|so that|as a result|this explains why|implies)\b|,\s+so\b",
    re.IGNORECASE,
)
_NEGATION = re.compile(
    r"\b(?:not|never|cannot|can't|don't|doesn't|isn't|aren't|won't)\b"
)
_FILLER = re.compile(
    r"^(?:i (?:think|believe|now think|now believe)|now i (?:think|believe)) (?:that )?"
)
_AUX = re.compile(r"\b(?:do|does|can|will|always)\b")
_TYPES = {
    "prior_belief": "Previous belief",
    "hypothetical": "Hypothetical",
    "self_assessment": "Self-assessment",
    "analogy": "Your analogy",
    "correction": "Your correction",
    "reasoning": "Your reasoning",
    "claim": "Your statement",
    "question": "Your open question",
    "feedback": "Tutor feedback",
}
_REASONS = {
    "prior_belief": "You described an earlier view.",
    "hypothetical": "A possibility or question does not establish a belief.",
    "self_assessment": "You described your confidence or understanding.",
    "analogy": "You used a comparison. One example cannot establish a learning preference.",
    "correction": "You indicated a change of view or supplied a correction.",
    "reasoning": "You gave an explanation connecting a cause or consequence.",
    "claim": "You selected these words. Their correctness is unverified.",
    "question": "You saved this question separately.",
    "feedback": "You selected these words from the completed tutor reply.",
}
_ASSERTIONS = {"claim", "correction", "reasoning"}
_STATES = {
    "earlier",
    "hypothetical",
    "current",
    "superseded",
    "disputed",
    "open",
    "recorded",
}


def entries(data):
    return [*data.get("history", []), data]


def _ranges(text):
    start = 0
    for match in _BREAK.finditer(text):
        end = match.start()
        if text[start:end].strip():
            yield start, end
        start = match.end()
    if text[start:].strip():
        yield start, len(text)


def _classify(sentence, revision):
    value = sentence.strip().replace("’", "'")
    if _HYPOTHESIS.search(value) or value.endswith("?"):
        return "hypothetical"
    if _PRIOR.search(value):
        return "prior_belief"
    if _SELF.search(value):
        return "self_assessment"
    if revision or _CHANGE.search(value):
        return "correction"
    if _ANALOGY.search(value):
        return "analogy"
    if _MECHANISM.search(value):
        return "reasoning"
    return "claim"


def _assertion(text):
    """Only compare near-identical statements. Silence is never a correction."""
    text = _PRIOR.sub("", text, count=1).strip()
    text = _FILLER.sub("", text.casefold().replace("’", "'"))
    words = re.findall(r"\w+", _AUX.sub("", _NEGATION.sub("", text)))
    # Match "stores" to "does not store" without conflating different subjects.
    return tuple(
        word.removesuffix("s") if len(word) > 3 else word for word in words
    ), bool(_NEGATION.search(text))


def pending_explanation(text, reconsidered):
    """Conservative label for a single preview while the history is unprocessed."""
    kind = _classify(text, reconsidered)
    if kind in ("prior_belief", "hypothetical"):
        return {}
    if kind == "self_assessment":
        return {"self_assessment": text}
    if reconsidered:
        return {"learner_correction": text}
    return {"learner_explanation": text}


def _supersede(records, *, include_questions=False):
    for old in records:
        if old["status"] == "current" and old["type"] in _ASSERTIONS:
            old["status"] = "superseded"
        elif (old["type"] == "self_assessment" and old["status"] == "current") or (
            include_questions and old["status"] == "open"
        ):
            old["status"] = "earlier"


def consolidate(data, check):
    records = []
    claims = {}
    truncated = False
    turns = entries(data)
    for i, turn in enumerate(turns):
        check()
        words = turn["excerpts"]
        text = words["reasoning"]
        spans = list(_ranges(text))
        if len(spans) > MAX_PARTS:
            # Preserve the beginning and the conclusion. Don't join across a gap.
            truncated = True
            spans = spans[: MAX_PARTS // 2] + spans[-MAX_PARTS // 2 :]
        revision = bool(turn.get("corrected") or turn.get("reconsidered"))
        if turn.get("reconsidered"):
            _supersede(records, include_questions=True)
            claims.clear()
        for start, end in spans:
            sentence = text[start:end]
            kind = _classify(sentence, revision)
            if (
                kind in ("claim", "analogy")
                and _COMPARISON.search(sentence)
                and records
                and records[-1]["entry"] == i
                and records[-1]["type"] == "analogy"
                and text[records[-1]["span"][1] : start].isspace()
            ):
                # Keep the mapping of an example with the image it explains.
                records[-1]["span"][1] = end
                continue
            state = {"prior_belief": "earlier", "hypothetical": "hypothetical"}.get(
                kind, "current"
            )
            if kind == "prior_belief":
                key, negative = _assertion(sentence)
                for old in claims.pop((key, negative), []):
                    old["status"] = "earlier"
            if kind == "correction":
                if not revision:
                    # A verbal change of view need not close an open question.
                    _supersede(records)
                    claims.clear()
                revision = False
            r = {
                "entry": i,
                "field": "reasoning",
                "span": [start, end],
                "type": kind,
                "status": state,
            }
            if kind in _ASSERTIONS:
                key, negative = _assertion(sentence)
                if len(key) >= 2:
                    claims.setdefault((key, negative), []).append(r)
            records.append(r)
        for field, state in (("question", "open"), ("feedback", "recorded")):
            if field in words:
                if field == "feedback" and i + 1 < len(turns):
                    # An earlier reply says nothing about a later attempt.
                    state = "earlier"
                records.append(
                    {
                        "entry": i,
                        "field": field,
                        "span": [0, len(words[field])],
                        "type": field,
                        "status": state,
                    }
                )
    for (key, negative), group in claims.items():
        if (key, not negative) in claims:
            for record in group:
                record["status"] = "disputed"
    return {"version": VERSION, "observations": records, "partial": truncated}


def observations(row, data):
    """Dereference each label against the same approved source, including speaker."""
    result = []
    analysis = data.get("analysis")
    if not analysis or analysis.get("version") != VERSION:
        return result
    turns = entries(data)
    if len(analysis["observations"]) > (MAX_PARTS + 2) * len(turns):
        raise ValueError("Invalid analysis size")
    for record in analysis["observations"]:
        index, field = record["entry"], record["field"]
        start, end = record["span"]
        kind, state = record["type"], record["status"]
        if not (0 <= index < len(turns) and kind in _TYPES and state in _STATES):
            raise ValueError("Invalid analysis")
        turn = turns[index]
        excerpt = turn["excerpts"][field]
        expected = kind if kind in ("feedback", "question") else "reasoning"
        if field != expected or not 0 <= start < end <= len(excerpt):
            raise ValueError("Invalid evidence range")
        tutor = field == "feedback"
        event = turn["events"][int(tutor)]
        reason = _REASONS[kind]
        if state == "disputed":
            reason = "The saved statements appear to disagree. Your current view is uncertain."
        elif state == "superseded":
            reason = "A later change of view supersedes this statement."
        result.append(
            {
                "id": fingerprint(
                    [row["ref"], event["id"], event["revision"], field, start, end]
                ),
                "subject": row["ref"],
                "turn": event["id"],
                "revision": event["revision"],
                "observed": event["time"],
                "speaker": event["speaker"],
                "type": kind,
                "status": state,
                "excerpt": excerpt[start:end],
                "confidence": "uncertain"
                if state == "disputed"
                else "direct quotation",
                "reason": reason,
            }
        )
    return result


def selections(data):
    """Approved inputs remain inspectable even when the worker never starts."""
    return [
        {
            "date": turn["submitted"][:10],
            "source": turn.get("events", [{}])[0].get("source", "manual selection"),
            "corrected": bool(turn.get("corrected") or turn.get("reconsidered")),
            **turn["excerpts"],
        }
        for turn in entries(data)
    ]


def describe_selection(selection, full=True):
    label = "Your correction" if selection["corrected"] else "Your explanation"
    words = selection["reasoning"]
    lines = [
        f"{label} · {selection['date']} · {selection['source']}",
        words if full else words[:300],
    ]
    if question := selection.get("question"):
        lines.append("Your question · " + question)
    if feedback := selection.get("feedback"):
        lines.append("Tutor feedback · " + feedback)
    return "\n".join(lines)


def describe(observation):
    """Label the local interpretation separately from the learner's own words."""
    o = observation
    status = o["status"].capitalize()
    return f"{o['observed'][:10]} · {_TYPES[o['type']]} · {status}\n{o['excerpt']}\n{o['reason']}"


def _source(record):
    return {k: record[k] for k in ("id", "turn", "revision", "observed", "speaker")}


def lesson_fields(records):
    """Project complete passages within the original single-selection budget."""
    fields, sources = {}, {}
    remaining = LIMITS["reasoning"]
    conflicts = {}
    seen = set()
    for record in reversed(records):
        kind, state, text = record["type"], record["status"], record["excerpt"]
        if state == "disputed" and "conflicting_statements" not in fields:
            key, polarity = _assertion(text)
            conflicts.setdefault((key, polarity), record)
            if other := conflicts.get((key, not polarity)):
                size = len(text) + len(other["excerpt"])
                if size <= remaining:
                    fields["conflicting_statements"] = [text, other["excerpt"]]
                    sources["conflicting_statements"] = [
                        _source(record),
                        _source(other),
                    ]
                    remaining -= size
        elif state in ("current", "open", "recorded"):
            field = {
                "feedback": "tutor_feedback",
                "question": "open_question",
                "analogy": "learner_analogy",
                "self_assessment": "self_assessment",
                "correction": "learner_correction",
            }.get(kind, "learner_explanation")
            if field in seen:
                continue
            seen.add(field)
            if kind not in ("question", "feedback"):
                if len(text) > remaining:
                    continue
                remaining -= len(text)
            fields[field] = text
            sources[field] = _source(record)
    return {**fields, "sources": sources}
