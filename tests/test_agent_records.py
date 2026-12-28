"""Evidence for a reviewed, attributed save in a disposable vault only."""

from datetime import datetime, timedelta, timezone

import pytest

from brain import memory
from brain.agent_policy import Broker, Decision, Grant
from brain.agent_sources import Sources
from brain.agent_types import Call, PilotError
from brain.memory import MemoryService

LOCAL = timezone(timedelta(hours=3))
NOW = datetime(2026, 3, 5, 23, 45, tzinfo=LOCAL)
DRAFT = {
    "title": "Practice: folding",
    "body": "Try folding a tetrahedron.",
    "due": "2026-03-06",
}


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    with Sources(tmp_path, (), (), (), NOW) as src:
        yield src


def broker(src, review, clock=lambda: 1):
    grant = Grant(
        owner="fixture",
        recipient="synthetic",
        task="lesson",
        revision="r1",
        retain=True,
        act=True,
        disclose=frozenset({"tasks"}),
        expires=100,
    )
    return Broker(
        src, lambda: grant, review=review, clock=clock, turn_id="same-user-turn"
    )


def approve(preview):
    assert (
        preview.title,
        preview.body,
        preview.due,
        preview.recipient,
        preview.revision,
    ) == (DRAFT["title"], DRAFT["body"], DRAFT["due"], "synthetic", "r1")
    return Decision(preview.token, "yes")


def test_reviewed_save_reconciles_one_on_disk_record_after_lost_reply(
    fixture, tmp_path, monkeypatch
):
    decision = broker(fixture, approve)
    first = decision.dispatch(Call("one", "save_record", DRAFT), lambda: False)
    assert first.status == "verified"
    assert (
        decision.dispatch(Call("two", "save_record", DRAFT), lambda: False).status
        == "duplicate"
    )
    ref = first.result["ref"]
    assert fixture.saved() == [
        DRAFT | {"ref": ref, "kind": "task", "origin": "assistant"}
    ]

    # Reopen the store with only the Markdown and the durable intent receipt.
    # A new turn loop receiving a retry of the same interaction must not publish twice.
    store = fixture._records
    store.service.close()
    store.service.catalog.unlink()
    store.service = MemoryService(tmp_path / "vault", tmp_path / "trial.db", legacy={})

    def forbid(*args, **kwargs):
        pytest.fail(
            "A receipt already exists. Reconcile without making a second write."
        )

    monkeypatch.setattr(store.service, "_create", forbid)
    again = broker(fixture, approve).dispatch(
        Call("retry", "save_record", DRAFT), lambda: False
    )
    assert again == first
    paths = list((tmp_path / "vault").rglob("*.md"))
    assert len(paths) == 1
    assert DRAFT["body"] in paths[0].read_text(encoding="utf-8")
    midnight = NOW.replace(day=6, hour=0, minute=0)
    for at, due in ((midnight - timedelta(seconds=1), False), (midnight, True)):
        monkeypatch.setattr(memory, "now", lambda at=at: at)
        briefing = store.service.get_briefing()
        assert bool(briefing["due"]) is due
        if due:
            assert briefing["due"][0]["ref"] == ref


@pytest.mark.parametrize("published", [True, False])
def test_failure_at_publication_is_reconciled_without_repeat(
    fixture, monkeypatch, published
):
    service = fixture._records.service
    original = service._create
    attempts = []

    def interrupt(*args, **kwargs):
        attempts.append(1)
        if published:
            original(*args, **kwargs)
        raise OSError("Simulated lost reply")

    monkeypatch.setattr(service, "_create", interrupt)
    attempt = Call("one", "save_record", DRAFT)
    assert broker(fixture, approve).dispatch(attempt, lambda: False).status == "unknown"
    expected = "verified" if published else "unknown"
    assert broker(fixture, approve).dispatch(attempt, lambda: False).status == expected
    assert len(fixture.saved()) == int(published)
    assert len(attempts) == 1


@pytest.mark.parametrize(
    "choice", ["skip", "stale", "cancel", "timeout", "interrupted"]
)
def test_only_fresh_bound_approval_writes_a_task(fixture, choice):
    clock = [1]

    def review(prompt):
        if choice == "timeout":
            clock[0] += 61
        return Decision(
            "not-the-preview" if choice == "stale" else prompt.token,
            choice if choice in ("skip", "cancel") else "yes",
        )

    session = broker(fixture, review, lambda: clock[0])

    def submit():
        return session.dispatch(
            Call("one", "save_record", DRAFT),
            lambda: choice == "interrupted" and session.decisions == 1,
        )

    if choice in ("cancel", "timeout", "interrupted"):
        with pytest.raises(PilotError):
            submit()
    else:
        assert submit().status == "denied"
    assert not fixture.saved()


def test_receipt_rejects_reuse_for_different_record_or_time(fixture):
    args = DRAFT | {"operation_id": "trusted-op"}
    assert fixture.invoke("save_record", args)["status"] == "verified"
    for change in (
        {"title": "Another draft"},
        {"body": "Run the game"},
        {"due": "2026-03-07"},
    ):
        with pytest.raises(ValueError, match="Changed draft"):
            fixture.invoke("save_record", args | change)
    assert len(fixture.saved()) == 1
    for invalid in ("2026-03-05", "2026-02-31", "20260306", ""):
        with pytest.raises(ValueError):
            fixture.invoke(
                "save_record", args | {"operation_id": "other", "due": invalid}
            )
    assert len(fixture.saved()) == 1


def test_forged_operation_id_cannot_be_submitted_by_model(fixture):
    action = Call("attacker", "save_record", DRAFT | {"operation_id": "forged"})
    session = broker(fixture, approve)
    assert session.dispatch(action, lambda: False).status == "invalid"
    assert not session.decisions and not fixture.saved()
