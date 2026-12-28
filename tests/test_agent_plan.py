"""No account, network or personal data in any plan pilot regression."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from dataclasses import replace
from threading import Event
from unittest.mock import Mock

import httpx
import pytest

from brain import agent_plan
from brain.agent_cases import CASES
from brain.agent_plan import PlanProvider, authorised_luna
from brain.agent_types import Call, PilotError, Request
from brain.plan_auth import SCOPE, PlanError
from scripts import agent_probe
from scripts.agent_pilot import trial

CALL = {
    "type": "function_call",
    "id": "fc_1",
    "call_id": "call_1",
    "namespace": "jarvis",
    "name": "read_label",
    "arguments": "{}",
    "status": "completed",
}

REQUEST = Request(
    "Answer briefly.",
    ({"role": "user", "content": "Synthetic prompt"},),
    (agent_probe._LOOKUP,),
)


def message(text):
    return {
        "type": "message",
        "role": "assistant",
        "id": "msg",
        "content": [{"type": "output_text", "text": text}],
    }


def completed(*output):
    return {
        "type": "response.completed",
        "response": {
            "id": "r",
            "status": "completed",
            "output": output,
            "usage": {
                "input_tokens": 10,
                "output_tokens": 5,
                "total_tokens": 15,
                "junk": "private",
            },
        },
    }


def sse(*events):
    return httpx.Response(
        200,
        text="".join(
            "data: " + (evt if isinstance(evt, str) else json.dumps(evt)) + "\r\n\r\n"
            for evt in events
        ),
    )


def transport(*events, limit=1):
    return PlanProvider(
        max_requests=limit, transport=httpx.MockTransport(lambda _: sse(*events))
    )


def complete(provider, request=REQUEST):
    return provider.complete(request, lambda: False)


@pytest.mark.parametrize("low_reasoning", [False, True])
def test_fragmented_namespace_call_replays_encrypted_items_without_persisting(
    low_reasoning,
):
    output = {
        "type": "reasoning",
        "id": "rs_1",
        "summary": [],
        "encrypted_content": "opaque",
    }
    recording = []

    def handler(request):
        wire = json.loads(request.content)
        recording.append(wire)
        if "authorization" in request.headers:
            pytest.fail("offline control must not read account credentials")
        if len(recording) > 1:
            return sse(completed(message("Done")))
        event = {"output_index": 2, "item_id": "fc_1"}
        return sse(
            {"type": "response.created", "response": {"id": "r"}},
            {
                "type": "response.output_text.delta",
                "output_index": 1,
                "item_id": "msg",
                "content_index": 0,
                "delta": "Wait",
            },
            {
                "type": "response.output_item.added",
                "output_index": 2,
                "item": dict(CALL, status="in_progress", arguments=""),
            },
            {"type": "response.function_call_arguments.delta", **event, "delta": "{"},
            {"type": "response.function_call_arguments.delta", **event, "delta": "}"},
            {
                "type": "response.function_call_arguments.done",
                **event,
                "name": "read_label",
                "arguments": "{}",
            },
            {"type": "response.output_item.done", "output_index": 2, "item": CALL},
            completed(output, message("Wait"), CALL),
        )

    options = {"low_reasoning": True} if low_reasoning else {}
    provider = PlanProvider(
        max_requests=2, transport=httpx.MockTransport(handler), **options
    )
    first = complete(provider)
    assert first.text == "Wait" and first.calls == (Call("call_1", "read_label", {}),)
    assert first.replay[0] == output
    assert "opaque" not in repr(first)
    result = {
        "type": "function_call_output",
        "call_id": "call_1",
        "output": '{"label":"fixture"}',
    }
    reply = complete(
        provider, replace(REQUEST, items=REQUEST.items + first.replay + (result,))
    )
    assert reply.text == "Done" and not reply.replay
    first_wire, second_wire = recording
    for body in recording:
        if low_reasoning:
            assert body.pop("reasoning") == {"effort": "low"}
        else:
            assert "reasoning" not in body
    assert set(first_wire) == {
        "model",
        "instructions",
        "stream",
        "store",
        "input",
        "tools",
    }
    assert first_wire["stream"] is True and first_wire["store"] is False
    assert first_wire["tools"][0]["type"] == "namespace"
    assert first_wire["tools"][0]["name"] == "jarvis"
    assert first_wire["tools"][0]["tools"] == list(REQUEST.tools)
    assert second_wire["input"] == [*REQUEST.items, *first.replay, result]
    assert provider.requests == 2 and provider.remaining == 0
    report = provider.budget.usage.snapshot()
    assert len(report["calls"]) == provider.requests == 2
    assert report["calls"][0]["total_tokens"] == 15
    assert provider.stats[0]["usage"] == {
        "input_tokens": 10,
        "output_tokens": 5,
        "total_tokens": 15,
    }
    for secret in ("opaque", "Wait", "private", "fixture", "Synthetic prompt"):
        assert secret not in repr(provider.stats)


def test_low_reasoning_counts_towards_context_and_rejection_stops_trial(monkeypatch):
    baseline = transport(completed(message("ok")))
    complete(baseline)
    selected = Mock(model="gpt-6-luna", testing=False, client="fixture")
    selected.store.locked.return_value = nullcontext(
        {"accounts": {"fixture": {"scopes": [SCOPE]}}}
    )
    selected.store.models.return_value = {"gpt-6-luna": "Luna"}
    selected.store.token.return_value = "fixture"
    monkeypatch.setattr(agent_plan, "selected", lambda: selected)
    reject = Mock(return_value=httpx.Response(400))
    monkeypatch.setattr(
        agent_plan,
        "PlanProvider",
        lambda **kwargs: PlanProvider(transport=httpx.MockTransport(reject), **kwargs),
    )
    options = {"authorised": True, "max_requests": 2, "low_reasoning": True}
    provider = authorised_luna(**options)
    with pytest.raises(PilotError, match="rejected_shape"):
        complete(provider)
    reject.assert_called_once()
    wire = reject.call_args.args[0].content
    assert json.loads(wire)["reasoning"] == {"effort": "low"}
    assert provider.budget.input_bytes == len(wire) > baseline.budget.input_bytes
    assert provider.requests == 1

    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", str(baseline.budget.input_bytes))
    capped = authorised_luna(**options)
    with pytest.raises(PilotError, match="context_limit"):
        complete(capped)
    assert not capped.requests
    reject.assert_called_once()


def test_probe_stops_at_one_lookup_and_does_not_log_values(monkeypatch):
    monkeypatch.setattr(agent_probe.secrets, "token_hex", lambda _: "only_in_result")
    monkeypatch.setattr(
        agent_probe,
        "authorised_luna",
        lambda **_: pytest.fail("unexpected plan access"),
    )
    result = agent_probe.run()
    assert result["offline"]["reads"] == 1 and result["offline"]["requests"] == 2
    assert (
        result["offline"]["outcome"] == "passed"
        and result["plan"]["outcome"] == "skipped"
    )
    assert "only_in_result" not in repr(result)
    monkeypatch.setattr(
        agent_probe,
        "offline_provider",
        lambda: transport(completed(message("invented"))),
    )
    assert agent_probe.run(True)["plan"]["category"] == "offline_failed"


@pytest.mark.parametrize(
    ("events", "code"),
    [
        (["{bad"], "invalid_json"),
        ([{"type": "response.incomplete"}], "provider_failure"),
        ([{"type": "response.refusal.delta", "delta": "private"}], "refusal"),
        (
            [
                completed(
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "refusal", "refusal": "private"}],
                    }
                )
            ],
            "refusal",
        ),
        ([completed(dict(CALL, namespace="files"))], "unknown_call"),
        ([completed(dict(CALL, name="unregistered"))], "unknown_call"),
        ([completed(dict(CALL, arguments="null"))], "invalid_json"),
        (
            [completed(dict(CALL, arguments='{"duplicate":1,"duplicate":2}'))],
            "duplicate_key",
        ),
        ([completed(dict(CALL, arguments='{"n":1e999}'))], "invalid_json"),
        ([completed(dict(CALL, arguments="a" * 8193))], "arguments"),
        ([completed(CALL, dict(CALL, id="fc_2"))], "duplicate_call"),
        ([completed(dict(CALL, status="in_progress"))], "invalid_stream"),
        ([completed({"type": "reasoning", "summary": []}, CALL)], "unsupported_replay"),
        ([completed({"type": "computer_call"})], "unsupported_replay"),
        (
            [{"type": "response.output_item.done", "output_index": 0, "item": CALL}],
            "incomplete",
        ),
        (
            [
                {"type": "response.output_item.added", "output_index": 0, "item": CALL},
                completed(dict(CALL, call_id="other")),
            ],
            "invalid_stream",
        ),
        (
            [
                {
                    "type": "response.function_call_arguments.delta",
                    "output_index": 0,
                    "item_id": "fc_1",
                    "delta": "{",
                },
                completed(CALL),
            ],
            "invalid_stream",
        ),
        (
            [
                {
                    "type": "response.function_call_arguments.done",
                    "output_index": 0,
                    "item_id": "fc_1",
                    "name": "wrong",
                    "arguments": "{}",
                },
                completed(CALL),
            ],
            "invalid_stream",
        ),
        (["[DONE]"], "incomplete"),
        (["a" * 530000], "stream_limit"),
    ],
)
def test_untrusted_or_partial_responses_do_not_invoke_lookup(events, code):
    result = agent_probe.probe(transport(*events))
    assert result["category"] == code
    assert "private" not in repr(result)
    assert result["reads"] == 0 and result["requests"] == 1


@pytest.mark.parametrize(
    ("changes", "category"),
    [
        ({"instructions": "🙂" * 8200}, "context_limit"),
        (
            {"tools": (dict(agent_probe._LOOKUP, description="X" * 32768),)},
            "context_limit",
        ),
        ({"tools": ({"type": "mcp"},)}, "unsupported_tool"),
        (
            {"items": ({"role": "user", "content": [{"type": "input_image"}]},)},
            "unsupported_input",
        ),
        (
            {
                "items": (
                    {"type": "function_call_output", "call_id": "x", "output": "{}"},
                )
            },
            "replay",
        ),
        (
            {"items": ({"type": "reasoning", "summary": [], "encrypted_content": ""},)},
            "replay",
        ),
    ],
)
def test_disallowed_payload_rejected_before_dispatch(changes, category):
    provider = transport(completed(CALL))
    with pytest.raises(PilotError, match=category):
        complete(provider, replace(REQUEST, **changes))
    assert not provider.stats and provider.requests == 0


def test_replay_needs_one_matching_result_and_new_call_ids():
    provider = transport(completed(CALL), limit=2)
    first = complete(provider)
    output = {"type": "function_call_output", "call_id": "call_1", "output": "{}"}

    def continuation(*items):
        return replace(REQUEST, items=REQUEST.items + first.replay + items)

    for invalid in [(), (dict(output, call_id="other"),), (output, output)]:
        with pytest.raises(PilotError, match="replay"):
            complete(provider, continuation(*invalid))
    with pytest.raises(PilotError, match="context_limit"):
        complete(provider, continuation(dict(output, output="X" * 32768)))
    assert provider.requests == 1
    with pytest.raises(PilotError, match="duplicate_call"):
        complete(provider, continuation(output))


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "rejected_shape"),
        (401, "authentication"),
        (403, "access_denied"),
        (429, "rate_limit"),
        (302, "transport"),
        (500, "transport"),
    ],
)
def test_provider_failures_are_safe_and_never_retried(status, code):
    def handler(_):
        return httpx.Response(
            status,
            text="private diagnostic",
            headers={"Location": "https://private.invalid"},
        )

    result = agent_probe.probe(
        PlanProvider(max_requests=2, transport=httpx.MockTransport(handler))
    )
    assert (
        result["category"] == code
        and result["requests"] == 1
        and "private" not in repr(result)
    )


def test_cancel_in_flight_closes_connection_and_does_not_refund():
    stopped = Event()
    closed = Event()

    async def hang(_):
        stopped.set()
        try:
            await asyncio.sleep(10)
        finally:
            closed.set()

    provider = PlanProvider(max_requests=1, transport=httpx.MockTransport(hang))
    with pytest.raises(PilotError, match="cancelled"):
        provider.complete(REQUEST, lambda: True)
    assert not provider.requests
    with pytest.raises(PilotError, match="cancelled"):
        provider.complete(REQUEST, stopped.is_set)
    assert closed.is_set() and provider.requests == 1
    with pytest.raises(PilotError, match="request_limit"):
        complete(provider)


def test_parallel_reservations_cannot_exceed_allowance():
    provider = transport(completed(message("ok")), limit=2)

    def attempt(_):
        try:
            return complete(provider).text
        except PilotError as exc:
            return str(exc)

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(attempt, range(6)))
    assert results.count("ok") == 2 and results.count("request_limit") == 4
    provider.stats.clear()
    with pytest.raises(PilotError, match="request_limit"):
        complete(provider)


@pytest.mark.parametrize("ceiling", [0, 100])
def test_plan_cannot_enforce_a_monetary_ceiling(monkeypatch, ceiling):
    selection = Mock(side_effect=AssertionError)
    monkeypatch.setattr(agent_plan, "selected", selection)
    with pytest.raises(PilotError, match="^spend_limit$"):
        authorised_luna(authorised=True, max_requests=2, max_spend_cents=ceiling)
    selection.assert_not_called()


def test_replay_schema_and_result_count_even_without_usage(monkeypatch):
    captured = []

    def handler(request):
        captured.append(request.content)
        event = completed(CALL)
        del event["response"]["usage"]
        return sse(event)

    # The first request fits, but repeating the schema with replay and a
    # multibyte result exceeds the lower run ceiling.
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", "1024")
    provider = PlanProvider(max_requests=2, transport=httpx.MockTransport(handler))
    first = complete(provider)
    assert first.usage == {}
    assert provider.requests == 1 and provider.budget.input_bytes == len(captured[0])
    output = {"type": "function_call_output", "call_id": "call_1", "output": "🙂" * 170}
    request = replace(REQUEST, items=REQUEST.items + first.replay + (output,))
    with pytest.raises(PilotError, match="^context_limit$"):
        complete(provider, request)
    assert len(captured) == 1 and provider.remaining == 1


def test_direct_transport_also_checks_combined_evidence_before_dispatch():
    second = dict(CALL, call_id="call_2", id="fc_2")
    provider = transport(completed(CALL, second), limit=2)
    first = complete(provider)
    outputs = tuple(
        {"type": "function_call_output", "call_id": call.call_id, "output": "x" * 3001}
        for call in first.calls
    )
    with pytest.raises(PilotError, match="^evidence_limit$"):
        complete(
            provider, replace(REQUEST, items=REQUEST.items + first.replay + outputs)
        )
    assert provider.requests == provider.remaining == 1


def test_tighter_input_limit_rejects_both_comparison_routes_locally(monkeypatch):
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", "128")
    provider = PlanProvider(
        max_requests=2,
        transport=httpx.MockTransport(lambda _: pytest.fail("over-limit dispatch")),
    )
    for legacy in (True, False):
        row = trial(CASES[0], provider=provider, legacy=legacy)
        assert row["reason"] == "context_limit"
        assert row["requests"] == 0
    assert not provider.requests and not provider.stats


def test_authorisation_and_current_model_are_rechecked_without_secrets(monkeypatch):
    fake = Mock(model="gpt-6-luna", testing=False, client="test")
    fake.store.locked.return_value = nullcontext(
        {"accounts": {"test": {"scopes": [SCOPE]}}}
    )
    fake.store.models.return_value = {
        "gpt-6-luna": "GPT-6-Luna",
        "different": "GPT-6 Luna",
    }
    get_selection = Mock(return_value=fake)
    monkeypatch.setattr(agent_plan, "selected", get_selection)
    with pytest.raises(PilotError, match="not_authorised"):
        authorised_luna(authorised=False, max_requests=2)
    with pytest.raises(PilotError, match="request_limit"):
        authorised_luna(authorised=True, max_requests=41)
    get_selection.assert_not_called()
    with pytest.raises(PilotError, match="not_authorised"):
        complete(PlanProvider(max_requests=2))
    fake.store.token.side_effect = PlanError("private diagnostic")
    provider = authorised_luna(authorised=True, max_requests=2)
    with pytest.raises(PilotError, match="^authentication$"):
        complete(provider)
    fake.store.token.assert_called_once_with("test", active_model="gpt-6-luna")
    fake.store.select.assert_not_called()
    fake.model = "different"
    with pytest.raises(PilotError, match="unavailable"):
        authorised_luna(authorised=True, max_requests=2)
