import asyncio
import json
import sys
from threading import Event, Thread
from unittest.mock import Mock, patch

import httpx
import pytest

from brain import desktop, plan_chat
from brain.conversation import Conversation
from brain.course_host import Host
from brain.memory import MemoryService
from brain.plan_auth import API, PlanError
from brain.plan_chat import PlanChat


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
    assert body["stream"] is True and body["store"] is False
    assert body["input"][:-2] == history[-6:]
    assert body["input"][-2]["role"] == "developer"
    assert "no questions" in body["input"][-2]["content"]
    content = body["input"][-1]["content"]
    assert content[0]["text"] == "What is a KV cache?"
    assert content[1]["image_url"].startswith("data:image/jpeg;base64,")
    c.store.token.assert_called_once_with("test", active_model="model")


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
    thread = Thread(
        target=lambda: output.extend(chat().stream("question", (), None, stop))
    )
    thread.start()
    assert opened.wait(2)
    stop.set()
    thread.join(2)
    assert closed.is_set() and output == ["Hello."] and not thread.is_alive()
    assert not list(chat().stream("nothing", (), None, stop))
    assert len(requests) == 1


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
    send("stop")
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
    finally:
        root.destroy()
