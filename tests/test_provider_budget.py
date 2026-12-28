"""Disposable inference allowances, with no account, network or device."""

from io import BytesIO
from threading import Event
from unittest.mock import Mock

import pytest

from brain.live_session import LocalChat
from brain.plan_chat import PlanChat
from brain.provider_budget import BudgetError, ProviderBudget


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
