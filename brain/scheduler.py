import json
from uuid import uuid4

from fsrs import Rating, Scheduler

from . import vault_io as vault
from .models import AgendaItem, Concept, Gap, Review, now


def orphan_warnings(root):
    return [
        {
            "code": "orphaned_review",
            "path": path.name,
            "message": "Pending review quarantined. Check the journal, concept and review files before restoring.",
        }
        for path in sorted(root.glob(".brain-orphan-*.json"))
    ]


def recover(root):
    """Finish an interrupted pair of writes using the already graded snapshot."""
    pending = root / ".brain-pending.json"
    if not pending.exists():
        return
    try:
        data = json.loads(pending.read_text(encoding="utf-8"))
        review = Review.model_validate(data["review"])
        if review.fsrs is None or not isinstance(data["body"], str):
            raise ValueError("Incomplete review snapshot")
        path = (root / data["path"]).resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file():
            raise ValueError("Invalid pending concept path")
        concept, body = vault.read_note(path)
        if not isinstance(concept, Concept) or concept.id != review.concept_id:
            raise ValueError("Concept ID changed")
        record = vault.review_path(root, review)
        published = record.exists()
        if published and vault.read_note(record) != (review, data["body"]):
            raise ValueError("Conflicting review record")
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pending.rename(root / f".brain-orphan-{uuid4().hex}.json")
        return False
    if not published:
        vault.write_note(record, review, data["body"])
    if concept.fsrs != review.fsrs:
        concept.fsrs = review.fsrs
        concept.mastery = review.mastery_after
        concept.updated = review.timestamp
        concept.gaps = list(
            dict.fromkeys(
                [g for g in concept.gaps if g not in review.resolved_gaps]
                + review.new_gaps
            )
        )
        concept.strengths = list(
            dict.fromkeys(
                [s for s in concept.strengths if s not in review.resolved_strengths]
                + review.new_strengths
            )
        )
        vault.write_note(path, concept, body)
    pending.unlink()
    return True


def record_review(
    conn,
    root,
    concept_id,
    rating,
    mastery,
    reasoning_note,
    review_id,
    new_gaps,
    resolved_gaps,
    new_strengths=None,
    resolved_strengths=None,
):
    if review_id is None:
        review_id = str(uuid4())
    existing = conn.execute(
        "SELECT path,concept_id FROM reviews WHERE review_id=?", (review_id,)
    ).fetchone()
    if existing:
        if existing["concept_id"] != concept_id:
            raise ValueError(
                f"review_id {review_id} already belongs to concept {existing['concept_id']}, not {concept_id}"
            )
        return vault.read_note(root / existing["path"])[0].model_dump(mode="json")
    row = conn.execute(
        "SELECT path FROM notes WHERE id=? AND type='concept'", (concept_id,)
    ).fetchone()
    if not row:
        raise ValueError(f"Unknown concept: {concept_id}")
    concept, _ = vault.read_note(root / row["path"])
    review = Review(
        review_id=review_id,
        concept_id=concept_id,
        timestamp=now(),
        mastery_before=concept.mastery,
        mastery_after=mastery,
        rating=rating,
        new_gaps=new_gaps or [],
        resolved_gaps=resolved_gaps or [],
        new_strengths=new_strengths or [],
        resolved_strengths=resolved_strengths or [],
    )
    if vault.review_path(root, review).exists():
        raise FileExistsError("Review filename already in use")
    card, _ = Scheduler().review_card(
        vault.load_card(concept.fsrs), Rating(review.rating), review.timestamp
    )
    snapshot = vault.save_card(card, concept.fsrs, review.rating)
    result = review.model_copy(update={"fsrs": snapshot}).model_dump(mode="json")
    vault.atomic_write(
        root / ".brain-pending.json",
        json.dumps(
            {
                "review": result,
                "path": row["path"],
                "body": "## Observed Reasoning\n"
                + reasoning_note.replace("\r\n", "\n"),
            }
        ),
    )
    if not recover(root):
        raise ValueError("Unable to apply review. Pending review quarantined.")
    return result


def concepts_and_gaps(conn):
    concepts = {
        row["id"]: Concept.model_validate_json(row["frontmatter_json"])
        for row in conn.execute(
            "SELECT id,frontmatter_json FROM notes WHERE type='concept'"
        )
    }
    gaps = []
    for (
        row
    ) in conn.execute("""SELECT r.* FROM requirements r JOIN notes n ON n.id=r.source_id
                               WHERE n.relevance='active' ORDER BY source_id,concept_id,evidence"""):
        concept = concepts.get(row["concept_id"])
        gap = row["target_mastery"] - (concept.mastery if concept else 0)
        if gap > 0:
            gaps.append(
                Gap(
                    source_id=row["source_id"],
                    concept=row["concept_id"],
                    target_mastery=row["target_mastery"],
                    evidence=row["evidence"],
                    gap=gap,
                )
            )
    return concepts, gaps


def in_cycle(key, blocked):
    stack = list(blocked[key])
    visited = set()
    while stack:
        parent = stack.pop()
        if parent == key:
            return True
        if parent not in visited:
            visited.add(parent)
            stack.extend(blocked.get(parent, ()))
    return False


def agenda(conn, limit, domain, source_id):
    concepts, gaps = concepts_and_gaps(conn)
    required = {
        r[0]
        for r in conn.execute(
            "SELECT concept_id FROM requirements WHERE source_id=?", (source_id,)
        )
    }
    candidates = {
        c.id
        for c in concepts.values()
        if c.relevance != "archive"
        and (domain is None or domain in c.domains)
        and (source_id is None or c.id in required)
    }
    # Include weak prerequisites even across domains. Visit cycles only once.
    queue = list(candidates)
    blocked = {}
    unlocks = {}
    while queue:
        key = queue.pop()
        blocked[key] = []
        for parent in concepts[key].prerequisites:
            pre = concepts.get(parent)
            if pre and pre.mastery >= 2:
                continue
            blocked[key].append(parent)
            unlocks.setdefault(parent, set()).add(key)
            if pre and pre.relevance != "archive" and parent not in candidates:
                candidates.add(parent)
                queue.append(parent)
    items = []
    at = now()
    for key in candidates:
        c = concepts[key]
        due = c.fsrs.due
        reasons = [f"{c.relevance} relevance, {c.priority} priority"]
        score = {"active": 30, "interest": 20, "maintenance": 10}[c.relevance]
        score += {"high": 6, "medium": 3, "low": 0}[c.priority]
        if due and due <= at:
            score += 1000
            reasons.append(f"FSRS due {due.isoformat()}")
        if key in unlocks:
            score += 200
            reasons.append("Prerequisite for " + ", ".join(sorted(unlocks[key])))
        needs = [
            g
            for g in gaps
            if g.concept == key and (source_id is None or source_id == g.source_id)
        ]
        score += 30 * max((g.gap for g in needs), default=0)
        reasons.extend(
            f"{g.source_id} needs mastery {g.target_mastery} (gap {g.gap}): {g.evidence}"
            for g in needs
        )
        if c.gaps:
            score += min(9, 3 * len(c.gaps))
            reasons.append("Unresolved gaps: " + ", ".join(c.gaps))
        if blocked[key]:
            for parent in blocked[key]:
                if parent not in concepts:
                    reasons.append(f"Missing prerequisite: {parent}")
                elif concepts[parent].relevance == "archive":
                    reasons.append(f"Archived prerequisite: {parent}")
            if in_cycle(key, blocked):
                reasons.append(f"Prerequisite cycle involving {key}")
            score -= 2000
            reasons.append("Needs mastery 2 first: " + ", ".join(blocked[key]))
        items.append(
            AgendaItem(
                id=key,
                title=c.title,
                mastery=c.mastery,
                due=due,
                gaps=c.gaps,
                blocked_by=blocked[key],
                requirements=needs,
                reason=reasons,
                score=score,
            )
        )
    items.sort(key=lambda i: (-i.score, i.due or at, i.id))
    return [i.model_dump(mode="json") for i in items[:limit]]
