import json
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4

from . import db, scheduler, vault_io
from .models import (
    Concept,
    Id,
    Kind,
    Mastery,
    Priority,
    Rating,
    Relevance,
    Requirement,
    Session,
    Source,
    now,
)


def neighbors(conn, key):
    rows = conn.execute(
        """SELECT from_id,to_id,kind FROM edges WHERE from_id=? OR to_id=?
                           ORDER BY kind,from_id,to_id""",
        (key, key),
    )
    result = {
        "prerequisites": [],
        "unlocks": [],
        "required_by_sources": [],
        "requires": [],
        "wikilinks": [],
        "backlinks": [],
    }
    for start, end, kind in rows:
        outgoing, incoming = {
            "prerequisite": ("prerequisites", "unlocks"),
            "requires": ("requires", "required_by_sources"),
            "wikilink": ("wikilinks", "backlinks"),
        }[kind]
        if start == key:
            result[outgoing].append(end)
        else:
            result[incoming].append(start)
    return result


class BrainService:
    def __init__(self, vault_path, db_path):
        self.root = Path(vault_path)
        self.db_path = Path(db_path)

    @contextmanager
    def _index(self, rebuild=False, warnings=None):
        with db.connect(self.db_path) as conn:
            scheduler.recover(self.root)
            skipped = db.sync(conn, self.root, rebuild)
            if warnings is not None:
                warnings.extend(skipped)
                warnings.extend(scheduler.orphan_warnings(self.root))
            yield conn

    def reindex_vault(self) -> dict:
        """Rebuild the disposable index from canonical vault files."""
        warnings = []
        with self._index(True, warnings) as conn:
            counts = {
                table: conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                for table in ("notes", "edges", "requirements", "reviews")
            }

            return {**counts, "warnings": warnings}

    def get_learner_context(self) -> dict:
        """Read learner preferences, teaching rules and the current dashboard at session start."""
        warnings = []
        with self._index(warnings=warnings) as conn:
            result = {"warnings": warnings}
            for name in ("learner", "pedagogy"):
                path = self.root / "_profile" / f"{name}.md"
                result[name] = (
                    path.read_text(encoding="utf-8-sig") if path.exists() else ""
                )
            concepts, gaps = scheduler.concepts_and_gaps(conn)
            at = now()
            result["dashboard"] = {
                "due_count": sum(
                    1
                    for c in concepts.values()
                    if c.relevance != "archive" and c.fsrs.due and c.fsrs.due <= at
                ),
                "unmet_requirements": [g.model_dump() for g in gaps],
                "weak_active_topics": sorted(
                    c.id
                    for c in concepts.values()
                    if c.relevance == "active" and c.mastery < 2
                ),
                "recent_sessions": [
                    dict(r)
                    for r in conn.execute("""SELECT id,title,body FROM notes
                    WHERE type='session' ORDER BY json_extract(frontmatter_json,'$.updated') DESC,id LIMIT 5""")
                ],
            }
            return result

    def get_study_agenda(
        self, limit: int = 5, domain: str | None = None, source_id: Id | None = None
    ) -> list[dict]:
        """Rank concepts by prerequisite readiness, FSRS urgency and active source gaps."""
        with self._index() as conn:
            return scheduler.agenda(conn, max(0, limit), domain, source_id)

    def search_vault(
        self,
        query: str,
        domain: str | None = None,
        type: Literal["concept", "source", "session"] | None = None,
        limit: int = 8,
    ) -> list[dict]:
        """Search titles, domains, gaps and Markdown for all query words."""
        terms = re.findall(r"\w+", query)
        with self._index() as conn:
            if not terms:
                return []
            rows = conn.execute(
                """SELECT n.id,n.type,n.title,n.mastery,n.fsrs_state,n.due_at,
                snippet(notes_fts,-1,'[',']','...',24) AS snippet
                FROM notes_fts JOIN notes n ON n.rowid=notes_fts.rowid
                WHERE notes_fts MATCH ? AND (? IS NULL OR n.type=?)
                AND (? IS NULL OR EXISTS (SELECT 1 FROM json_each(n.domains_json) WHERE value=?))
                ORDER BY rank,n.id LIMIT ?""",
                (
                    " AND ".join(f'"{term}"' for term in terms),
                    type,
                    type,
                    domain,
                    domain,
                    max(0, limit),
                ),
            )
            return [dict(row, neighbors=neighbors(conn, row["id"])) for row in rows]

    def read_note(self, id: Id) -> dict:
        """Return full note content, graph neighborhood and five latest reviews."""
        with self._index() as conn:
            row = conn.execute(
                "SELECT frontmatter_json,body FROM notes WHERE id=?", (id,)
            ).fetchone()
            if not row:
                raise ValueError(f"Unknown note: {id}")
            history = conn.execute(
                """SELECT path,reasoning FROM reviews WHERE concept_id=?
                                       ORDER BY timestamp DESC,review_id LIMIT 5""",
                (id,),
            )
            return {
                "frontmatter": json.loads(row[0]),
                "body": row[1],
                **neighbors(conn, id),
                "recent_reviews": [
                    dict(
                        vault_io.read_note(self.root / r["path"])[0].model_dump(
                            mode="json"
                        ),
                        reasoning=r["reasoning"],
                    )
                    for r in history
                ],
            }

    def _prepare(self, conn, model, id, **fields):
        row = conn.execute(
            "SELECT frontmatter_json FROM notes WHERE id=?", (id,)
        ).fetchone()
        data = json.loads(row[0]) if row else {}
        data.update({k: v for k, v in fields.items() if v is not None})
        return model.model_validate({**data, "id": id, "updated": now()})

    def _write(self, conn, note, body):
        row = conn.execute(
            "SELECT path,type,body FROM notes WHERE id=?", (note.id,)
        ).fetchone()
        path = self.root / (note.type + "s") / f"{note.id}.md"
        if row:
            if row["type"] != note.type:
                raise ValueError(f"ID already used by {row['type']}")
            path = self.root / row["path"]
            if body is None:
                body = row["body"]
        elif path.exists():
            raise FileExistsError(path)
        vault_io.write_note(path, note, body or "")
        db.remove(conn, path.relative_to(self.root).as_posix())
        db.index(
            conn,
            self.root,
            path.relative_to(self.root).as_posix(),
            path.stat().st_mtime_ns,
        )
        return note.model_dump(mode="json")

    def upsert_concept(
        self,
        id: Id,
        title: str,
        body: str | None = None,
        domains: list[str] | None = None,
        relevance: Relevance | None = None,
        priority: Priority | None = None,
        prerequisites: list[Id] | None = None,
        gaps: list[str] | None = None,
        strengths: list[str] | None = None,
    ) -> dict:
        """Write a concept while preserving demonstrated mastery and FSRS. Omit observations to keep them."""
        with self._index() as conn:
            note = self._prepare(
                conn,
                Concept,
                id,
                title=title,
                domains=domains,
                relevance=relevance,
                priority=priority,
                prerequisites=prerequisites,
                gaps=gaps,
                strengths=strengths,
            )
            return self._write(conn, note, body)

    def upsert_source(
        self,
        id: Id,
        kind: Kind,
        title: str,
        body: str | None = None,
        domains: list[str] | None = None,
        relevance: Relevance | None = None,
        priority: Priority | None = None,
        url: str | None = None,
        requires: list[Requirement] | None = None,
        auto_stub: bool = True,
    ) -> dict:
        """Declare required mastery and evidence. Missing concepts start at zero by default."""
        with self._index() as conn:
            source = self._prepare(
                conn,
                Source,
                id,
                kind=kind,
                title=title,
                domains=domains,
                relevance=relevance,
                priority=priority,
                url=url,
                requires=requires,
            )
            archived = set()
            missing = set()
            for req in source.requires:
                row = conn.execute(
                    "SELECT type,relevance FROM notes WHERE id=?", (req.concept,)
                ).fetchone()
                if req.concept == id or (row and row[0] != "concept"):
                    raise ValueError(f"Invalid concept: {req.concept}")
                if not row:
                    missing.add(req.concept)
                elif source.relevance == "active" and row["relevance"] == "archive":
                    archived.add(req.concept)
            result = self._write(conn, source, body)
            for key in sorted(archived):
                self._write(
                    conn, self._prepare(conn, Concept, key, relevance="active"), None
                )
            if auto_stub:
                for key in sorted(missing):
                    self._write(
                        conn,
                        Concept(
                            id=key,
                            title=key.replace("-", " ").title(),
                            domains=source.domains,
                            relevance=source.relevance,
                            priority=source.priority,
                        ),
                        "",
                    )
            return result

    def record_review(
        self,
        concept_id: Id,
        rating: Rating,
        mastery: Mastery,
        reasoning_note: str,
        review_id: Id | None = None,
        new_gaps: list[str] | None = None,
        resolved_gaps: list[str] | None = None,
        new_strengths: list[str] | None = None,
        resolved_strengths: list[str] | None = None,
    ) -> dict:
        """Grade verified recall (1 Again, 2 Hard, 3 Good, 4 Easy). Reuse review_id for retries."""
        with self._index() as conn:
            result = scheduler.record_review(
                conn,
                self.root,
                concept_id,
                rating,
                mastery,
                reasoning_note,
                review_id,
                new_gaps,
                resolved_gaps,
                new_strengths,
                resolved_strengths,
            )
            db.sync(conn, self.root)
            return result

    def log_session(self, topic: str, summary: str, concepts_touched: list[Id]) -> dict:
        """Save a timestamped learning session summary."""
        with self._index() as conn:
            note = Session(
                id=f"session-{now():%Y%m%d-%H%M%S}-{uuid4().hex[:8]}",
                title=topic,
                concepts_touched=concepts_touched,
            )
            return self._write(conn, note, summary)
