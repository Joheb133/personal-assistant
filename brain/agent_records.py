"""Disposable records for the agent trial. No implicit vault or legacy source."""

import json
import re
import secrets
import stat
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from .library import digest, write_markdown
from .memory import FOLDERS, MemoryService
from .vault_io import atomic_write


def file_identity(path: Path, *, directory=False):
    """Reject links and retain enough identity to detect a changed fixture."""
    info = path.lstat()
    if (
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)
        or (not directory and info.st_nlink != 1)
    ):
        raise ValueError("Invalid fixture")
    key = info.st_dev, info.st_ino
    return key if directory else (*key, info.st_size, info.st_mtime_ns)


def _text(value, size):
    # Reject the entire field so that a space in a path cannot reveal its tail.
    if re.search(r"(?i)(?:[a-z]:[\\/]|\\\\|(?:^|\s)/\w)", value):
        return "[path withheld]"
    return value if len(value) <= size else value[: size - 1] + "…"


class Records:
    """Only records issued by this fixture are readable by the pilot."""

    def __init__(self, root: Path, notes: tuple[dict, ...], now: datetime):
        self.now = now
        self.service = MemoryService(root / "vault", root / "trial.db", legacy={})
        self.receipts = root / "receipts"
        self.receipts.mkdir()
        self._receipt_dir = file_identity(self.receipts, directory=True)
        self._issued = {}
        self._seeds = {}
        self.service.roots["personal"].mkdir(parents=True)
        for i, note in enumerate(notes):
            self._seed(i, **note)
        self._stamp = self._snapshot()

    def _seed(self, i, title, body, kind, age_days, origin="user"):
        if (
            not re.fullmatch(r"[a-z_]{1,32}", kind)
            or kind == "transcript"
            or origin not in ("user", "assistant")
            or age_days < 0
        ):
            raise ValueError("Invalid synthetic note")
        key = digest(f"synthetic:{i}")[:32]
        path = (
            self.service.roots["personal"] / FOLDERS.get(kind, "Inbox") / (key + ".md")
        )
        meta = {
            "id": key,
            "title": title,
            "kind": kind,
            "status": "saved",
            "origin": origin,
            "captured_at": (self.now - timedelta(days=age_days)).isoformat(),
        }
        if kind == "activity":
            meta["activity"] = {
                "source": f"https://example.invalid/{key}",
                "covered": [],
                "position": 0,
                "questions": [],
                "bookmarks": [],
            }
        write_markdown(path, meta, body, exclusive=True)
        self._seeds["personal:" + key] = secrets.token_urlsafe(9)

    def _snapshot(self):
        # Only the small generated vault is inspected. Changes invalidate its
        # whole context, including retrieval excerpts from earlier rounds.
        result = {}
        pending = [self.service.root]
        while pending:
            folder = pending.pop()
            result[folder] = file_identity(folder, directory=True)
            for path in folder.iterdir():
                if stat.S_ISDIR(path.lstat().st_mode):
                    pending.append(path)
                else:
                    result[path] = file_identity(path)
        return result

    def valid(self):
        if self._receipt_dir != file_identity(self.receipts, directory=True):
            return False
        # A new SQLite sidecar must not redirect index maintenance outside the trial.
        for path in self.service.db_path.parent.glob("trial.db.memory*"):
            file_identity(path)
        return self._stamp == self._snapshot()

    def _projection(self, note, field, size):
        return {
            "ref": self._seeds[note["ref"]],
            "kind": note["kind"],
            "title": _text(note["title"], 70),
            "date": note["captured_at"][:10],
            "origin": note["origin"],
            field: _text(note[field], size),
        }

    def _find(self, query, limit):
        rows = self.service.recall(
            query, vault="personal", limit=limit, status="saved"
        )["results"]
        positions = {}
        if any(row["kind"] == "activity" for row in rows):
            positions = {
                a["ref"]: a["position"] for a in self.service.recent_activities(limit)
            }
        results = []
        for row in rows:
            ref = row["ref"]
            if ref not in self._seeds:
                continue
            item = self._projection(row, "excerpt", 180)
            if ref in positions:
                item["position_seconds"] = positions[ref]
            if len(json.dumps([*results, item], ensure_ascii=False)) > 1160:
                break
            self._issued[item["ref"]] = ref
            results.append(item)
        return {"results": results}

    def search(self, query: str):
        return self._find(query, 3)

    def recent(self, limit: int):
        if type(limit) is not int or not 1 <= limit <= 5:
            raise ValueError("Invalid limit")
        return self._find("", limit)

    def read(self, ref: str):
        if ref not in self._issued:
            raise ValueError("Unknown note reference")
        return self._projection(
            self.service.read_memory(self._issued[ref]), "body", 600
        )

    def save_record(self, title: str, body: str, due: str, operation_id: str):
        """Broker-only entry. Approval and operation identity stay outside model input."""
        day = date.fromisoformat(due)
        if (
            day.isoformat() != due
            or day <= self.now.date()
            or not operation_id
            or not title.strip()
            or not body.strip()
        ):
            raise ValueError("Invalid dated draft")
        until = (
            datetime.combine(day, time.min, self.now.tzinfo).astimezone(UTC).isoformat()
        )
        key = "pilot:" + operation_id
        ref = "personal:" + digest("capture:" + key)[:32]
        intent = digest(json.dumps([title, body, due, until]))
        receipt = self.receipts / digest(key)
        # Reserve before dispatch. If the process dies now, only reconcile the
        # same stable record. A missing result is never a reason to run again.
        try:
            atomic_write(receipt, intent, exclusive=True)
        except FileExistsError:
            file_identity(receipt)
            if receipt.read_text(encoding="utf-8") != intent:
                raise ValueError("Changed draft")
        else:
            try:
                with self.service.transaction() as conn:
                    # The public deferred task method always attributes text to
                    # the user. Reuse its writer with explicit assistant attribution.
                    self.service._create(
                        conn,
                        body,
                        "task",
                        title,
                        "assistant",
                        key,
                        [],
                        {},
                        until=until,
                        event_date=self.now.date().isoformat(),
                        local_due=due,
                    )
            finally:
                # The Markdown publication can survive a lost acknowledgement or
                # SQLite rollback. Admit just that new file for reconciliation.
                folder = self.service.roots["personal"] / FOLDERS["task"]
                path = folder / (ref.removeprefix("personal:") + ".md")
                if folder.exists():
                    self._stamp.setdefault(
                        folder, file_identity(folder, directory=True)
                    )
                    if path.exists():
                        self._stamp.setdefault(path, file_identity(path))
        if not self.valid():
            raise ValueError("Save outcome unknown")
        try:
            row = self.service.read_memory(ref)
        except KeyError:
            raise ValueError("Save outcome unknown") from None
        path = self.service.managed_path(ref, Path(row["path"]))
        if not (
            digest(path.read_text(encoding="utf-8-sig")) == row["revision"]
            and row["origin"] == "assistant"
            and row["kind"] == "task"
            and row["status"] == "deferred"
            and row.get("until") == until
            and row.get("local_due") == due
            and row["title"] == title
            and row["body"] == body
        ):
            raise ValueError("Save outcome unknown")
        return {"status": "verified", "ref": ref, "due": due}

    def saved(self):
        """Read resulting records independently of the model's claim."""
        rows = self.service.recall(
            kind="task", status="deferred", vault="personal", limit=30
        )["results"]
        result = []
        for row in rows:
            record = self.service.read_memory(row["ref"])
            result.append(
                {k: record[k] for k in ("ref", "title", "body", "origin", "kind")}
                | {"due": record.get("local_due")}
            )
        return result
