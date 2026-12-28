"""Scoped synthetic evidence for the v4 pilot, with no host or account adapters."""

import json
import os
import re
import secrets
from datetime import datetime
from pathlib import Path
from tempfile import gettempdir

from .agent_records import Records, file_identity

# Deliberately support only the small quoted KeyValues subset our fixture emits.
# A model cannot provide manifest text, a directory, an executable or a URI.
_MANIFEST = re.compile(
    r'\s*"AppState"\s*\{\s*"appid"\s*"([1-9][0-9]{0,9})"'
    r'\s*"name"\s*("[^"\\\x00-\x1f]{1,100}")\s*"StateFlags"\s*"4"\s*\}\s*'
)


def _parse_manifest(data, app_id):
    if len(data) > 4096:
        raise ValueError("Manifest too large")
    match = _MANIFEST.fullmatch(data.decode("utf-8-sig"))
    if not match or int(match[1]) != app_id or not 1 <= app_id < 2**32:
        raise ValueError("Invalid manifest")
    title = json.loads(match[2])
    if not title.strip() or "/" in title:
        raise ValueError("Invalid title")
    return title


def _read_manifest(path, app_id, expected):
    folder, source = expected
    if (
        path.name != f"appmanifest_{app_id}.acf"
        or file_identity(path.parent, directory=True) != folder
        or file_identity(path) != source
        or source[2] > 4096
    ):
        raise ValueError("Changed manifest")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if (opened.st_dev, opened.st_ino) != source[:2] or opened.st_nlink != 1:
            raise ValueError("Replaced manifest")
        data = stream.read(4097)
    if file_identity(path) != source:
        raise ValueError("Changed manifest")
    return _parse_manifest(data, app_id)


class Sources:
    """One trusted fixture. The caller owns cleanup of the temporary directory."""

    def __init__(
        self,
        root: Path,
        notes: tuple[dict, ...],
        processes: tuple[tuple[str, int | None], ...],
        games: tuple[tuple[int, str], ...],
        now: datetime,
    ):
        self.root = Path(root).absolute()
        # Windows can return an 8.3 TEMP prefix (e.g. RUNNER~1). Expand
        # only that trusted prefix, leaving the full suffix for validation.
        prefix = Path(gettempdir()).absolute()
        temp = prefix.resolve()
        if self.root.is_relative_to(prefix):
            self.root = temp / self.root.relative_to(prefix)
        if (
            self.root == temp
            or not self.root.is_relative_to(temp)
            or self.root.resolve() != self.root
            or now.utcoffset() is None
        ):
            raise ValueError("Expected disposable fixture and zoned clock")
        self.root.mkdir(exist_ok=True)
        self._identity = file_identity(self.root, directory=True)
        if any(self.root.iterdir()):
            raise ValueError("Expected empty fixture directory")
        self._closed = False
        self.now = now
        self._processes = tuple(processes)
        self._records = Records(self.root, notes, now)
        self._manifests = []
        self._observed = {}
        self._references = {}
        self._partial = False
        for index, (app_id, title) in enumerate(games):
            if type(app_id) is not int or not 1 <= app_id < 2**32:
                self._partial = True
                continue
            # Independently selected fixture roots. Never follow a library path
            # supplied by another manifest or discovered on the host.
            folder = self.root / f"library-{index}"
            folder.mkdir()
            path = folder / f"appmanifest_{app_id}.acf"
            data = (
                f'"AppState"\n{{\n"appid" "{app_id}"\n'
                f'"name" {json.dumps(title, ensure_ascii=False)}\n"StateFlags" "4"\n}}\n'
            )
            with path.open("x", encoding="utf-8") as target:
                target.write(data)
            self._manifests.append(
                (
                    path,
                    app_id,
                    (file_identity(folder, directory=True), file_identity(path)),
                )
            )

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self._closed = True
        self._records.service.close()
        self._observed.clear()
        self._references.clear()

    def valid(self) -> bool:
        try:
            return (
                not self._closed
                and file_identity(self.root, directory=True) == self._identity
                and self._records.valid()
                and all(
                    file_identity(path.parent, directory=True) == folder
                    and file_identity(path) == stamp
                    for path, (folder, stamp) in self._observed.items()
                )
            )
        except (OSError, ValueError):
            return False

    def _installed(self):
        titles = {}
        conflicts = set()
        partial = self._partial
        for path, app_id, expected in self._manifests:
            try:
                title = _read_manifest(path, app_id, expected)
            except (OSError, ValueError):
                partial = True
                continue
            if titles.setdefault(app_id, title) != title:
                conflicts.add(app_id)
            self._observed[path] = expected
        result = []
        for app_id, title in titles.items():
            if app_id in conflicts:
                continue
            token = self._references.setdefault(app_id, secrets.token_urlsafe(9))
            item = {"ref": token, "title": title, "minutes": None}
            if len(json.dumps([*result, item], ensure_ascii=False)) > 1100:
                partial = True
                break
            result.append(item)
        return {"games": result, "partial": partial or bool(conflicts)}

    def _snapshot(self, limit):
        if type(limit) is not int or not 1 <= limit <= 8:
            raise ValueError("Invalid limit")
        rows = []
        for name, size in self._processes:
            if (
                not re.fullmatch(r"[\w .()\-]{1,64}", name)
                or re.search(r"\.exe\s", name, re.IGNORECASE)
                or type(size) is not int
                or not 0 <= size <= 16 << 30
            ):
                continue
            rows.append({"name": name, "working_set_bytes": size})
        rows.sort(key=lambda row: -row["working_set_bytes"])
        return {
            "at": self.now.isoformat(),
            "total_bytes": 16 << 30,
            "available_bytes": 4 << 30,
            "processes": rows[:limit],
            "partial": not rows or len(rows[:limit]) < len(self._processes),
            "limits": "One sample cannot establish a leak. Working sets can share pages.",
        }

    def invoke(self, name: str, args: dict) -> dict:
        if not self.valid():
            raise ValueError("Expired fixture")
        handlers = {
            "search": self._records.search,
            "read": self._records.read,
            "recent": self._records.recent,
            "processes": self._snapshot,
            "installed": self._installed,
            "save_record": self._records.save_record,
        }
        if name not in handlers:
            raise ValueError("Unknown operation")
        result = handlers[name](**args)
        if not self.valid():
            raise ValueError("Expired fixture")
        return result

    def saved(self) -> list[dict]:
        if not self.valid():
            raise ValueError("Expired fixture")
        return self._records.saved()
