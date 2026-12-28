"""Disposable inference allowances, with no account, network or device."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from threading import Event
from unittest.mock import Mock

import httpx
import pytest

from brain.agent_plan import PlanProvider
from brain.agent_types import PilotError, Request
from brain.live_session import LocalChat
from brain.plan_chat import PlanChat
from brain.provider_budget import BudgetError, ProviderBudget


@pytest.mark.parametrize("pilot", [False, True])
@pytest.mark.parametrize("stage", ["runner", "http"])
def test_cancel_during_async_setup_preserves_last_request(monkeypatch, pilot, stage):
    stop = Event()
    send = Mock(side_effect=AssertionError("unexpected dispatch"))
    transport = httpx.MockTransport(send)

    class Runner(asyncio.Runner):
        def __enter__(self):
            runner = super().__enter__()
            if stage == "runner":
                stop.set()
            return runner

    class Client(httpx.AsyncClient):
        def __init__(self, **options):
            super().__init__(**{**options, "transport": transport})

        async def __aenter__(self):
            client = await super().__aenter__()
            if stage == "http":
                stop.set()
            return client

    monkeypatch.setattr(asyncio, "Runner", Runner)
    monkeypatch.setattr(httpx, "AsyncClient", Client)
    if pilot:
        provider = PlanProvider(max_requests=1, transport=transport)
        request = Request("Answer.", ({"role": "user", "content": "Fixture"},), ())
        with pytest.raises(PilotError, match="cancelled"):
            provider.complete(request, stop.is_set)
        assert not provider.stats
    else:
        budget = ProviderBudget(plan=True, max_requests=1)
        provider = PlanChat(Mock(), "account", "model", budget=budget)
        provider.store.token.return_value = "fixture"
        assert not list(provider.stream("Fixture", (), None, stop))
    assert stop.is_set()
    send.assert_not_called()
    assert provider.budget.requests == provider.budget.input_bytes == 0
    assert provider.budget.remaining == 1


def test_cancelled_metadata_check_does_not_block_replacement(monkeypatch):
    budget = ProviderBudget(plan=False, max_requests=1)
    chat = LocalChat("text", budget=budget)
    stop, checking, release = Event(), Event(), Event()
    old, new = Mock(), Mock()
    response = BytesIO(b'{"message":{"content":"Replacement"},"done":true}\n')
    response.status = 200
    new.getresponse.return_value = response

    def connect(_image):
        if not checking.is_set():
            checking.set()
            assert release.wait(5)
            return old, False
        return new, False

    monkeypatch.setattr(chat, "_checked_connection", connect)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(list, chat.stream("old", (), None, stop))
        try:
            assert checking.wait(3) and not budget.remaining
            stop.set()
            assert list(chat.stream("new", (), None, Event())) == ["Replacement"]
            assert not first.done()
        finally:
            release.set()
        assert first.result() == []
    old.request.assert_not_called()
    old.close.assert_called_once()
    assert new.request.call_count == budget.requests == 1


def test_cancelled_reservation_cannot_dispatch_or_release_a_replacement():
    budget = ProviderBudget(plan=True, max_requests=1)
    stop = Event()
    first = budget.reserve(stopped=stop)
    stop.set()
    with pytest.raises(BudgetError, match="request limit"):
        budget.dispatch(first, b"{}")
    with budget.reserve() as replacement:
        first.release()
        assert not budget.remaining
        budget.dispatch(replacement, b"{}")
    assert budget.requests == 1 and not budget.remaining


def test_unspent_reservations_release_once_and_never_cross_sessions():
    budget = ProviderBudget(plan=True, max_requests=2)
    other = ProviderBudget(plan=True, max_requests=1)
    first, second = budget.reserve_many(2)
    assert not budget.remaining and not budget.requests
    with pytest.raises(BudgetError, match="request limit"):
        budget.reserve()
    with pytest.raises(BudgetError, match="request limit"):
        other.dispatch(first, b"{}")
    first.release()
    first.release()
    assert budget.remaining == other.remaining == 1
    with pytest.raises(BudgetError, match="request limit"):
        budget.dispatch(first, b"{}")
    with second:
        budget.dispatch(second, b"{}")
    with pytest.raises(BudgetError, match="request limit"):
        budget.dispatch(second, b"{}")
    assert budget.requests == budget.remaining == 1
    assert budget.input_bytes == 2
    assert budget.known_charge_cents is None


def test_launch_limits_can_only_reduce_a_grant_and_never_imply_free_plan_usage(
    monkeypatch,
):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "500")
    monkeypatch.setenv("AI_TEACHER_MAX_SPEND_CENTS", "0")
    local = ProviderBudget(plan=False, max_requests=2)
    plan = ProviderBudget(plan=True, max_requests=2)
    assert local.known_charge_cents == 0 and local.remaining == 2
    with pytest.raises(BudgetError, match="cannot be capped"):
        plan.reserve()
    assert plan.known_charge_cents is None and not plan.remaining


@pytest.mark.parametrize("value", ["-1", "unknown", "nan", "", "1.5"])
def test_malformed_launch_limits_disable_generation_only(monkeypatch, value):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", value)
    budget = ProviderBudget(plan=False)
    assert budget.remaining == 0
    with pytest.raises(BudgetError, match="Invalid model limits"):
        budget.reserve()


def test_local_checks_context_before_connecting_and_counts_optional_preload(
    monkeypatch,
):
    budget = ProviderBudget(plan=False, max_requests=1)
    text = LocalChat("text", budget=budget)
    vision = LocalChat("vision", budget=budget)
    conn = Mock()
    answer = BytesIO(b'{"done":true}')
    answer.status = 200
    conn.getresponse.return_value = answer
    connect = Mock(return_value=(conn, False))
    monkeypatch.setattr(LocalChat, "_checked_connection", connect)
    with pytest.raises(BudgetError, match="context limit"):
        list(text.stream("🙂" * 8192, (), None, Event()))
    connect.assert_not_called()
    text.preload(Event())
    with pytest.raises(BudgetError, match="request limit"):
        list(vision.stream("Question", (), b"frame", Event()))
    assert connect.call_count == conn.request.call_count == budget.requests == 1


def test_a_local_allowance_cannot_be_substituted_for_plan_access():
    with pytest.raises(BudgetError):
        PlanChat(Mock(), "account", "model", budget=ProviderBudget(plan=False))
    with pytest.raises(BudgetError):
        LocalChat("local", budget=ProviderBudget(plan=True))
