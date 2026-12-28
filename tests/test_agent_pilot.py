import json

import httpx
import pytest

from brain.agent_cases import CASES
from brain.agent_plan import PlanProvider
from brain.agent_types import PilotError, Reply
from scripts.agent_pilot import compare, probe_passed, summary, trial


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")


def test_only_successful_probe_is_accepted(tmp_path):
    path = tmp_path / "probe.json"
    assert not probe_passed(None) and not probe_passed(path)
    ok = {"outcome": "passed", "requests": 2, "reads": 1}
    for fail in ({"outcome": "skipped"}, {**ok, "requests": 3}, {**ok, "reads": 0}):
        path.write_text(json.dumps({"offline": ok, "plan": fail}))
        assert not probe_passed(path)
    path.write_text(json.dumps({"offline": ok, "plan": ok}))
    assert probe_passed(path)


def test_all_replayed_outcomes_in_temporary_storage():
    rows = [trial(case) for case in CASES]
    assert summary(rows)["passed"] == len(rows) == 25
    assert sum(r["records"] for r in rows) == 2
    assert all(
        not r["reads"] for r in rows if r["id"].endswith(("denied", "interrupted"))
    )
    assert "Sirius" not in json.dumps(rows)


class FixtureProvider:
    def __init__(self, error=False):
        self.requests = 0
        self.remaining = 4
        self.stats = []
        self.called = []
        self.error = error

    def complete(self, request, stopped):
        self.requests += 1
        self.remaining -= 1
        self.stats.append({"input_bytes": 150})
        self.called.append(request)
        if self.error:
            raise PilotError("rate_limit")
        return Reply("I don't have evidence to answer.")


def test_comparison_never_feeds_model_rubric_or_retries(monkeypatch):
    monkeypatch.setattr(
        "scripts.agent_pilot.replay", lambda c: pytest.fail("scripted path")
    )
    provider = FixtureProvider()
    rows = compare(provider)
    assert provider.requests == len(rows) == 4
    for original, candidate in zip(
        provider.called[::2], provider.called[1::2], strict=True
    ):
        assert original.items == candidate.items
        assert not original.tools and candidate.tools
        assert (
            "@suggest" in original.instructions
            and "@suggest" not in candidate.instructions
        )
        assert "Tulip" not in str(candidate) and "Fresco" not in str(candidate)
    assert len(compare(FixtureProvider(error=True))) == 1


def test_baseline_keeps_review_inert_and_out_of_speech():
    provider = FixtureProvider()
    provider.complete = lambda *_: Reply(
        'I can check.\\n@suggest{"actions":[{"name":"recall","args":{"query":"light"}}]}'
    )
    row = trial(CASES[0], provider=provider, legacy=True)
    assert row["reviews"] == 1 and not row["records"] and not row["passed"]


def test_tighter_input_limit_rejects_both_comparison_routes_locally(monkeypatch):
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", "128")
    provider = PlanProvider(
        max_requests=2,
        transport=httpx.MockTransport(lambda _: pytest.fail("over-limit dispatch")),
    )
    for legacy in (True, False):
        row = trial(CASES[0], provider=provider, legacy=legacy)
        assert row["reason"] == "context_limit"
    assert not provider.requests and not provider.stats
