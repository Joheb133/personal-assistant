"""Verify one synthetic tool call and its continuation. Offline unless explicitly authorised."""

import argparse
import json
import secrets
from time import monotonic

import httpx

from brain.agent_plan import PlanProvider, authorised_luna
from brain.agent_types import PilotError, Request

_LOOKUP = {
    "type": "function",
    "name": "read_label",
    "description": "Read the current label from the disposable sample box.",
    "parameters": {
        "type": "object",
        "properties": {},
        "required": [],
        "additionalProperties": False,
    },
    "strict": True,
}


def offline_provider():
    """Use the same HTTP, event, result and replay paths with fabricated data."""

    def answer(request):
        items = json.loads(request.content)["input"]
        if len(items) == 1:
            item = {
                "type": "function_call",
                "namespace": "jarvis",
                "name": "read_label",
                "arguments": "{}",
                "call_id": "call_offline",
                "id": "fc_offline",
            }
        else:
            result = items[-1]
            if (
                result["type"] != "function_call_output"
                or result["call_id"] != "call_offline"
            ):
                raise PilotError("replay")
            label = json.loads(result["output"])["label"]
            item = {
                "type": "message",
                "role": "assistant",
                "content": [{"type": "output_text", "text": label}],
            }
        event = {
            "type": "response.completed",
            "response": {"status": "completed", "output": [item]},
        }
        return httpx.Response(200, text="data: " + json.dumps(event) + "\n\n")

    return PlanProvider(max_requests=2, transport=httpx.MockTransport(answer))


def probe(provider):
    """The label is generated only after one valid, independently chosen lookup."""
    start = monotonic()

    def stopped():
        return monotonic() - start >= 30

    status = {"reads": 0}
    request = Request(
        "Use available information when needed. Answer only with the exact label.",
        (
            {
                "role": "user",
                "content": "What is the current label inside the sample box?",
            },
        ),
        (_LOOKUP,),
    )
    try:
        first = provider.complete(request, stopped)
        if not first.calls:
            raise PilotError("no_call")
        if (
            len(first.calls) != 1
            or first.calls[0].name != "read_label"
            or first.calls[0].arguments != {}
        ):
            raise PilotError("unexpected_call")
        if stopped():
            raise PilotError("timeout")
        label = secrets.token_hex(8)
        status["reads"] = 1
        output = {
            "type": "function_call_output",
            "call_id": first.calls[0].call_id,
            "output": json.dumps({"label": label}),
        }
        second = provider.complete(
            Request(
                request.instructions,
                request.items + first.replay + (output,),
                request.tools,
            ),
            stopped,
        )
        if second.calls:
            raise PilotError("unexpected_call")
        if second.text.strip() != label:
            raise PilotError("incorrect_answer")
        status["outcome"] = "passed"
    except PilotError as exc:
        status["outcome"] = "failed"
        status["category"] = "timeout" if stopped() else str(exc)
    return {**status, "requests": provider.requests, "calls": provider.stats}


def run(authorise_plan=False):
    offline = probe(offline_provider())
    result = {"offline": offline}
    if not authorise_plan or offline["outcome"] != "passed":
        result["plan"] = {
            "outcome": "skipped",
            "category": "offline_failed" if authorise_plan else "not_authorised",
        }
        return result
    try:
        result["plan"] = probe(
            authorised_luna(authorised=authorise_plan, max_requests=2)
        )
    except PilotError as exc:
        result["plan"] = {"outcome": "skipped", "category": str(exc)}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument(
        "--authorise-plan",
        action="store_true",
        help="Use the selected Luna plan for at most two synthetic inference requests.",
    )
    args = parser.parse_args()
    result = run(args.authorise_plan)
    print(json.dumps(result))
    if result["offline"]["outcome"] != "passed" or (
        args.authorise_plan and result["plan"]["outcome"] != "passed"
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
