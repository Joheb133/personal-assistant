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
from uuid import uuid4

import yaml
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from . import retrieval, worker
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

    def memory_state(self):
        """A cheap per-vault check, including when another client withdrew evidence."""
        prefs = self.preferences()
        return bool(prefs.get("observations_paused")), prefs.get("memory_epoch", "")

    def retire_evidence(self, ref, data):
        from . import lesson

        # Exact versions protect rebuilds. The event also blocks a stale
        # selection retry with a different crop, scoped to this task.
        for group, key in (
            ("withdrawn", lesson.revision(data)),
            ("retired_turns", digest(ref + ":" + data["turn"])),
        ):
            ledger = self.prefs.setdefault(group, [])
            if key not in ledger:
                ledger.append(key)

    def withdraw_context(self, ref=None):
        from . import weekly

        if ref:
            weekly.forget(self.prefs, ref)
        self.prefs["memory_epoch"] = uuid4().hex
        self.save_preferences(self.prefs)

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
                conn.execute("PRAGMA secure_delete=ON")
                conn.executescript(SCHEMA)
                conn.execute("BEGIN IMMEDIATE")
                retrieval.init(conn)
                self._observe()
                self.prefs = self.preferences()
                config = self._config()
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
                    # An in-process withdrawal has already removed precisely the
                    # affected rows. Don't rebuild every independent vector.
                    if config != (current := self._config()):
                        conn.execute(
                            "UPDATE settings SET value=? WHERE key='roots'", (current,)
                        )
                except BaseException:
                    self.last_scan = None
                    raise

    def _config(self):
        return digest(json.dumps([str(self.roots), self.prefs["excluded"]]))

    def _sync(self, conn):
        changed = set()
        cold = self.last_scan is None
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
        if changed or cold:
            worker.reconcile(self.db_path, conn)

    def verify_sources(self, conn, refs):
        """Verify just the selected records and their evidence before disclosure."""
        pending, seen = list(refs), set()
        changed = False
        while pending:
            ref = pending.pop()
            if ref in seen:
                continue
            seen.add(ref)
            row = conn.execute(
                "SELECT path,revision FROM documents WHERE ref=?", (ref,)
            ).fetchone()
            if not row:
                continue
            path = Path(row["path"])
            base = self.roots[ref.split(":", 1)[0]]
            if (
                path.is_symlink()
                or not path.is_file()
                or digest(inside(base, path).read_text(encoding="utf-8-sig"))
                != row["revision"]
            ):
                self.refresh(conn, path)
                changed = True
            pending.extend(
                r[0]
                for r in conn.execute("SELECT dst FROM evidence WHERE src=?", (ref,))
            )
        if changed:
            self.invalidate(conn)
            worker.reconcile(self.db_path, conn)
        return changed

    def _missing_source(self, ref):
        """A missing file under a mounted root is distinct from an unavailable import."""
        alias, _, name = ref.partition(":")
        base = self.roots.get(alias)
        if not base or not base.is_dir():
            return False
        if alias == "personal":
            # A move can arrive in separate notifications. Don't treat it as
            # deletion when the stable key is still present in another folder.
            return bool(ID.fullmatch(name)) and not any(base.rglob(name + ".md"))
        try:
            path = inside(base, base / name)
            return not path.exists() and not path.is_symlink()
        except (ValueError, OSError):
            return False

    def invalidate(self, conn):
        # Resolve dependencies after the whole import, regardless of filesystem order.
        retired = set()
        while True:
            stale = conn.execute("""SELECT e.src, e.dst, d.ref AS found,
                s.vault='personal' AND json_extract(s.meta,'$.origin')='assistant' AS derived,
                s.kind='suggestion' AND json_type(s.meta,'$.experiment_id')='text' AS experiment
                FROM evidence e JOIN documents s ON s.ref=e.src LEFT JOIN documents d
                ON d.ref=e.dst LEFT JOIN content_versions v ON v.ref=e.dst
                WHERE d.ref IS NULL OR (e.revision<>d.revision AND e.revision IS NOT v.version)""").fetchall()
            if not stale:
                return
            # An unavailable import only invalidates search. One confirmed
            # withdrawal is enough to retire a multi-source derivative.
            remove = set()
            for row in stale:
                ref = row["dst"]
                if row["derived"] and (
                    row["found"]
                    or ref in retired
                    or digest(ref) in self.prefs["excluded"]
                    or self._missing_source(ref)
                ):
                    remove.add(row["src"])
            for row in stale:
                self.drop(
                    conn,
                    row["src"],
                    erase=row["src"] in remove,
                    reusable=bool(row["experiment"]),
                )
            retired.update(remove)

    def drop(self, conn, ref, erase=False, *, reusable=False):
        row = conn.execute(
            "SELECT vault,path,revision FROM documents WHERE ref=?", (ref,)
        ).fetchone()
        if not row:
            return
        if erase:
            path = None
            if row["vault"] == "personal":
                path = self.managed_path(ref, Path(row["path"]))
                self._check_delete(path, row["revision"])
            self.unlink_references(conn, ref)
            if path:
                self._check_delete(path, row["revision"])
                path.unlink(missing_ok=True)
            worker.retire_source(self.db_path, ref)
            if not reusable and digest(ref) not in self.prefs["excluded"]:
                self.prefs["excluded"].append(digest(ref))
            self.withdraw_context(ref)
        retrieval.remove(conn, ref)
        conn.execute("DELETE FROM documents WHERE ref=?", (ref,))
        conn.execute("DELETE FROM links WHERE src=?", (ref,))
        conn.execute("DELETE FROM evidence WHERE src=?", (ref,))
        conn.execute("DELETE FROM content_versions WHERE ref=?", (ref,))

    @staticmethod
    def _check_delete(path, revision):
        if path.is_symlink() or (
            path.exists() and digest(path.read_text(encoding="utf-8-sig")) != revision
        ):
            raise ValueError("File was edited externally. Refresh before deleting.")

    def unlink_references(self, conn, ref):
        """Remove inbound links without deleting the independent linking notes."""
        rows = conn.execute(
            """SELECT d.* FROM links l JOIN documents d ON d.ref=l.src
               WHERE l.dst=? AND l.src<>? AND d.vault='personal'
               AND NOT EXISTS (SELECT 1 FROM evidence WHERE src=l.src AND dst=l.dst)""",
            (ref, ref),
        ).fetchall()
        # Don't start withdrawing links or remove the source when an editor
        # has already changed any of the independently owned notes.
        for row in rows:
            self._linked_path(row)
        for row in rows:
            meta = json.loads(row["meta"])
            meta["links"] = [link for link in meta["links"] if link != ref]
            if meta.get("question_project_link") == ref:
                meta.pop("question_project_link")
            point = (meta.get("activity") or {}).get("return_point")
            if point and point.get("project_ref") == ref:
                point["project_ref"] = None
            path = self._linked_path(row)
            write_markdown(path, meta, row["body"])
            self.refresh(conn, path, external=False)

    def _linked_path(self, row):
        path = self.managed_path(row["ref"], Path(row["path"]))
        if (
            path.is_symlink()
            or digest(path.read_text(encoding="utf-8-sig")) != row["revision"]
        ):
            raise ValueError("Linked note changed. Refresh before deleting.")
        return path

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

    def refresh(self, conn, path, *, external=True):
        old = conn.execute(
            "SELECT ref,revision,title,body,kind,meta FROM documents WHERE path=?",
            (str(path),),
        ).fetchone()
        if not path.is_file() or path.is_symlink():
            if old:
                self.drop(conn, old[0])
                self.withdraw_context(old[0])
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
            content = [title, body, meta.get("motivation"), meta.get("locator")]
            data = None
            if personal and "lesson_evidence" in meta:
                from . import lesson

                data = lesson.evidence(
                    {"ref": ref, "title": title, "body": body}, meta["lesson_evidence"]
                )
                if (
                    data
                    and meta.get("kind") in lesson.SUBJECTS
                    and meta.get("origin") == "user"
                    and not evidence
                    and lesson.revision(data) not in self.prefs.get("withdrawn", [])
                ):
                    content.append(lesson.revision(data))
                else:
                    meta.pop("lesson_evidence")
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
        version = digest(json.dumps(content, default=str))
        if external and old and old["revision"] != digest(text):
            if personal and "lesson_evidence" in old["meta"]:
                from . import lesson

                previous = lesson.evidence(
                    old, json.loads(old["meta"]).get("lesson_evidence")
                )
                if previous and (
                    not data or lesson.revision(data) != lesson.revision(previous)
                ):
                    self.retire_evidence(ref, previous)
            self.withdraw_context(ref)
        conn.execute(
            "INSERT OR REPLACE INTO content_versions VALUES(?,?)", (ref, version)
        )
        retrieval.upsert(conn, ref, title, body)
