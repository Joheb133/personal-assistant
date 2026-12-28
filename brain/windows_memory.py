"""A single, explicitly enabled Windows memory read for ClientBroker."""

import ctypes as c
import os
from bisect import insort
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from sys import platform

from .agent_policy import ReadInterrupted, Scope
from .agent_types import PilotError
from .inventory import OBSERVATIONS, TOOLS
from .memory_snapshot import LIMITS, NAME, WORKING_SET, valid_bytes, valid_name

OBJECT_ID = "windows.memory"
_ACTION = OBSERVATIONS["processes"]
_TOOL = TOOLS["processes"]
_MAX_ENTRIES = 512
_SNAP_PROCESS = 0x00000002
_QUERY_LIMITED_INFORMATION = 0x1000
_SYNCHRONIZE = 0x100000
_WAIT_TIMEOUT = 0x102
_NO_MORE_FILES = 18
_INVALID_HANDLE = c.c_void_p(-1).value


class _MemoryStatus(c.Structure):
    # MEMORYSTATUSEX. Leave page file and virtual memory fields untouched.
    _fields_ = [
        ("length", c.c_uint32),
        ("load", c.c_uint32),
        ("total", c.c_uint64),
        ("available", c.c_uint64),
        ("unused", c.c_uint64 * 5),
    ]


class _ProcessEntry(c.Structure):
    # PROCESSENTRY32W supplies a basename without an executable path.
    _fields_ = [
        ("size", c.c_uint32),
        ("usage", c.c_uint32),
        ("pid", c.c_uint32),
        ("heap", c.c_size_t),
        ("module", c.c_uint32),
        ("threads", c.c_uint32),
        ("parent", c.c_uint32),
        ("priority", c.c_int32),
        ("flags", c.c_uint32),
        ("name", c.c_wchar * 260),
    ]


class _Counters(c.Structure):
    # PROCESS_MEMORY_COUNTERS uses SIZE_T, including on 64-bit Windows.
    _fields_ = [
        ("size", c.c_uint32),
        ("faults", c.c_uint32),
        ("peak", c.c_size_t),
        ("working_set", c.c_size_t),
        ("unused", c.c_size_t * 6),
    ]


def _windows_api():
    api = c.WinDLL("kernel32.dll", use_last_error=True)
    _bind(api.GetSystemTimeAsFileTime, None, c.POINTER(c.c_uint64))
    return api


def _bind(function, result, *args):
    function.restype = result
    function.argtypes = list(args)


def _bind_process_api(api, named):
    handle, dword, boolean = c.c_void_p, c.c_uint32, c.c_int32
    timestamp = c.POINTER(c.c_uint64)
    _bind(api.OpenProcess, handle, dword, boolean, dword)
    _bind(api.GetProcessTimes, boolean, handle, *([timestamp] * 4))
    _bind(api.K32GetProcessMemoryInfo, boolean, handle, c.POINTER(_Counters), dword)
    _bind(api.WaitForSingleObject, dword, handle, dword)
    _bind(api.CloseHandle, boolean, handle)
    if named:
        _bind(api.CreateToolhelp32Snapshot, handle, dword, dword)
        _bind(api.Process32FirstW, boolean, handle, c.POINTER(_ProcessEntry))
        _bind(api.Process32NextW, boolean, handle, c.POINTER(_ProcessEntry))
        api.last_error = c.get_last_error
    else:
        _bind(api.K32EnumProcesses, boolean, c.POINTER(dword), dword, c.POINTER(dword))


def _working_set(api, pid, start, check):
    check()
    handle = api.OpenProcess(_QUERY_LIMITED_INFORMATION | _SYNCHRONIZE, False, pid)
    if not handle:
        return None
    try:
        created, exited, kernel, user = (c.c_uint64() for _ in range(4))
        check()
        if not api.GetProcessTimes(
            handle, c.byref(created), c.byref(exited), c.byref(kernel), c.byref(user)
        ):
            return None
        # A new owner of a reused PID must not inherit the sampled name.
        if not 0 < created.value < start:
            return None
        counters = _Counters(size=c.sizeof(_Counters))
        check()
        if not api.K32GetProcessMemoryInfo(handle, c.byref(counters), counters.size):
            return None
        # The exit FILETIME is undefined for a live process. Check the same
        # handle after sampling, without blocking or reopening a reused PID.
        check()
        if api.WaitForSingleObject(handle, 0) == _WAIT_TIMEOUT:
            return counters.working_set
    finally:
        api.CloseHandle(handle)


def _visit_processes(api, named, visit, check):
    """Return whether enumeration completed. Never switch APIs on failure."""
    if not named:
        # Tool Help always copies the executable name into the caller's buffer.
        pids = (c.c_uint32 * _MAX_ENTRIES)()
        used = c.c_uint32()
        check()
        if not api.K32EnumProcesses(pids, c.sizeof(pids), c.byref(used)):
            return False
        count, remainder = divmod(used.value, c.sizeof(c.c_uint32))
        if remainder or count > len(pids):
            return False
        for pid in pids[:count]:
            visit(pid, None)
        return count < len(pids)  # A full buffer can mean truncation.

    entry = _ProcessEntry(size=c.sizeof(_ProcessEntry))
    check()
    snapshot = api.CreateToolhelp32Snapshot(_SNAP_PROCESS, 0)
    if not snapshot or snapshot == _INVALID_HANDLE:
        return False
    try:
        advance = api.Process32FirstW
        for _ in range(_MAX_ENTRIES):
            check()
            if not advance(snapshot, c.byref(entry)):
                return api.last_error() == _NO_MORE_FILES
            advance = api.Process32NextW
            visit(entry.pid, entry.name)
        return False
    finally:
        api.CloseHandle(snapshot)


def _processes(api, start, limit, named, maximum, check):
    rows = []
    seen = set()
    partial = False

    def visit(pid, name):
        nonlocal partial
        if not pid or pid in seen or (named and not valid_name(name)):
            partial = True
            return
        seen.add(pid)
        size = _working_set(api, pid, start, check)
        if not valid_bytes(size, maximum):
            partial = True
            return
        row = {"working_set_bytes": size}
        if named:
            row["name"] = name
        insort(rows, row, key=lambda item: -item["working_set_bytes"])
        if len(rows) > limit:
            rows.pop()
            partial = True

    complete = _visit_processes(api, named, visit, check)
    return rows, partial or not complete or not rows


class MemoryAdapter:
    """Inactive by default. Only windows() selects the lazy native API."""

    def __init__(self, active: Callable[[], Scope | None], *, load_api=None):
        self._active = active
        self._load = load_api

    @classmethod
    def windows(cls, active):
        return cls(active, load_api=_windows_api if platform == "win32" else None)

    def active(self):
        if self._load is None or os.environ.get("AI_TEACHER_PRACTICE") == "1":
            return None
        try:
            scope = self._active()
        except Exception:  # noqa: BLE001 - a lost binding withdraws the read
            return None
        if (
            type(scope) is Scope
            and scope.supported()
            and scope.client in _ACTION.clients
            and scope.object_id == OBJECT_ID
            and scope.available == {_ACTION.id}
        ):
            return scope
        return None

    def invoke(self, scope, action, projection, args, fields, stopped):
        if (
            action is not _ACTION
            or projection is not _TOOL
            or type(scope) is not Scope
            or type(fields) is not frozenset
            or not fields
            or not fields.issubset(action.result_fields)
            or not action.accepts(fields)
        ):
            raise ValueError("Invalid memory request")
        limit = action.inputs.model_validate(args).limit

        def check():
            if self.active() != scope:
                raise PilotError("revoked")
            if stopped():
                raise ReadInterrupted()

        check()
        api = self._load()
        start = c.c_uint64()
        check()
        api.GetSystemTimeAsFileTime(c.byref(start))
        if not start.value:
            raise ValueError("Missing observation time")
        sample = {}
        if "at" in fields:
            at = datetime(1601, 1, 1, tzinfo=UTC) + timedelta(
                microseconds=start.value // 10
            )
            sample["at"] = at.isoformat()
        if "limits" in fields:
            sample["limits"] = LIMITS
        maximum = 2**64 - 1
        if fields & {"total_bytes", "available_bytes"}:
            _bind(api.GlobalMemoryStatusEx, c.c_int32, c.POINTER(_MemoryStatus))
            memory = _MemoryStatus(length=c.sizeof(_MemoryStatus))
            check()
            if not api.GlobalMemoryStatusEx(c.byref(memory)) or not memory.total:
                raise OSError("Memory unavailable")
            if memory.available > memory.total:
                raise ValueError("Invalid memory counters")
            maximum = memory.total
            if "total_bytes" in fields:
                sample["total_bytes"] = memory.total
            if "available_bytes" in fields:
                sample["available_bytes"] = memory.available
        partial = True
        if WORKING_SET in fields:
            named = NAME in fields
            try:
                _bind_process_api(api, named)
            except (AttributeError, OSError):
                # Preserve independent system counters. Never try another route.
                sample["processes"] = []
            else:
                sample["processes"], partial = _processes(
                    api, start.value, limit, named, maximum, check
                )
        if "partial" in fields:
            sample["partial"] = partial
        check()
        return sample
