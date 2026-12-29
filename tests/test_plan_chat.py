import asyncio
import json
import sys
from contextlib import nullcontext
from threading import Event, Thread
from unittest.mock import Mock, patch

import httpx
import pytest

from brain import desktop, guide_lookup, model_settings, plan_chat
from brain.conversation import Conversation
from brain.course_host import Host
from brain.memory import MemoryService
from brain.plan_auth import API, PlanError
from brain.plan_chat import PlanChat
from brain.provider_budget import (
    MAX_FRAME_BYTES,
    MAX_STREAM_BYTES,
    BudgetError,
    ProviderBudget,
)


def transport(monkeypatch, response):
    real = httpx.AsyncClient
    requests = []

    def handler(request):
        requests.append(request)
        return response

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    return requests


def event(kind, delta=""):
    return "data: " + json.dumps({"type": "response." + kind, "delta": delta}) + "\n\n"


def chat():
    store = Mock()
    store.token.return_value = "fixture"
    return PlanChat(store, "test", "model")


def test_guide_uses_two_metered_requests_with_only_selected_reference(monkeypatch):
    c = chat()
    real = httpx.AsyncClient
    requests = []

    def handler(request):
        requests.append(json.loads(request.content))
        text = '["interruptions"]' if len(requests) == 1 else "You can pause playback."
        return httpx.Response(
            200, text=event("output_text.delta", text) + event("completed")
        )

    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kw: real(transport=httpx.MockTransport(handler), **kw),
    )
    lookup = guide_lookup.Lookup(
        c,
        "What happens if I change my mind mid-answer?",
        "desktop",
        {"voice": "unselected"},
    )
    assert "".join(lookup.stream(Event())) == "You can pause playback."
    assert c.budget.requests == 2
    assert [row["branch"] for row in c.budget.usage.snapshot()["calls"]] == [
        "guide",
        "guide",
    ]
    first, second = [str(request["input"]) for request in requests]
    assert "late results" not in first and "late results" in second
    assert "unselected" not in second and "Ctrl+K" not in second


def test_model_settings_shares_failed_attempts_across_changes_and_retries(
    desktop, monkeypatch
):
    import tkinter as tk

    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "2")
    requests = transport(monkeypatch, httpx.Response(429))
    store = Mock()
    store.token.return_value = "fixture"
    store.models.return_value = {"main": "Main", "fast": "Fast"}
    store.locked.return_value = nullcontext(
        {
            "active": ["fixture", "main"],
            "accounts": {"fixture": {"email": "test", "refresh_token": "fixture"}},
            "welcomed": True,
        }
    )
    monkeypatch.setattr(model_settings, "Accounts", lambda: store)
    window = tk.Toplevel(desktop)
    window.withdraw()
    monkeypatch.setattr(tk, "Tk", lambda: window)
    monkeypatch.setattr(window, "mainloop", lambda: None)
    # Execute each background job and its UI callback synchronously.
    monkeypatch.setattr(
        model_settings, "Thread", lambda *, target, daemon: Mock(start=target)
    )
    monkeypatch.setattr(window, "after", lambda delay, callback: callback())
    try:
        model_settings.main()
        frame = window.winfo_children()[0]
        frame.grid_slaves(row=3, column=1)[0].invoke()  # Load models
        test = frame.grid_slaves(row=4, column=2)[0]
        picker = frame.grid_slaves(row=4, column=0)[0]
        quick = frame.grid_slaves(row=6, column=0)[0]
        status = frame.grid_slaves(row=9, column=0)[0].cget("textvariable")
        quick.current(2)
        test.invoke()  # Main fails. The unsent second request is released.
        assert len(requests) == 1
        test.invoke()
        assert "Neither was sent" in window.getvar(status)
        assert len(requests) == 1
        quick.current(0)
        picker.current(1)
        test.invoke()
        test.invoke()
        assert "request limit" in window.getvar(status)
        assert [json.loads(r.content)["model"] for r in requests] == ["main", "fast"]
        assert store.token.call_count == 2
        store.select.assert_not_called()
    finally:
        window.destroy()


def test_model_settings_preflights_both_envelopes_before_testing(monkeypatch):
    requests = transport(monkeypatch, httpx.Response(500))
    store = Mock()
    budget = ProviderBudget(plan=True, max_requests=2)
    with pytest.raises(BudgetError, match="context limit"):
        model_settings.check_models(store, "fake", ["main", "x" * 32768], budget)
    store.token.assert_not_called()
    assert not requests and budget.remaining == 2


def test_optional_quick_model_uses_one_authorized_request(monkeypatch):
    main = chat()
    conversation = Conversation(None)
    plan = conversation.plan("Quick answer, what does KV stand for?", adaptive=True)
    assert (
        plan.request.startswith("Quick answer") and "depth" not in conversation.session
    )
    plan = conversation.plan(
        "Quick answer, what does KV stand for? No questions.", adaptive=True
    )
    assert plan.quiet and plan.request.startswith("Quick answer")
    assert main.for_turn("Quick question, why?") is main
    main.quick = "fast"
    for text in (
        "Think it through",
        "Quick answer, research this",
        "Explain KV caching",
    ):
        assert main.for_turn(text) is main
    assert main.for_turn("How do you spell favourite?").model == "fast"
    quick = main.for_turn(plan.request)
    requests = transport(
        monkeypatch,
        httpx.Response(
            200, text=event("output_text.delta", "Ready.") + event("completed")
        ),
    )
    assert list(quick.stream("question", (), None, Event())) == ["Ready."]
    main.store.token.assert_called_once_with(
        "test", active_model="model", quick_model="fast"
    )
    assert len(requests) == 1 and json.loads(requests[0].content)["model"] == "fast"
    assert main.model == "model"


def test_request_shape_and_stream_filter(monkeypatch):
    sse = (
        ": comment\n\n"
        + event("created")
        + event("output_text.delta", "A cache ")
        + event("output_text.delta", "saves work. Quiz?")
        + event("completed")
    )
    requests = transport(monkeypatch, httpx.Response(200, text=sse))
    c = chat()
    plan = Conversation().plan("No questions. What is a KV cache?", adaptive=True)
    history = [{"role": "user", "content": str(i)} for i in range(9)]
    result = "".join(
        c.stream(plan.request, history, b"\xff\xd8demo", Event(), plan=plan)
    )
    assert result == "A cache saves work."
    assert len(requests) == 1
    req = requests[0]
    assert (
        str(req.url) == API + "/responses"
        and req.headers["authorization"] == "Bearer fixture"
    )
    body = json.loads(req.content)
    assert set(body) == {"model", "input", "store", "stream"}
    assert c.budget.input_bytes == len(req.content)
    assert body["stream"] is True and body["store"] is False
    assert body["input"][:-2] == history[-6:]
    assert body["input"][-2]["role"] == "developer"
    assert "no questions" in body["input"][-2]["content"]
    content = body["input"][-1]["content"]
    assert content[0]["text"] == "What is a KV cache?"
    assert content[1]["image_url"].startswith("data:image/jpeg;base64,")
    c.store.token.assert_called_once_with("test", active_model="model")


def test_main_and_quick_share_attempts_without_usage_or_fallback(monkeypatch):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "1")
    main = chat()
    main.quick = "fast"
    quick = main.overview()
    requests = transport(monkeypatch, httpx.Response(429, text="private diagnostic"))
    with pytest.raises(PlanError, match="ChatGPT limit"):
        list(quick.stream("test", (), None, Event()))
    with pytest.raises(BudgetError, match="request limit"):
        list(main.stream("retry", (), None, Event()))
    assert main.budget is quick.budget
    assert main.budget.requests == 1 and not main.budget.remaining
    assert main.budget.known_charge_cents is None
    assert len(requests) == main.store.token.call_count == 1
    assert json.loads(requests[0].content)["model"] == "fast"


def test_exact_utf8_envelope_trims_history_but_never_the_current_request(monkeypatch):
    prompt = 'Quoted "words" and a mountain ⛰'
    base = chat()
    style = base.style(prompt)
    wire = httpx.Request(
        "POST", API, json=base.payload(prompt, (), None, style)
    ).content
    monkeypatch.setenv("AI_TEACHER_MAX_INPUT_BYTES", str(len(wire)))
    c = chat()
    requests = transport(
        monkeypatch,
        httpx.Response(200, text=event("output_text.delta", "OK") + event("completed")),
    )
    with pytest.raises(BudgetError, match="context limit"):
        list(c.stream(prompt + "!", (), None, Event()))
    assert not c.budget.requests and not requests and not c.store.token.called
    history = [{"role": "user", "content": "Old topic"}]
    assert list(c.stream(prompt, history, None, Event())) == ["OK"]
    assert requests[0].content == wire
    assert history[0]["content"] == "Old topic"


def test_only_selected_bounded_frames_can_reach_main(monkeypatch):
    c = chat()
    c.quick = "fast"
    requests = transport(
        monkeypatch,
        httpx.Response(200, text=event("output_text.delta", "OK") + event("completed")),
    )
    image = b"\xff\xd8" + b"x" * 50_000
    hidden = [
        {"role": "user", "content": [{"type": "input_image", "image_url": "private"}]}
    ]
    with pytest.raises(BudgetError, match="Only text"):
        list(c.stream("Question", hidden, None, Event()))
    with pytest.raises(PlanError, match="main model"):
        list(c.overview().stream("Question", (), image, Event()))
    with pytest.raises(BudgetError, match="Frame too large"):
        list(c.stream("Question", (), image + b"x" * MAX_FRAME_BYTES, Event()))
    with pytest.raises(BudgetError, match="context limit"):
        list(c.stream("🙂" * 8192, (), image, Event()))
    assert not c.store.token.called and not requests
    assert list(c.stream("Question", (), image, Event())) == ["OK"]
    assert len(requests) == c.budget.requests == 1
    assert c.budget.input_bytes == len(requests[0].content)


def test_cancellation_during_token_check_releases_unsent_slot(monkeypatch):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "1")
    c = chat()
    c.quick = "fast"
    stopped = Event()
    checking, release = Event(), Event()
    reply = event("output_text.delta", "Replacement") + event("completed")
    requests = transport(monkeypatch, httpx.Response(200, text=reply))

    def interrupt(*args, **kwargs):
        checking.set()
        release.wait(3)
        return "fixture"

    c.store.token.side_effect = interrupt
    thread = Thread(target=lambda: list(c.stream("synthetic", (), None, stopped)))
    thread.start()
    try:
        assert checking.wait(2)
        with pytest.raises(BudgetError, match="request limit"):
            list(c.overview().stream("aside", (), None, Event()))
        assert c.budget.remaining == 0 and c.store.token.call_count == 1
        stopped.set()
        c.store.token.side_effect = None
        assert list(c.stream("new question", (), None, Event())) == ["Replacement"]
        assert thread.is_alive()
    finally:
        stopped.set()
        release.set()
        thread.join(3)
    assert not thread.is_alive() and len(requests) == 1
    assert c.budget.remaining == 0 and c.budget.requests == 1


def test_unterminated_plan_output_has_a_local_limit(monkeypatch):
    requests = transport(
        monkeypatch, httpx.Response(200, content=b"x" * (MAX_STREAM_BYTES + 1))
    )
    c = chat()
    with pytest.raises(BudgetError, match="response limit"):
        list(c.stream("test", (), None, Event()))
    assert len(requests) == c.budget.requests == 1


@pytest.mark.parametrize(
    ("code", "text"),
    [
        (401, "private"),
        (429, "private"),
        (307, "private"),
        (200, event("output_text.delta", "partial")),
        (200, event("completed")),
        (200, event("failed")),
        (200, "data: private\n"),
    ],
)
def test_failure_never_retries_or_leaks(monkeypatch, code, text):
    requests = transport(
        monkeypatch,
        httpx.Response(code, text=text, headers={"Location": "https://other.invalid"}),
    )
    with pytest.raises(PlanError) as err:
        list(chat().stream("private", [], None, Event()))
    assert "private" not in str(err.value)
    assert len(requests) == 1


def test_cancellation_closes_a_blocked_stream(monkeypatch):
    opened, closed, stop = Event(), Event(), Event()

    class Waiting(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield event("output_text.delta", "Hello.").encode()
            opened.set()
            await asyncio.sleep(10)

        async def aclose(self):
            closed.set()

    requests = transport(monkeypatch, httpx.Response(200, stream=Waiting()))
    output = []
    c = chat()
    thread = Thread(target=lambda: output.extend(c.stream("question", (), None, stop)))
    thread.start()
    assert opened.wait(2)
    assert c.budget.usage.snapshot()["calls"][0]["running"]
    stop.set()
    thread.join(2)
    assert closed.is_set() and output == ["Hello."] and not thread.is_alive()
    assert not list(c.stream("nothing", (), None, stop))
    assert len(requests) == c.budget.requests == 1
    (row,) = c.budget.usage.snapshot()["calls"]
    assert not row["running"] and "input_tokens" not in row


def test_course_plan_never_loads_ollama_or_attaches_automatic_frames(
    tmp_path, monkeypatch
):
    service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    sent = []
    c = chat()
    host = Host(service, sent.append, cloud=c)
    monkeypatch.setattr(host, "ensure_runtime", Mock(side_effect=AssertionError))
    source = {
        "kind": "video",
        "title": "Test",
        "url": "https://www.youtube.com/watch?v=Example1234",
        "at": 9,
    }
    with pytest.raises(ValueError, match="Reload"):
        host.dispatch({"op": "open", "source": source})
    host.dispatch({"op": "open", "source": source, "planAware": True})
    assert sent[-1]["planModel"] == "model"
    session = host.activity.session

    def send(op, **kw):
        host.dispatch(dict(op=op, session=session, **kw))

    send("warm_mode", enabled=True)
    send("sample", seq=1, epoch=0, at=9, caption="The square is red.")
    send("ask", epoch=0, question="Can you hear me?")
    assert sent[-1]["instant"]
    send("playback", text="resume speech")
    assert sent[-1]["op"] == "playback"
    send("ask", epoch=0, question="I'm tired. No questions.")
    assert not c.store.token.called and not host.preload
    c.quick = "fast"
    for use in (False, True):
        sse = event("output_text.delta", "Red. Did you follow?") + event("completed")
        with monkeypatch.context() as m:
            requests = transport(m, httpx.Response(200, text=sse))
            send(
                "ask",
                epoch=0,
                question="Quick answer, what colour is this square?",
                image="/9hkZW1v",
                useFrame=use,
            )
            host.inference.join(3)
            while not host.queue.empty():
                host.dispatch(host.queue.get_nowait())
            assert sent[-1]["text"] == "Red."
            body = json.loads(requests[0].content)
            assert body["model"] == ("model" if use else "fast")
            assert ("input_image" in str(body)) == use
            assert "The square is red." in str(body) and "I'm tired" not in str(body)
    host.ensure_runtime.assert_not_called()
    host.queue.put({"op": "disconnect"})
    host.run()
    report = next(msg for msg in sent if msg["op"] == "usage")
    assert "Session requests 2/" in report["summary"]
    assert "fast (main)" in report["details"] and "model (main)" in report["details"]


def test_study_refuses_before_lookup_and_keeps_local_capture(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_TEACHER_MAX_REQUESTS", "0")
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    service = MemoryService(tmp_path / "vault", tmp_path / "store.db", {})
    c, sent = chat(), []
    c.quick = "fast"
    host = Host(service, sent.append, cloud=c)
    source = {
        "kind": "video",
        "title": "Synthetic",
        "url": "https://www.youtube.com/watch?v=Example1234",
        "at": 9,
    }
    host.dispatch({"op": "open", "source": source, "planAware": True})

    def send(op, **fields):
        host.dispatch(dict(op=op, epoch=0, session=host.activity.session, **fields))
        return sent[-1]

    try:
        with (
            patch.object(host, "ensure_runtime", side_effect=AssertionError) as local,
            patch("brain.research.available", return_value=True),
            patch("brain.research.collect", side_effect=AssertionError) as lookup,
            patch("httpx.AsyncClient", side_effect=AssertionError) as network,
        ):
            send("sample", seq=1, at=9, caption="Example")
            send("ask", question="Quick answer, what is a key?", image="/9hkZW1v")
            host.inference.join(timeout=3)
            host.dispatch(host.queue.get(timeout=3))
            assert sent[-1]["op"] == "error" and "request limit" in sent[-1]["text"]
            for action in ("research", "pair"):
                result = send("coordinate", action=action, query="Private topic")
                assert (
                    result["op"] == "task_error" and "request limit" in result["text"]
                )
                assert "Private" not in result["text"]
            assert (
                "Saved"
                in send("ask", question="Remember this idea: A cobalt tower")["text"]
            )
            assert (
                "cobalt tower"
                in send("ask", question="Find my notes about cobalt")["text"]
            )
            assert not host.activity.state["questions"] and not c.budget.requests
            for call in (c.store.token, network, local, lookup):
                call.assert_not_called()
    finally:
        send("stop")
        service.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop")
@pytest.mark.parametrize("configured", [True, False])
def test_desktop_save_and_recall_work_with_no_available_provider(
    configured, desktop, tmp_path, monkeypatch
):
    import tkinter as tk
    from time import monotonic, sleep

    from brain.live import Client

    monkeypatch.setenv("AI_TEACHER_MAX_SPEND_CENTS", "0")
    monkeypatch.setenv("AI_TEACHER_EMBEDDINGS", "off")
    service = MemoryService(tmp_path / "vault", tmp_path / "test.db", {})
    root = tk.Toplevel(desktop)
    root.withdraw()
    model = chat()
    ui = Client(root, service, model if configured else None, [])
    ui.speak.set(False)

    def ask(text, status):
        ui.send(spoken=text)
        deadline = monotonic() + 3
        while status not in ui.status.get():
            assert monotonic() < deadline, ui.status.get()
            root.update()
            sleep(0.005)
        return ui.reply

    try:
        with patch("httpx.AsyncClient", side_effect=AssertionError) as network:
            if configured:
                ask("Why is the Moon bright?", "cannot be capped")
                assert not ui.session.history
            assert "Saved" in ask("Remember this idea: A cobalt tower", "Ready")
            assert "cobalt tower" in ask("Find my notes about cobalt", "Ready")
            assert service.reindex_memories()["documents"] == 1
            network.assert_not_called()
            model.store.token.assert_not_called()
    finally:
        ui.close()
        service.close()


def test_plan_launcher_does_not_start_or_require_ollama(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["brain.desktop"])
    with (
        patch.object(plan_chat, "selected", return_value=chat()),
        patch.object(desktop, "local_runtime", side_effect=AssertionError),
        patch("subprocess.run") as run,
    ):
        desktop.main()
        assert "--plan" in run.call_args.args[0]
        assert run.call_args.kwargs["env"]["AI_TEACHER_OUTLINES_ONLY"] == "1"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop")
def test_desktop_with_plan_uses_contextual_opening(monkeypatch, desktop):
    import tkinter as tk
    from time import monotonic, sleep

    from brain.live import Client

    root = tk.Toplevel(desktop)
    root.withdraw()
    try:
        model = chat()
        requests = transport(
            monkeypatch,
            httpx.Response(
                200,
                text=event("output_text.delta", "It saves work.") + event("completed"),
            ),
        )
        ui = Client(root, None, model, [])
        ui.speak.set(False)
        ui.send("Discuss", spoken="What is a KV cache?")
        deadline = monotonic() + 3
        while not ui.session.history:
            root.update()
            sleep(0.01)
            assert monotonic() < deadline, ui.status.get()
        assert len(requests) == 1 and ui.reply == "It saves work."
        assert ui.speaker.reply.pieces == ["It saves work."]
        with patch.object(ui.speaker, "replay", return_value="OK") as replay:
            ui.send("Discuss", spoken="Repeat the last sentence.")
            replay.assert_called_once_with("last 1")
        assert len(requests) == 1 and len(ui.session.history) == 2
        ui.send("Discuss", spoken="Can you hear me?")
        while not ui.reply:
            root.update()
            sleep(0.01)
            assert monotonic() < deadline
        assert ui.reply == "Yes, I'm here." and len(requests) == 1
        model.quick = "fast"
        ui.send("Discuss", spoken="Quick question, how many keys are there?")
        while len(ui.session.history) < 4:
            root.update()
            sleep(0.01)
            assert monotonic() < deadline
        assert (
            len(requests) == 2 and json.loads(requests[-1].content)["model"] == "fast"
        )
        assert "ChatGPT plan" in root.title()
        ui.tick()
        assert "Session requests 2/" in ui.usage_label.cget("text")
        ui.show_usage()
    finally:
        root.destroy()


def test_live_usage_separates_cache_and_quota(monkeypatch):
    usage = {
        "input_tokens": 120,
        "input_tokens_details": {"cached_tokens": 100},
        "output_tokens": 40,
        "output_tokens_details": {"reasoning_tokens": 10},
        "total_tokens": 160,
        "private": "secret",
    }
    data = {"type": "response.completed", "response": {"usage": usage}}
    requests = transport(
        monkeypatch,
        httpx.Response(
            200,
            headers={
                "x-codex-primary-used-percent": "22.5",
                "x-codex-primary-window-minutes": "300",
                "x-codex-secondary-used-percent": "nan",
            },
            text=event("output_text.delta", "secret answer")
            + "data: "
            + json.dumps(data)
            + "\n\n",
        ),
    )
    c = chat()
    assert "".join(c.stream("secret question", (), None, Event())) == "secret answer"
    report = c.budget.usage.snapshot()
    (row,) = report["calls"]
    assert row["input_tokens"] == 120 and row["cached_tokens"] == 100
    assert row["output_tokens"] == 40 and row["reasoning_tokens"] == 10
    assert row["total_tokens"] == 160 and row["branch"] == "main"
    assert "secret" not in str(report) and len(requests) == 1
    summary, _ = c.budget.usage.display()
    assert "22.5% used" in summary and "secondary" not in summary
    assert "100 cached" in summary and "120 in" in summary


def test_unreported_usage_is_unknown(monkeypatch):
    from brain.usage import token_counts

    assert (
        token_counts(
            {
                "input_tokens": True,
                "output_tokens": -2,
                "input_tokens_details": {"cached_tokens": 5},
            }
        )
        == {}
    )
    transport(monkeypatch, httpx.Response(429))
    c = chat()
    with pytest.raises(PlanError):
        list(c.stream("question", (), None, Event()))
    summary, details = c.budget.usage.display()
    assert "-- cached" in summary and "quota unavailable" in summary
    assert "running" not in details and "1/" in summary


def test_text_delta_cannot_inject_usage(monkeypatch):
    sse = event("output_text.delta", "Hello") + event(
        "output_text.delta", {"input_tokens": 500}
    )
    transport(monkeypatch, httpx.Response(200, text=sse))
    c = chat()
    with pytest.raises(PlanError):
        list(c.stream("question", (), None, Event()))
    assert "input_tokens" not in c.budget.usage.snapshot()["calls"][0]
