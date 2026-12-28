import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .models import Concept, Review, Source
from .vault_io import read_note, wikilinks

SCHEMA = """
CREATE TABLE IF NOT EXISTS notes(
 id TEXT PRIMARY KEY, path TEXT UNIQUE, type TEXT, kind TEXT, title TEXT,
 domains_json TEXT, relevance TEXT, priority TEXT, mastery INTEGER,
 fsrs_state TEXT, due_at TEXT, stability REAL, difficulty REAL,
 body TEXT, frontmatter_json TEXT, mtime INTEGER);
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(title, domains, gaps, body);
CREATE TABLE IF NOT EXISTS edges(from_id TEXT, to_id TEXT, kind TEXT,
 PRIMARY KEY(from_id,to_id,kind));
CREATE INDEX IF NOT EXISTS incoming ON edges(to_id);
CREATE TABLE IF NOT EXISTS requirements(source_id TEXT, concept_id TEXT,
 target_mastery INTEGER, evidence TEXT);
CREATE TABLE IF NOT EXISTS reviews(review_id TEXT PRIMARY KEY, concept_id TEXT,
 timestamp TEXT, rating INTEGER, mastery_before INTEGER, mastery_after INTEGER,
 reasoning TEXT, path TEXT UNIQUE, mtime INTEGER);
CREATE INDEX IF NOT EXISTS history ON reviews(concept_id,timestamp);
"""


@contextmanager
def connect(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA)
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
    finally:
        conn.close()


def remove(conn, path):
    row = conn.execute("SELECT id,rowid FROM notes WHERE path=?", (path,)).fetchone()
    if row:
        conn.execute("DELETE FROM notes_fts WHERE rowid=?", (row["rowid"],))
        conn.execute("DELETE FROM edges WHERE from_id=?", (row["id"],))
        conn.execute("DELETE FROM requirements WHERE source_id=?", (row["id"],))
        conn.execute("DELETE FROM notes WHERE path=?", (path,))
    else:
        conn.execute("DELETE FROM reviews WHERE path=?", (path,))


def index(conn, root, path, mtime):
    note, body = read_note(root / path)
    data = note.model_dump(mode="json")
    if isinstance(note, Review):
        conn.execute(
            "INSERT INTO reviews VALUES(?,?,?,?,?,?,?,?,?)",
            (
                note.review_id,
                note.concept_id,
                data["timestamp"],
                note.rating,
                note.mastery_before,
                note.mastery_after,
                body.removeprefix("## Observed Reasoning\n").strip(),
                path,
                mtime,
            ),
        )
        return
    card = data["fsrs"] if isinstance(note, Concept) else {}
    rowid = conn.execute(
        "INSERT INTO notes VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            note.id,
            path,
            note.type,
            note.kind if isinstance(note, Source) else None,
            note.title,
            json.dumps(note.domains),
            note.relevance,
            note.priority,
            note.mastery if isinstance(note, Concept) else None,
            card.get("state"),
            card.get("due"),
            card.get("stability"),
            card.get("difficulty"),
            body,
            note.model_dump_json(),
            mtime,
        ),
    ).lastrowid
    conn.execute(
        "INSERT INTO notes_fts(rowid,title,domains,gaps,body) VALUES(?,?,?,?,?)",
        (
            rowid,
            note.title,
            " ".join(note.domains),
            " ".join(note.gaps) if isinstance(note, Concept) else "",
            body,
        ),
    )
    links = [(target, "wikilink") for target in wikilinks(body)]
    if isinstance(note, Concept):
        links.extend((target, "prerequisite") for target in note.prerequisites)
    if isinstance(note, Source):
        for req in note.requires:
            links.append((req.concept, "requires"))
            conn.execute(
                "INSERT INTO requirements VALUES(?,?,?,?)",
                (note.id, req.concept, req.target_mastery, req.evidence),
            )
    conn.executemany(
        "INSERT OR IGNORE INTO edges VALUES(?,?,?)",
        [(note.id, target, kind) for target, kind in links],
    )


def sync(conn, root, rebuild=False):
    if rebuild:
        for table in ("notes_fts", "notes", "edges", "requirements", "reviews"):
            conn.execute(f"DELETE FROM {table}")
    known = dict(
        conn.execute(
            "SELECT path,mtime FROM notes UNION ALL SELECT path,mtime FROM reviews"
        )
    )
    current = {
        p.relative_to(root).as_posix(): p.stat().st_mtime_ns
        for folder in ("concepts", "sources", "sessions", "reviews")
        for p in (root / folder).rglob("*.md")
    }
    for path, stamp in known.items():
        if current.get(path) != stamp:
            remove(conn, path)
    warnings = []
    for path, stamp in sorted(current.items()):
        if known.get(path) != stamp:
            conn.execute("SAVEPOINT note")
            try:
                index(conn, root, path, stamp)
            except (ValueError, sqlite3.IntegrityError, FileNotFoundError) as exc:
                conn.execute("ROLLBACK TO note")
                warnings.append(
                    {"code": "invalid_note", "path": path, "message": str(exc)}
                )
            finally:
                conn.execute("RELEASE note")
    return warnings
