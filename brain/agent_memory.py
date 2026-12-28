"""Opt-in first-party reads for ClientBroker. No discovery or client registration."""

import json
import os
import re
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import get_args

from .agent_policy import Permission, ReadInterrupted, Scope, compact
from .agent_records import _text, file_identity
from .agent_types import PilotError
from .inventory import CAPABILITIES, TOOLS
from .library import digest
from .memory import FOLDERS, MemoryService
from .operations import Kind

_LIMIT = 256 * 1024
_ACTIVE = ("saved", "curious", "studying")


@dataclass(frozen=True, repr=False)
class SelectedMemory:
    """Pin metadata at explicit selection of an already known service record."""

    root: Path
    ref: str
    revision: str
    kind: str
    status: str
    passage: tuple[int, int] | None = None  # Half-open offsets in the Markdown body.
    stamp: tuple = field(init=False)

    def __post_init__(self):
        if not (
            self.root.is_absolute()
            and not self.root.drive.startswith("\\\\")
            and self.root.resolve() == self.root
            and self.status in _ACTIVE
            and re.fullmatch(r"personal:[0-9a-f]{32}", self.ref)
            and re.fullmatch(r"[0-9a-f]{64}", self.revision)
        ):
            raise ValueError("Invalid managed selection")
        if self.kind == "activity":
            if self.passage is not None:
                raise ValueError("No activity text")
        elif (
            self.kind not in get_args(Kind)
            or type(self.passage) is not tuple
            or len(self.passage) != 2
            or not all(type(i) is int for i in self.passage)
            or self.passage[0] < 0
            or not 1 <= self.passage[1] - self.passage[0] <= 600
        ):
            raise ValueError("Select one bounded note passage or an activity")
        stamp = _identity(self.root, self.path)
        if stamp is None or stamp[2] > _LIMIT:
            raise ValueError("Unavailable selection")
        object.__setattr__(self, "stamp", stamp)

    @property
    def path(self):
        return (
            self.root
            / "memories"
            / FOLDERS.get(self.kind, "Inbox")
            / (self.ref.removeprefix("personal:") + ".md")
        )


# Recognise the closing bracket even if the label is nested. Check inline
# links and definitions independently, since a citation can precede either.
_LABEL = r"(?:!?\[[^\[\]]*)?\]"
# Stop a fallback at the start of another destination, even if an earlier
# link is malformed. Otherwise it can hide the next multiline link opener.
_REST = r"(?:[^\n\]]|\](?!:|\s*\())*"
_INLINE = re.compile(
    rf"{_LABEL}\s*\("
    r"(?:(?:[^()<>\\]|\\.|<(?:[^<>\\]|\\.)*>|\([^()<>\\]*\))*\)"
    rf"|[ \t]*\n?{_REST})"
)
_DEFINITION = re.compile(
    rf"{_LABEL}:[ \t]*(?:\n[ \t]*)?(?:<(?:[^<>\\]|\\.)*>)?{_REST}"
    rf"""(?:\n[ \t]*["'(]{_REST})?"""
)
# Mask the entire HTML tag, including multiline and quoted attributes.
# A greater-than sign in an attribute does not terminate the tag.
_TAG = re.compile(r"""</?[a-zA-Z][\w:.-]*(?=[\s/>])(?:[^<>"']|"[^"]*"|'[^']*')*+>""")
_LINK = re.compile(
    r"!?\[\[[^\[\]]*\]\]|!?\[[^\[\]]*\]\s*\[[^\[\]]*\]"
    r"|\b(?:https?|ftp)://[^\s<>]+"
    r"|(?<![\w-])[a-z][a-z0-9_-]*:[^\s:/\\]+\.md\b",
    re.IGNORECASE,
)
_NUMBER = re.compile(r"(?<![\w./:\\-])\d+[./]\d+(?![\w/\\-]|\.\w)")
_PRIVATE = re.compile(
    r"[/\\]|(?<![\w-])[a-z_-][a-z0-9_-]*:\S|\bfile:|[a-f0-9]{32}|\[\[|\]\s*[:(\[]"
    r"|\.\w",
    re.IGNORECASE,
)


def _safe(text, limit, *, passage=None, display=False):
    # Mask at original offsets before clipping. A window that starts inside a
    # path must not turn its tail into apparently ordinary, searchable text.
    start, end = passage or (0, len(text))

    # Match the original each time. Masking one range first could hide the
    # opening delimiter of another and expose the rest of its destination.
    chars = list(text)
    for pattern in (_INLINE, _DEFINITION, _TAG, _LINK):
        for match in pattern.finditer(text):
            chars[match.start() : match.end()] = "\0" * len(match[0])
    masked = "".join(chars)
    left = masked.rfind("\n", 0, start) + 1
    right = masked.find("\n", end)
    lines = masked[left : None if right == -1 else right].split("\n")
    for i, line in enumerate(lines):
        if _PRIVATE.search(_NUMBER.sub(" ", line)):
            lines[i] = "\0" * len(line)
    window = "\n".join(lines)
    lo, hi = start - left, end - left
    # Keep whole fractions and decimals. A cut can change the number or
    # leave a leading slash that makes the broker reject the entire passage.
    for number in _NUMBER.finditer(window):
        if number.start() < lo < number.end():
            lo = number.end()
        if number.start() < hi < number.end():
            hi = number.start()
    value = window[lo:hi]
    if "\0" in value:
        # A marker is for the passage reader only, never for retrieval.
        value = re.sub(r"\x00+", " [path withheld] " if display else " ", value).strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _safe_title(title, body, *, activity):
    if activity:
        # Study Along clips page titles at 220 UTF-16 units. The checkpoint
        # has no original text with which to rule out a missing extension.
        if len(title.encode("utf-16-le")) >= 220 * 2:
            return ""
    else:
        # Capture and correction can derive a title from a shortened first
        # line. Inspect the complete source but emit only the stored prefix.
        source = body.lstrip()
        if source.startswith(title):
            return _safe(source, 70, passage=(0, len(title)))
    return _safe(title, 70)


def _timestamp(value):
    when = datetime.fromisoformat(str(value))
    if when.utcoffset() is None:
        raise ValueError("Missing timezone")
    return when.isoformat()


def _change_id(path):
    # An editor may preserve both size and mtime. On Windows st_ctime records
    # creation and even native change timestamps can repeat within one tick.
    if os.name != "nt":
        return path.lstat().st_ctime_ns
    import win32file as win
    from winioctlcon import FSCTL_READ_FILE_USN_DATA

    # Query this file's update sequence number with zero data access. Never
    # open the volume, enumerate the journal or enable it when unavailable.
    share = win.FILE_SHARE_READ | win.FILE_SHARE_WRITE | win.FILE_SHARE_DELETE
    try:
        with closing(
            win.CreateFile(
                str(path),
                0,
                share,
                None,
                win.OPEN_EXISTING,
                win.FILE_FLAG_OPEN_REPARSE_POINT,
                None,
            )
        ) as handle:
            record = win.DeviceIoControl(handle, FSCTL_READ_FILE_USN_DATA, None, 1024)
            # USN_RECORD_V2 has an eight-byte USN after the header and two file IDs.
            if len(record) < 32 or int.from_bytes(record[4:6], "little") != 2:
                raise OSError("Unsupported file identity")
            usn = int.from_bytes(record[24:32], "little")
            if not usn:
                raise OSError("Missing file change identity")
            return usn
    except win.error:
        raise OSError("Unavailable file identity") from None


def _identity(root, path):
    try:
        parent = root
        file_identity(parent, directory=True)
        for part in path.parent.relative_to(parent).parts:
            parent /= part
            file_identity(parent, directory=True)
        stamp = file_identity(path)
    except FileNotFoundError:
        return None
    return (*stamp, _change_id(path))


class MemoryAdapter:
    """One trusted selection in one owner's vault. Only ClientBroker calls invoke."""

    def __init__(
        self,
        service: MemoryService,
        *,
        owner: str,
        selected: tuple[SelectedMemory, ...],
        current: Callable[[], Scope | None],
    ):
        self._service = service
        self._root = service.root
        self._owner = owner
        self._current = current
        self._used = {}
        self._policy_revision = None
        if (
            not 1 <= len(selected) <= 12
            or not all(
                type(s) is SelectedMemory and s.root == self._root for s in selected
            )
            or len({s.ref for s in selected}) != len(selected)
        ):
            raise ValueError("Expected a small, unambiguous selection")
        self._selected = {item.ref: item for item in selected}
        # A caller cannot reuse a grant with another vault, selection or passage.
        self.object_id = digest(
            compact([owner, str(self._root), sorted(self._selected)])
        )
        versions = [
            (s.ref, s.revision, s.kind, s.status, s.passage, s.stamp) for s in selected
        ]
        self.revision = digest(compact(sorted(versions)))
        actions = set()
        if any(s.passage for s in selected):
            actions.update(("recall", "read_memory"))
        if any(s.kind == "activity" for s in selected):
            actions.add("recent_activities")
        self.available = frozenset(CAPABILITIES[name].id for name in actions)

    def active(self):
        scope = self._current()
        if (
            type(scope) is not Scope
            or not scope.supported()
            or scope.owner != self._owner
            or scope.object_id != self.object_id
            or scope.revision != self.revision
            or not scope.available <= self.available
            or self._root != self._service.root
            or self._service.roots.get("personal") != self._root / "memories"
        ):
            return None
        # Discovery reads nothing. Once used, changes to a source or exclusion
        # policy invalidate the entire continuation, including earlier results.
        try:
            if all(
                _identity(self._root, p) == stamp
                for p, stamp in tuple(self._used.items())
            ):
                return scope
        except (OSError, ValueError):
            pass
        return None

    def _read(self, path, check, *, expected=None):
        check()
        stamp = self._used.setdefault(path, _identity(self._root, path))
        if expected is not None and stamp != expected:
            raise ValueError("Replaced selection")
        if stamp is None:
            return None
        if stamp[2] > _LIMIT:
            raise ValueError("Unavailable record")
        check()
        with path.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if (opened.st_dev, opened.st_ino) != stamp[:2] or opened.st_nlink != 1:
                raise ValueError("Replaced record")
            check()
            data = stream.read(_LIMIT + 1)
        check()
        if len(data) != stamp[2]:
            raise ValueError("Changed record")
        return data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")

    def _checked_text(self, source, check):
        text = self._read(source.path, check, expected=source.stamp)
        if digest(text) != source.revision:
            raise ValueError("Stale selection")
        return text

    def _record(self, source, fields, check):
        text = self._checked_text(source, check)
        meta, body = self._service.managed_parts(source.path, text)
        activity = source.kind == "activity"
        if (
            meta.get("kind") != source.kind
            or meta.get("status") != source.status
            or meta.get("owner", self._owner) != self._owner
            or meta.get("evidence")
            or meta.get("activity_parent")
            or meta.get("origin")
            not in (("shared activity",) if activity else ("user", "assistant"))
        ):
            raise ValueError("Ineligible source")
        captured = _timestamp(meta["captured_at"])
        row = {
            "ref": source.ref,
            "kind": source.kind,
            "origin": meta["origin"],
            "title": _safe_title(meta["title"], body, activity=activity)
            if "title" in fields
            else "",
            "date": captured[:10],
            "body": "",
        }
        if activity:
            position = meta["activity"]["position"]
            if type(position) not in (int, float) or not 0 <= position <= 1e9:
                raise ValueError("Invalid checkpoint")
            if "position_seconds" in fields:
                row["position_seconds"] = position
            updated = meta.get("updated")
            row["updated"] = captured if updated is None else _timestamp(updated)
        elif fields & {"body", "excerpt"}:
            if source.passage[0] >= len(body):
                raise ValueError("Missing passage")
            row["body"] = _safe(
                body, 600, passage=source.passage, display="body" in fields
            )
        return row

    def _guard(self, scope, stopped):
        def check():
            if self.active() != scope:
                raise PilotError("cancelled")
            # A stop can arrive during identity checks. Finish with the
            # broker's poll, which checks its latch after the last callback.
            if stopped():
                raise ReadInterrupted()

        check()
        return check

    def _read_guard(self, sources, check):
        path = self._root / "_assistant" / "preferences.md"
        controls = self._read(path, check)
        if controls is None:
            # active() checks that this path stays absent.
            return check
        revision = digest(controls)
        if self._policy_revision not in (None, revision):
            raise PilotError("revoked")
        self._policy_revision = revision
        prefs = json.loads(controls)
        if type(prefs) is not dict or prefs.get("observations_paused"):
            raise PilotError("revoked")
        excluded = prefs["excluded"]
        if type(excluded) is not list or any(
            digest(s.ref) in excluded for s in sources
        ):
            raise ValueError("Excluded selection")

        def recheck():
            # A writable mapping can change the exclusions between records,
            # even while a file is open and all its metadata is unchanged.
            if digest(self._read(path, check)) != revision:
                raise PilotError("revoked")
            check()

        return recheck

    def _targets(self, projection, matches):
        if projection == TOOLS["read"].id:
            return [
                s
                for s in self._selected.values()
                if s.passage and matches({"ref": s.ref})
            ]
        if projection not in (TOOLS["search"].id, TOOLS["recent"].id):
            raise ValueError("Unknown lookup")
        recent = projection == TOOLS["recent"].id
        return [s for s in self._selected.values() if (s.kind == "activity") == recent]

    def validate_disclosure(self, scope: Scope, reads: tuple[Permission, ...], stopped):
        """Verify dependencies once per send, including earlier results in a replay."""
        check = self._guard(scope, stopped)
        sources = {}
        for permission in reads:
            targets = self._targets(permission.projection, permission.matches)
            if not targets:
                return False
            sources.update((s.ref, s) for s in targets)
        check = self._read_guard(sources.values(), check)
        for source in sources.values():
            self._checked_text(source, check)
        check()
        return True

    def invoke(self, scope, action, projection, args, fields, stopped):
        check = self._guard(scope, stopped)
        name = projection.name
        if (
            name not in ("search", "recent", "read")
            or projection is not TOOLS[name]
            or action is not CAPABILITIES[projection.operation]
            or action.id not in scope.available
            or scope.client not in action.clients
        ):
            raise ValueError("Unavailable operation")
        args = projection.inputs.model_validate(args).model_dump()
        sources = self._targets(projection.id, lambda candidate: candidate == args)
        if not sources:
            raise ValueError("No matching selection")
        if name == "read":
            if not fields.issubset(projection.result_fields):
                raise ValueError("Unavailable passage")
            fields = fields | {"ref"}  # Broker verifies the target before projecting.
        else:
            # Keep internal ordering and storage fields out of either summary.
            summary = {"ref", "kind", "title", "date", "origin"}
            summary.add("excerpt" if name == "search" else "position_seconds")
            fields = {k for k in summary if "results." + k in fields}
            if not fields:
                raise ValueError("No permitted fields")
            if name == "search" and not fields & {"title", "excerpt"}:
                raise ValueError("No searchable text")

        check = self._read_guard(sources, check)
        rows = {s.ref: self._record(s, fields, check) for s in sources}
        check()
        if name == "read":
            row = rows[args["ref"]]
            return {k: row[k] for k in fields}
        hits = self._service.preview_matches(
            rows.values(), limit=args.get("limit", 3), query=args.get("query")
        )
        check()
        results = []
        for hit in hits:
            row = rows[hit["ref"]]
            if "excerpt" in fields and "excerpt" in hit:
                row["excerpt"] = _text(hit["excerpt"], 180)
            results.append({k: row[k] for k in fields if k in row})
        return {"results": results}
