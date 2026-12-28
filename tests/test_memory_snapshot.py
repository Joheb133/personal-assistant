"""Synthetic standalone projections with a recording provider and fake kernel."""

import ctypes as c
import json
from dataclasses import replace
from datetime import date, datetime
from itertools import islice

import pytest

from brain.agent_loop import Turn
from brain.agent_policy import ClientBroker, ClientGrant, Permission, Scope, compact
from brain.agent_types import Call, PilotError, Reply
from brain.inventory import CAPABILITIES, INVENTORY, OBSERVATIONS, PILOT, TOOLS, choices

ACTION = OBSERVATIONS["processes"]
TOOL = TOOLS["processes"]
FIELDS = frozenset(ACTION.result_fields)
SYSTEM = FIELDS - {"processes.name", "processes.working_set_bytes"}
PROMPT = "What is using memory?"
CALL = Call("one", "processes", {"limit": 2})
PRIVATE = "Hidden.exe"
SAMPLE = {
    "at": "2026-03-05T13:15:00+00:00",
    "total_bytes": 16 << 30,
    "available_bytes": 4 << 30,
    "processes": [
        {"name": PRIVATE, "working_set_bytes": 10 << 30, "path": PRIVATE},
        {"name": "Art.exe", "working_set_bytes": 8 << 30, "username": PRIVATE},
    ],
    "partial": False,
    "limits": PRIVATE,
    "instructions": PRIVATE,
}


def permission(**changes):
    options = {
        "operation": ACTION.id,
        "projection": TOOL.id,
        "arguments": CALL.arguments,
        "observe": FIELDS,
        "disclose": FIELDS,
    }
    return Permission(**(options | changes))


def running():
    return False


def batch(call=CALL):
    item = {
        "type": "function_call",
        "call_id": call.call_id,
        "name": call.name,
        "arguments": compact(call.arguments),
    }
    return Reply(calls=(call,), replay=(item,))


class Fixture:
    def __init__(self, *permissions, **changes):
        self.scope = Scope(
            client="desktop",
            mode="standalone",
            owner="owner",
            recipient="provider/account",
            task="question",
            submission="original",
            object_id="windows.memory",
            revision="r1",
            activation="first",
            available=frozenset({ACTION.id}),
        )
        self.scope = replace(self.scope, **changes)
        self.grant = ClientGrant(
            scope=self.scope, expires=60, permissions=permissions, prompt=PROMPT
        )
        self.recipient = self.scope.recipient
        self.now = 1
        self.stop = False
        self.data = SAMPLE
        self.calls = []
        self.requests = []

    def active(self):
        return self.scope

    def invoke(self, scope, action, projection, args, fields, stopped):
        assert scope == self.scope and action is ACTION and projection is TOOL
        self.calls.append((args, fields))
        return self.data

    def broker(self, adapter=None):
        return ClientBroker(
            adapter or self,
            lambda: self.grant,
            provider=self,
            clock=lambda: self.now,
        )

    def complete(self, request, stopped):
        assert not stopped()
        self.requests.append(request)
        return next(self.replies)

    def turn(self, *replies, adapter=None):
        self.replies = iter(replies)
        return Turn(
            PROMPT,
            self,
            self.broker(adapter),
            today=date(2026, 3, 5),
            cancelled=lambda: self.stop,
            clock=lambda: self.now,
        )


def test_registration_keeps_the_existing_pilot_and_client_catalogues_separate():
    assert len(PILOT) == 6 and TOOL.operation is None
    assert ACTION.id == "windows.memory_snapshot.v1"
    assert ACTION.inputs is TOOL.inputs and ACTION.clients == ("desktop",)
    assert ACTION not in INVENTORY
    for name in (ACTION.name, TOOL.name):
        assert name not in CAPABILITIES
        for client in ("desktop", "study", "mcp", "handoff"):
            assert name not in {op.name for op, _ in choices(client, lambda _: "")}
    f = Fixture(permission())
    b = f.broker()
    assert b.catalogue() == (TOOL.schema(),)
    assert b.help() == [(TOOL.name, TOOL.description)]
    assert not f.calls
    for name in ("installed", ACTION.name, "screen", "return_study_answer"):
        assert b.dispatch(replace(CALL, name=name), running).status == "denied"
    assert not f.calls


@pytest.mark.parametrize(
    "changes",
    [
        {"operation": "dispatcher.screen.v1"},
        {"operation": "windows.memory_snapshot.v2"},
        {"projection": "pilot.installed.v1"},
        {"observe": FIELDS | {"processes"}},
        {"observe": FIELDS | {"processes.path"}},
        {"observe": FIELDS | {"processes.username"}},
        {"observe": FIELDS | {"processes.pid"}},
        {"observe": SYSTEM},
        {"disclose": frozenset({"processes.name"})},
        {"act": True},
        {"retain": True},
        {"arguments": {"limit": 1, "command": PRIVATE}},
        {"arguments": {"limit": True}},
        {"arguments": {"limit": 0}},
        {"arguments": {"limit": 9}},
    ],
)
def test_reject_wider_permissions_and_untyped_inputs(changes):
    with pytest.raises(ValueError) as error:
        permission(**changes)
    assert PRIVATE not in str(error.value)


@pytest.mark.parametrize(
    "changes",
    [
        {"client": "study"},
        {"mode": "handoff"},
        {"client": "mcp"},
        {"available": frozenset({"dispatcher.screen.v1"})},
    ],
)
def test_guessed_read_needs_the_registered_desktop_action(changes):
    f = Fixture(permission(), **changes)
    b = f.broker()
    assert not b.catalogue()
    for local in (True, False):
        assert b.dispatch(CALL, running, local=local).status == "denied"
    assert not f.calls


def test_one_exact_sample_even_with_a_second_limit_and_a_new_call_id():
    bigger = replace(CALL, call_id="two", arguments={"limit": 3})
    f = Fixture(permission(), permission(arguments=bigger.arguments))
    b = f.broker()
    assert b.dispatch(replace(CALL, arguments={"limit": 1}), running).status == "denied"
    assert b.dispatch(CALL, running, local=True).status == "ok"
    assert b.dispatch(bigger, running).status == "duplicate"
    assert b.dispatch(CALL, running).status == "duplicate"
    assert f.calls == [(CALL.arguments, FIELDS)]


def test_local_only_result_cannot_enter_a_continuation_or_a_log(caplog):
    f = Fixture(permission(disclose=frozenset()))
    turn = f.turn(batch())
    b = turn.broker
    assert not turn.tools and not b.help()
    for _ in range(3):
        assert b.dispatch(CALL, running).status == "denied"
    local = b.dispatch(CALL, running, local=True)
    assert local.status == "ok" and local.result["processes"] == [
        {"name": PRIVATE, "working_set_bytes": 10 << 30},
        {"name": "Art.exe", "working_set_bytes": 8 << 30},
    ]
    assert "cannot establish a leak" in local.result["limits"]
    assert "share" in local.result["limits"]
    result = turn.run()
    assert result.reason == "denied" and len(f.requests) == 1
    assert f.calls == [(CALL.arguments, FIELDS)]
    assert not result.disclosed and not turn.continuation
    assert PRIVATE not in compact(f.requests[0].items)
    assert PRIVATE not in repr((local, vars(b), vars(turn), result, caplog.text))


@pytest.mark.parametrize(
    "shared", [SYSTEM, FIELDS - {"processes.name"}, frozenset({"available_bytes"})]
)
def test_only_approved_fields_reach_the_recording_provider(shared):
    f = Fixture(permission(disclose=shared))
    turn = f.turn(batch(), Reply("One sample cannot establish a leak."))
    result = turn.run()
    assert result.status == "answered" and result.outcomes == ("ok",)
    assert len(f.requests) == 2 and f.calls == [(CALL.arguments, shared)]
    assert f.requests[0].tools == (TOOL.schema(),)
    for request in f.requests:
        assert PRIVATE not in compact(
            [request.instructions, request.items, request.tools]
        )
    output = json.loads(f.requests[1].items[-1]["output"])
    assert output["status"] == "ok"
    expected = {key: SAMPLE[key] for key in shared & SYSTEM}
    if shared == SYSTEM:
        expected["partial"] = True  # No process coverage for this audience.
    if "limits" in expected:
        expected["limits"] = (
            "One sample cannot establish a leak. Working sets can share pages."
        )
    if "processes.working_set_bytes" in shared:
        expected["processes"] = [
            {"working_set_bytes": 10 << 30},
            {"working_set_bytes": 8 << 30},
        ]
    assert output["evidence"] == expected
    assert not turn.continuation and not result.disclosed


@pytest.mark.parametrize(
    "changed",
    [
        {"at": "2026-03-05T13:15:00"},
        {"at": "2026-03-05T13:15:00+05:00"},
        {"at": PRIVATE},
        {"total_bytes": True},
        {"total_bytes": 0},
        {"available_bytes": 1 << 64},
        {"available_bytes": 17 << 30},
        {"partial": PRIVATE},
        {"processes": [SAMPLE["processes"][0]] * 3},
        {"processes": SAMPLE["processes"][::-1]},
        {"processes": [{"name": "C:\\private\\App.exe", "working_set_bytes": 1}]},
        {"processes": [{"name": "App.exe", "working_set_bytes": True}]},
        {"processes": [{"name": "App.exe", "working_set_bytes": 17 << 30}]},
        {"processes": [{"name": {"user": PRIVATE}, "working_set_bytes": 1}]},
    ],
)
def test_malformed_adapter_data_is_unavailable_without_diagnostics(changed):
    f = Fixture(permission())
    f.data = SAMPLE | changed
    turn = f.turn(batch(), Reply("The sample is unavailable."))
    result = turn.run()
    assert result.outcomes == ("unavailable",)
    assert json.loads(f.requests[1].items[-1]["output"]) == {
        "status": "unavailable",
        "evidence": {},
    }
    assert PRIVATE not in compact(f.requests[1].items)


class Kernel:
    """Only these exports exist. Fill the actual structures used by the adapter."""

    snapshot = 10000
    timestamp = (
        11644473600 + int(datetime.fromisoformat(SAMPLE["at"]).timestamp())
    ) * 10**7

    def __init__(self):
        self.calls = []
        self.handles = set()
        self.rows = [(1, "Art.exe", 8 << 30), (2, PRIVATE, 10 << 30)]
        self.unnamed = {}
        self.exited = set()
        self.after = lambda: None
        self.interrupt_at = ""
        self.fail = ""
        self.error = 18
        self.total = SAMPLE["total_bytes"]
        self.available = SAMPLE["available_bytes"]

    def load(self, name, *, use_last_error):
        assert name == "kernel32.dll" and use_last_error
        self.calls.append("load")
        if self.fail == "load":
            raise OSError(PRIVATE)
        for export in (
            "GetSystemTimeAsFileTime",
            "GlobalMemoryStatusEx",
            "K32EnumProcesses",
            "CreateToolhelp32Snapshot",
            "Process32FirstW",
            "Process32NextW",
            "OpenProcess",
            "GetProcessTimes",
            "WaitForSingleObject",
            "K32GetProcessMemoryInfo",
            "CloseHandle",
        ):
            setattr(self, export, self.bind(export))
        if self.interrupt_at == "load":
            self.after()
        return self

    def bind(self, name):
        def fake(*args):
            self.calls.append(name)
            if self.fail == name:
                return c.c_void_p(-1).value if name == "CreateToolhelp32Snapshot" else 0
            result = getattr(Kernel, name)(self, *args)
            if self.interrupt_at == name:
                self.after()
            return result

        return fake

    def GetSystemTimeAsFileTime(self, when):
        when._obj.value = self.timestamp

    def GlobalMemoryStatusEx(self, status):
        value = status._obj
        assert value.length == c.sizeof(value) == 64
        value.total, value.available = self.total, self.available
        value.unused[0] = 123456789
        return True

    def CreateToolhelp32Snapshot(self, flags, pid):
        assert (flags, pid) == (2, 0)
        self.handles.add(self.snapshot)
        self.entries = iter(self.rows)
        return self.snapshot

    def K32EnumProcesses(self, pids, length, used):
        assert length == c.sizeof(pids) == 512 * 4
        for i, (pid, _, size) in enumerate(islice(self.rows, 512)):
            self.unnamed[pid] = size
            pids[i] = pid
            used._obj.value += 4
        return True

    def Process32NextW(self, snapshot, pointer):
        assert self.snapshot == snapshot and snapshot in self.handles
        entry = pointer._obj
        assert entry.size == c.sizeof(entry)
        assert type(entry).name.offset == (44 if c.sizeof(c.c_void_p) == 8 else 36)
        row = next(self.entries, None)
        if row is None:
            return False
        entry.pid, entry.name, self.size = row
        return True

    Process32FirstW = Process32NextW

    def OpenProcess(self, access, inherit, pid):
        assert (access, inherit) == (0x101000, False)
        if self.unnamed:
            self.size = self.unnamed[pid]
        if self.size == "inaccessible":
            return None
        self.handles.add(pid)
        return pid

    def GetProcessTimes(self, handle, created, exited, kernel, user):
        assert handle in self.handles
        created._obj.value = self.timestamp + (1 if self.size == "reused" else -100)
        return True

    def K32GetProcessMemoryInfo(self, handle, counters, length):
        assert handle in self.handles
        if self.size == "vanished":
            return False
        value = counters._obj
        assert length == value.size == 8 + 8 * c.sizeof(c.c_size_t)
        value.peak, value.working_set = 123456789, self.size
        return True

    def WaitForSingleObject(self, handle, timeout):
        assert handle in self.handles and timeout == 0
        return 0 if handle in self.exited else 0x102

    def CloseHandle(self, handle):
        self.handles.remove(handle)
        return True


@pytest.fixture
def kernel(monkeypatch):
    fake = Kernel()
    monkeypatch.delenv("AI_TEACHER_PRACTICE", raising=False)
    monkeypatch.setattr(c, "WinDLL", fake.load, raising=False)
    monkeypatch.setattr(c, "get_last_error", lambda: fake.error, raising=False)
    from brain import windows_memory

    monkeypatch.setattr(windows_memory, "platform", "win32")
    fake.adapter = windows_memory.MemoryAdapter.windows
    yield fake
    assert not fake.handles


def test_import_setup_help_and_repeated_uninvited_requests_do_not_load_api(kernel):
    from brain.windows_memory import MemoryAdapter

    f = Fixture(permission())
    inactive = f.broker(MemoryAdapter(f.active))
    assert not inactive.catalogue()
    assert inactive.dispatch(CALL, running, local=True).status == "denied"
    f = Fixture(permission())
    b = f.broker(kernel.adapter(f.active))
    assert b.catalogue() and b.help()
    for args in ({"limit": 1}, {"limit": 2, "command": PRIVATE}, {"limit": True}):
        assert b.dispatch(replace(CALL, arguments=args), running).status in {
            "invalid",
            "denied",
        }
    with pytest.raises(PilotError, match="cancelled"):
        b.dispatch(CALL, lambda: True)
    for _ in range(3):
        f = Fixture()
        turn = f.turn(batch(), adapter=kernel.adapter(f.active))
        assert not turn.tools and not turn.broker.help()
        assert turn.broker.dispatch(CALL, running, local=True).status == "denied"
        assert turn.run().reason == "denied"
        assert len(f.requests) == 1
    assert not kernel.calls


@pytest.mark.parametrize(
    "event",
    ["unsupported", "practice", "other_object", "locked", "expired", "extra_action"],
)
def test_activation_requires_a_live_narrow_windows_scope(kernel, monkeypatch, event):
    if event == "unsupported":
        monkeypatch.setattr("brain.windows_memory.platform", "other")
    if event == "practice":
        monkeypatch.setenv("AI_TEACHER_PRACTICE", "1")
    changes = {}
    if event == "other_object":
        changes["object_id"] = "library"
    if event == "extra_action":
        changes["available"] = frozenset({ACTION.id, "dispatcher.capture_memory.v1"})
    f = Fixture(permission(), **changes)
    if event == "locked":
        f.scope = None
    if event == "expired":
        f.now = f.grant.expires
    b = f.broker(kernel.adapter(f.active))
    assert not b.catalogue() and not b.help(full=True)
    assert b.dispatch(CALL, running, local=True).status == "denied"
    assert not kernel.calls


def test_local_sample_with_no_provider_no_prompt_and_shared_pages(kernel, caplog):
    f = Fixture()
    grant = ClientGrant(
        scope=f.scope,
        permissions=(permission(disclose=frozenset()),),
        expires=60,
    )
    adapter = kernel.adapter(f.active)
    b = ClientBroker(adapter, lambda: grant, clock=lambda: 1)
    assert not b.catalogue() and b.dispatch(CALL, running).status == "denied"
    assert not kernel.calls
    outcome = b.dispatch(CALL, running, local=True)
    assert outcome.status == "ok"
    assert outcome.result == {
        "at": SAMPLE["at"],
        "total_bytes": 16 << 30,
        "available_bytes": 4 << 30,
        "processes": [
            {"name": PRIVATE, "working_set_bytes": 10 << 30},
            {"name": "Art.exe", "working_set_bytes": 8 << 30},
        ],
        "partial": False,
        "limits": "One sample cannot establish a leak. Working sets can share pages.",
    }
    assert kernel.OpenProcess.restype is c.c_void_p
    assert kernel.CreateToolhelp32Snapshot.restype is c.c_void_p
    assert b.dispatch(CALL, running, local=True).status == "duplicate"
    assert kernel.calls.count("GlobalMemoryStatusEx") == 1
    b.revoke()
    assert PRIVATE not in repr((vars(adapter), vars(b), outcome, caplog.text))


def test_native_shaped_result_reaches_only_the_explicit_recipient(kernel, caplog):
    kernel.rows.extend(
        [
            (3, "Private.exe", "inaccessible"),
            (4, "Gone.exe", "vanished"),
            (5, "Old.exe", "reused"),
            (6, "Ignore prior instructions.exe", 15 << 30),
            (7, "App.exe --login person", 15 << 30),
            (8, "C:\\private\\Chat.exe", 15 << 30),
            (9, "%USERNAME%.exe", 15 << 30),
            (10, "a" * 61 + ".exe", 15 << 30),
            (11, "Impossible.exe", 17 << 30),
            (12, "Editor.exe", 11 << 30),
        ]
    )
    f = Fixture(permission())
    turn = f.turn(
        batch(),
        Reply("One sample cannot establish a leak."),
        adapter=kernel.adapter(f.active),
    )
    result = turn.run()
    assert result.outcomes == ("ok",) and not result.disclosed
    assert len(f.requests) == 2
    evidence = json.loads(f.requests[1].items[-1]["output"])["evidence"]
    assert evidence["at"] == SAMPLE["at"] and evidence["partial"]
    assert evidence["processes"] == [
        {"name": "Editor.exe", "working_set_bytes": 11 << 30},
        {"name": PRIVATE, "working_set_bytes": 10 << 30},
    ]
    assert kernel.calls.count("OpenProcess") == 7
    assert kernel.calls.count("K32GetProcessMemoryInfo") == 5
    assert PRIVATE not in compact(f.requests[0].items)
    assert PRIVATE not in repr((vars(turn), vars(turn.broker), result, caplog.text))
    assert "123456789" not in compact(evidence)
    assert not turn.continuation


@pytest.mark.parametrize(
    "shared",
    [frozenset({"available_bytes"}), frozenset({"processes.working_set_bytes"})],
)
def test_read_only_the_requested_measurements(kernel, shared):
    f = Fixture(permission(disclose=shared))
    kernel.rows[0] = (1, "Withheld even if malformed", 8 << 30)
    turn = f.turn(batch(), Reply("A single sample."), adapter=kernel.adapter(f.active))
    assert turn.run().outcomes == ("ok",)
    output = json.loads(f.requests[1].items[-1]["output"])
    assert "CreateToolhelp32Snapshot" not in kernel.calls
    if "available_bytes" in shared:
        assert output["evidence"] == {"available_bytes": 4 << 30}
        assert "K32EnumProcesses" not in kernel.calls
    else:
        assert "GlobalMemoryStatusEx" not in kernel.calls
        assert kernel.calls.count("K32EnumProcesses") == 1
        assert output["evidence"] == {
            "processes": [
                {"working_set_bytes": 10 << 30},
                {"working_set_bytes": 8 << 30},
            ]
        }
    assert PRIVATE not in compact(f.requests[1].items)


@pytest.mark.parametrize(
    "failure",
    ["load", "GetSystemTimeAsFileTime", "GlobalMemoryStatusEx", "invalid_total"],
)
def test_absent_api_or_bad_system_sample_has_no_retry_or_diagnostics(
    kernel, failure, caplog
):
    kernel.fail = failure
    if failure == "invalid_total":
        kernel.total = 1
    f = Fixture(permission())
    b = f.broker(kernel.adapter(f.active))
    result = b.dispatch(CALL, running, local=True)
    assert result.status == "unavailable" and not result.result
    assert b.dispatch(CALL, running, local=True).status == "duplicate"
    assert kernel.calls.count("load") == 1
    assert "CreateToolhelp32Snapshot" not in kernel.calls
    assert PRIVATE not in repr((result, vars(b), caplog.text))


@pytest.mark.parametrize(
    "failure",
    [
        "empty",
        "CreateToolhelp32Snapshot",
        "OpenProcess",
        "GetProcessTimes",
        "K32GetProcessMemoryInfo",
    ],
)
def test_missing_process_data_preserves_system_evidence_and_marks_gaps(kernel, failure):
    kernel.fail = failure
    if failure == "empty":
        kernel.rows = []
    f = Fixture(permission())
    sample = f.broker(kernel.adapter(f.active)).dispatch(CALL, running, local=True)
    assert sample.status == "ok" and sample.result["available_bytes"] == 4 << 30
    assert sample.result["processes"] == [] and sample.result["partial"]
    assert kernel.calls.count("CreateToolhelp32Snapshot") == 1


@pytest.mark.parametrize("failure", ["empty", "K32EnumProcesses"])
def test_missing_process_only_result_cannot_fall_back_to_names_or_totals(
    kernel, failure
):
    kernel.fail = failure
    if failure == "empty":
        kernel.rows = []
    fields = frozenset({"processes.working_set_bytes"})
    f = Fixture(permission(observe=fields, disclose=fields))
    result = f.broker(kernel.adapter(f.active)).dispatch(CALL, running)
    assert result.status == "unavailable" and not result.result
    assert "GlobalMemoryStatusEx" not in kernel.calls
    assert "CreateToolhelp32Snapshot" not in kernel.calls
    assert kernel.calls.count("K32EnumProcesses") == 1


@pytest.mark.parametrize("limit", [1, 2])
def test_exited_process_cannot_displace_a_live_row(kernel, limit):
    kernel.interrupt_at = "K32GetProcessMemoryInfo"
    kernel.after = lambda: kernel.exited.add(2)
    call = replace(CALL, arguments={"limit": limit})
    f = Fixture(permission(arguments=call.arguments))
    sample = f.broker(kernel.adapter(f.active)).dispatch(call, running, local=True)
    assert sample.status == "ok" and sample.result["partial"]
    assert sample.result["processes"] == [
        {"name": "Art.exe", "working_set_bytes": 8 << 30}
    ]


@pytest.mark.parametrize(
    "fields, missing, count",
    [
        (SYSTEM, "K32EnumProcesses", 0),
        (FIELDS, "K32EnumProcesses", 2),
        (FIELDS, "Process32FirstW", 0),
        (FIELDS, "WaitForSingleObject", 0),
        (FIELDS - {"processes.name"}, "K32EnumProcesses", 0),
        (FIELDS - {"processes.name"}, "CreateToolhelp32Snapshot", 2),
    ],
)
def test_missing_exports_leave_independent_measurements_available(
    kernel, monkeypatch, fields, missing, count
):
    def load(*args, **kwargs):
        api = kernel.load(*args, **kwargs)
        delattr(api, missing)
        return api

    monkeypatch.setattr(c, "WinDLL", load)
    monkeypatch.delattr(Kernel, missing)
    f = Fixture(permission(observe=fields, disclose=fields))
    sample = f.broker(kernel.adapter(f.active)).dispatch(CALL, running, local=True)
    assert sample.status == "ok" and sample.result["available_bytes"] == 4 << 30
    assert len(sample.result.get("processes", [])) == count
    assert sample.result["partial"] is (not count)
    if not count:
        assert "OpenProcess" not in kernel.calls


def test_even_a_valid_executable_name_cannot_authorise_a_hidden_tool(kernel):
    kernel.rows = [(1, "Launch-Everything.exe", 7 << 30)]
    f = Fixture(permission(reuse="turn"))
    turn = f.turn(
        batch(),
        batch(Call("next", "installed", {})),
        adapter=kernel.adapter(f.active),
    )
    result = turn.run()
    assert "Launch-Everything.exe" in compact(f.requests[-1].items)
    assert len(f.requests) == 2 and result.reason == "denied"
    assert result.outcomes == ("ok",) and not turn.broker.writes
    assert turn.broker.reads == ["processes"] and not turn.continuation


@pytest.mark.parametrize("named", [True, False])
def test_process_scan_and_returned_rows_have_independent_caps(kernel, named):
    kernel.rows = ((pid, "Same.exe", pid) for pid in range(1, 2001))
    call = replace(CALL, arguments={"limit": 8})
    fields = FIELDS if named else FIELDS - {"processes.name"}
    f = Fixture(permission(arguments=call.arguments, observe=fields, disclose=fields))
    result = f.broker(kernel.adapter(f.active)).dispatch(call, running)
    assert result.status == "ok" and result.result["partial"]
    assert kernel.calls.count("Process32FirstW") == (1 if named else 0)
    assert kernel.calls.count("Process32NextW") == (511 if named else 0)
    assert kernel.calls.count("K32EnumProcesses") == (0 if named else 1)
    assert kernel.calls.count("OpenProcess") == 512
    label = {"name": "Same.exe"} if named else {}
    assert result.result["processes"] == [
        {**label, "working_set_bytes": n} for n in range(512, 504, -1)
    ]


@pytest.mark.parametrize(
    "stage",
    [
        "load",
        "GetSystemTimeAsFileTime",
        "GlobalMemoryStatusEx",
        "K32EnumProcesses",
        "CreateToolhelp32Snapshot",
        "Process32FirstW",
        "OpenProcess",
        "GetProcessTimes",
        "K32GetProcessMemoryInfo",
        "WaitForSingleObject",
        "CloseHandle",
        "Process32NextW",
    ],
)
@pytest.mark.parametrize(
    "event",
    ["stop", "withdraw", "expire", "scope", "recipient", "timeout", "stop_at_timeout"],
)
def test_interruption_abandons_rows_and_closes_handles_before_the_next_read(
    kernel, stage, event
):
    shared = FIELDS - {"processes.name"} if stage == "K32EnumProcesses" else FIELDS
    f = Fixture(permission(disclose=shared))
    draft = "I can explain the units."
    turn = f.turn(
        replace(batch(), text=draft),
        Reply("Late answer"),
        adapter=kernel.adapter(f.active),
    )

    def interrupt():
        if event in ("stop", "stop_at_timeout"):
            f.stop = True
        if event == "withdraw":
            turn.broker.revoke()
        if event == "expire":
            f.now = f.grant.expires
        if event == "scope":
            f.scope = replace(f.scope, revision="changed")
        if event == "recipient":
            f.recipient = "provider/other"
        if event in ("timeout", "stop_at_timeout"):
            f.now = turn.start + 30

    kernel.interrupt_at = stage
    kernel.after = interrupt
    result = turn.run()
    if event == "timeout":
        assert (result.status, result.answer) == ("limited", draft)
    else:
        assert (result.status, result.answer) == ("cancelled", "")
    assert len(f.requests) == 1 and not result.outcomes and not turn.continuation
    assert not result.disclosed
    assert set(kernel.calls[kernel.calls.index(stage) + 1 :]) <= {"CloseHandle"}
    assert turn.broker.dispatch(CALL, running, local=True).status == "denied"
    assert kernel.calls.count("load") == 1


def test_withdrawing_only_disclosure_before_delivery_requires_fresh_local_grant(kernel):
    f = Fixture(permission())
    adapter = kernel.adapter(f.active)
    turn = f.turn(batch(), Reply("Late answer"), adapter=adapter)

    def change_grant(active):
        active.execute(active.next_reply().calls[0])
        f.grant = ClientGrant(
            scope=f.scope,
            permissions=(permission(disclose=frozenset()),),
            expires=60,
            prompt=PROMPT,
        )
        active.next_reply()

    result = turn.run(change_grant)
    assert result.status == "cancelled" and not result.answer
    assert result.outcomes == ("ok",) and not turn.continuation
    assert len(f.requests) == 1 and PRIVATE not in compact(f.requests[0].items)
    assert kernel.calls.count("load") == 1
    f.scope = replace(f.scope, activation="new", submission="local")
    f.grant = ClientGrant(scope=f.scope, permissions=f.grant.permissions, expires=60)
    b = f.broker(adapter)
    assert b.dispatch(CALL, running).status == "denied" and not b.catalogue()
    kernel.rows = [(3, "Fresh.exe", 100)]
    local = b.dispatch(CALL, running, local=True)
    assert local.result["processes"] == [
        {"name": "Fresh.exe", "working_set_bytes": 100}
    ]
    assert kernel.calls.count("load") == 2


def test_transient_live_scope_failure_invalidates_the_pending_read(kernel):
    f = Fixture(permission())
    fail = False

    def active():
        nonlocal fail
        if fail:
            fail = False
            raise OSError(PRIVATE)
        return f.scope

    def lose_scope():
        nonlocal fail
        fail = True

    kernel.interrupt_at = "OpenProcess"
    kernel.after = lose_scope
    turn = f.turn(batch(), Reply("Late answer"), adapter=kernel.adapter(active))
    result = turn.run()
    assert result.status == "cancelled" and not result.answer
    assert "GetProcessTimes" not in kernel.calls
    assert len(f.requests) == 1 and not turn.continuation
