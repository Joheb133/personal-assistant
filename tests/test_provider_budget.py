"""Disposable inference allowances, with no account, network or device."""

import pytest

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
