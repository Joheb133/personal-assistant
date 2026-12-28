"""Disposable library catalogue. Only managed memory files are writable."""

import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, SimpleQueue

import yaml
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from . import retrieval
from .vault_io import atomic_write

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents(
 ref TEXT PRIMARY KEY, title TEXT, body TEXT, kind TEXT, vault TEXT,
 status TEXT, captured_at TEXT, meta TEXT, revision TEXT, path TEXT UNIQUE,
 stamp INTEGER, size INTEGER);
CREATE INDEX IF NOT EXISTS by_kind ON documents(kind, captured_at);
CREATE INDEX IF NOT EXISTS by_time ON documents(captured_at);
CREATE TABLE IF NOT EXISTS links(src TEXT,dst TEXT,PRIMARY KEY(src,dst));
CREATE INDEX IF NOT EXISTS incoming_link ON links(dst);
CREATE TABLE IF NOT EXISTS evidence(src TEXT,dst TEXT,revision TEXT,PRIMARY KEY(src,dst));
CREATE INDEX IF NOT EXISTS incoming_evidence ON evidence(dst);
CREATE TABLE IF NOT EXISTS content_versions(ref TEXT PRIMARY KEY, version TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
"""
HEADER = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|\Z)", re.MULTILINE | re.DOTALL)
ID = re.compile(r"[a-f0-9]{32}")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def write_markdown(path, meta, body, exclusive=False):
    header = yaml.safe_dump(meta, allow_unicode=True, sort_keys=False)
    atomic_write(path, f"---\n{header}---\n{body}", exclusive=exclusive)


def inside(root, path):
    if not path.resolve().is_relative_to(root):
        raise ValueError("Outside configured vault")
    return path


class Changes(FileSystemEventHandler):
    def __init__(self):
        self.events = SimpleQueue()

    def on_any_event(self, event):
        if event.event_type in ("deleted", "created", "modified", "moved"):
            if event.is_directory:
                if event.event_type != "modified":
                    self.events.put(None)
            else:
                for path in (event.src_path, event.dest_path):
                    if path and path.lower().endswith(".md"):
                        self.events.put(Path(path))


class Library:
    def __init__(self, root, db_path, legacy=None, *, watch=False):
        self.root = Path(root).resolve()
        self.db_path = Path(db_path).resolve()
        self.catalog = self.db_path.with_name(self.db_path.name + ".memory")
        self.roots = {"personal": self.root / "memories"}
        if legacy is None:
            config = self.db_path.with_name(self.db_path.name + ".legacy.json")
            value = os.getenv("AI_TEACHER_LEGACY_VAULTS")
            if value is not None:
                legacy = json.loads(value)
            elif config.exists():
                legacy = json.loads(config.read_text(encoding="utf-8-sig"))
        for name, folder in (legacy or {}).items():
            path = Path(folder).resolve()
            if (
                not re.fullmatch(r"[a-z][a-z0-9_-]*", name)
                or name in self.roots
                or name == "concept"
            ):
                raise ValueError("Invalid or duplicate legacy alias")
            if (
                not path.is_dir()
                or path.is_relative_to(self.root)
                or self.root.is_relative_to(path)
                or self.db_path.is_relative_to(path)
                or any(
                    base.is_relative_to(path) or path.is_relative_to(base)
                    for base in self.roots.values()
                )
            ):
                raise ValueError(
                    "Legacy roots must exist and be separate from writable data"
                )
            self.roots[name] = path
        self.lock = threading.RLock()
        self.watch = watch
        self.observer = None
        self.changes = Changes()
        self.last_scan = None
        self.warnings = []

    def close(self):
        if self.observer:
            self.observer.stop()
            self.observer.join()
            self.observer = None

    @property
    def controls(self):
        return inside(self.root, self.root / "_assistant" / "preferences.md")

    def preferences(self):
        if self.controls.exists():
            return json.loads(self.controls.read_text(encoding="utf-8"))
        return {"excluded": [], "feedback": {}, "paused": False}

    def save_preferences(self, prefs):
        atomic_write(self.controls, json.dumps(prefs, indent=2, sort_keys=True))

    def _observe(self):
        if self.watch and not self.observer:
            folder = inside(self.root, self.roots["personal"])
            folder.mkdir(parents=True, exist_ok=True)
            watcher = Observer()
            for root in self.roots.values():
                watcher.schedule(self.changes, str(root), recursive=True)
            watcher.start()
            self.observer = watcher

    @contextmanager
    def transaction(self, rebuild=False):
        with self.lock:
            self.catalog.parent.mkdir(parents=True, exist_ok=True)
            with closing(sqlite3.connect(self.catalog, timeout=60)) as conn, conn:
                conn.row_factory = sqlite3.Row
                conn.executescript(SCHEMA)
                conn.execute("BEGIN IMMEDIATE")
                retrieval.init(conn)
                self._observe()
                self.prefs = self.preferences()
                config = digest(json.dumps([str(self.roots), self.prefs["excluded"]]))
                previous = conn.execute(
                    "SELECT value FROM settings WHERE key='roots'"
                ).fetchone()
                if rebuild or not previous or previous[0] != config:
                    retrieval.clear(conn)
                    for table in ("documents", "links", "evidence", "content_versions"):
                        conn.execute("DELETE FROM " + table)
                    conn.execute(
                        "INSERT OR REPLACE INTO settings VALUES('roots',?)", (config,)
                    )
                    self.last_scan = None
                try:
                    self._sync(conn)
                    yield conn
                except BaseException:
                    self.last_scan = None
                    raise

    def _sync(self, conn):
        changed = set()
        full = (
            not self.observer
            or self.last_scan is None
            or time.monotonic() - self.last_scan > 300
        )
        while True:
            try:
                event = self.changes.events.get_nowait()
            except Empty:
                break
            if event is None:
                full = True
            else:
                changed.add(event)
        if full:
            self.warnings = []
            existing = {
                Path(p): (stamp, size)
                for p, stamp, size in conn.execute(
                    "SELECT path,stamp,size FROM documents"
                )
            }
            for base in self.roots.values():
                for path in base.rglob("*.md"):
                    if any(
                        part.startswith(".") for part in path.relative_to(base).parts
                    ):
                        continue
                    try:
                        stat = path.stat()
                    except FileNotFoundError:
                        continue
                    if existing.pop(path, None) != (stat.st_mtime_ns, stat.st_size):
                        changed.add(path)
            changed.update(existing)
            self.last_scan = time.monotonic()
        if changed:
            for path in sorted(changed):
                self.refresh(conn, path)
            self.invalidate(conn)

    def invalidate(self, conn, *, erase=False):
        # Resolve dependencies after the whole import, regardless of filesystem order.
        while True:
            stale = conn.execute("""SELECT DISTINCT e.src,
                s.vault='personal' AND s.kind='suggestion'
                    AND json_extract(s.meta,'$.origin')='assistant'
                    AND json_type(s.meta,'$.experiment_id')='text' AS experiment
                FROM evidence e JOIN documents s ON s.ref=e.src LEFT JOIN documents d
                ON d.ref=e.dst LEFT JOIN content_versions v ON v.ref=e.dst
                WHERE d.ref IS NULL OR (e.revision<>d.revision AND e.revision IS NOT v.version)""").fetchall()
            if not stale:
                return
            for row in stale:
                # A generated experiment has a stable filename per pair. Its
                # obsolete file must not block creation after an activity edit.
                self.drop(conn, row[0], erase=erase or bool(row["experiment"]))

    def drop(self, conn, ref, erase=False):
        row = conn.execute(
            "SELECT vault,path,revision FROM documents WHERE ref=?", (ref,)
        ).fetchone()
        if not row:
            return
        if erase and row["vault"] == "personal":
            path = self.managed_path(ref, Path(row["path"]))
            if (
                path.exists()
                and digest(path.read_text(encoding="utf-8-sig")) != row["revision"]
            ):
                raise ValueError("File was edited externally. Refresh before deleting.")
            path.unlink(missing_ok=True)
        retrieval.remove(conn, ref)
        conn.execute("DELETE FROM documents WHERE ref=?", (ref,))
        conn.execute("DELETE FROM links WHERE src=?", (ref,))
        conn.execute("DELETE FROM evidence WHERE src=?", (ref,))
        conn.execute("DELETE FROM content_versions WHERE ref=?", (ref,))

    def managed_path(self, ref, path):
        key = ref.removeprefix("personal:")
        if (
            not ID.fullmatch(key)
            or path.stem != key
            or not path.is_relative_to(self.roots["personal"])
        ):
            raise ValueError("Not a managed memory")
        return inside(self.root, path)

    @staticmethod
    def managed_parts(path, text):
        """Parse the same verified Markdown for indexing and selected reads."""
        match = HEADER.match(text)
        meta = yaml.safe_load(match[1]) if match else None
        if not isinstance(meta, dict) or meta.get("id") != path.stem:
            raise ValueError("Invalid memory header")
        return meta, text[match.end() :]

    def refresh(self, conn, path):
        old = conn.execute(
            "SELECT ref FROM documents WHERE path=?", (str(path),)
        ).fetchone()
        if not path.is_file() or path.is_symlink():
            if old:
                self.drop(conn, old[0])
            return
        for alias, base in self.roots.items():
            if path.is_relative_to(base):
                break
        else:
            return
        relative = path.relative_to(base)
        if any(part.startswith(".") for part in relative.parts):
            return
        personal = alias == "personal"
        ref = alias + ":" + (path.stem if personal else relative.as_posix())
        if digest(ref) in self.prefs["excluded"]:
            if old:
                self.drop(conn, old[0])
            return
        try:
            inside(base, path)
            if personal:
                self.managed_path(ref, path)
            stat = path.stat()
            text = path.read_text(encoding="utf-8-sig")
            meta, body = self.managed_parts(path, text) if personal else ({}, text)
            # Legacy YAML is untrusted content, never a source of write permissions.
            title = str(meta.get("title") or path.stem)
            captured = str(
                meta.get("captured_at")
                or datetime.fromtimestamp(stat.st_mtime, UTC).isoformat()
            )
            edges = meta.get("links", [])
            evidence = meta.get("evidence", {})
            if (
                not isinstance(edges, list)
                or not isinstance(evidence, dict)
                or not all(
                    isinstance(s, str) for s in [*edges, *evidence, *evidence.values()]
                )
            ):
                raise ValueError("Invalid links")
            encoded = json.dumps(meta, default=str)
        except (ValueError, TypeError, yaml.YAMLError, OSError, RecursionError):
            if old:
                self.drop(conn, old[0])
            if len(self.warnings) < 20:
                self.warnings.append({"unreadable": ref})
            return
        # A move may report its new path before removal of the old one.
        conn.execute("DELETE FROM links WHERE src=?", (ref,))
        conn.execute("DELETE FROM evidence WHERE src=?", (ref,))
        conn.execute(
            """INSERT INTO documents VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(ref) DO UPDATE SET title=excluded.title,body=excluded.body,
            kind=excluded.kind,status=excluded.status,captured_at=excluded.captured_at,
            meta=excluded.meta,revision=excluded.revision,path=excluded.path,
            stamp=excluded.stamp,size=excluded.size""",
            (
                ref,
                title,
                body,
                str(meta.get("kind", "legacy")),
                alias,
                str(meta.get("status", "saved")),
                captured,
                encoded,
                digest(text),
                str(path),
                stat.st_mtime_ns,
                stat.st_size,
            ),
        )
        conn.executemany(
            "INSERT OR IGNORE INTO links VALUES(?,?)",
            [(ref, x) for x in set(edges) | set(evidence)],
        )
        conn.executemany(
            "INSERT INTO evidence VALUES(?,?,?)",
            [(ref, x, v) for x, v in evidence.items()],
        )
        # Links and scheduling metadata can change without altering evidence.
        version = digest(
            json.dumps(
                [title, body, meta.get("motivation"), meta.get("locator")], default=str
            )
        )
        conn.execute(
            "INSERT OR REPLACE INTO content_versions VALUES(?,?)", (ref, version)
        )
        retrieval.upsert(conn, ref, title, body)
