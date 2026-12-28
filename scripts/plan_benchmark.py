"""Opt-in live ChatGPT plan comparison using synthetic fixtures, no personal data."""

import argparse
import io
import json
import tempfile
from pathlib import Path
from threading import Event
from time import perf_counter

import numpy as np
from PIL import Image, ImageDraw
from scipy.signal import resample_poly

from brain.conversation import Conversation
from brain.live_session import Observation, respond
from brain.memory import MemoryService
from brain.plan_chat import PlanChat, selected
from brain.provider_budget import BudgetError
from brain.voice import Listener, synthesizer
from scripts.voice_benchmark import one_turn


def image_fixture():
    image = Image.new("RGB", (340, 230), "white")
    ImageDraw.Draw(image).rectangle((130, 75, 210, 155), fill="red")
    output = io.BytesIO()
    image.save(output, format="JPEG")
    return output.getvalue()


def benchmark(chat, service, sample, synth, listener, rounds):
    def report(**data):
        print(json.dumps({"model": chat.model, **data}), flush=True)

    for i in range(rounds):
        report(
            task="voice",
            trial=i + 1,
            first_audio_s=one_turn(chat, None, sample, [], synth, listener),
        )
    history = []
    convo = Conversation()
    for task, query in [
        ("teach", "What is a KV cache in an LLM?"),
        (
            "follow",
            "I'm tired. No questions. What exactly gets reused and what still gets computed?",
        ),
        (
            "creative",
            "Give two different opening shots for a short film about going home after ten years. Under 60 words.",
        ),
        (
            "memory",
            "What location did I pick for the Clockwork short film? Cite the note.",
        ),
        ("vision", "What color is the square? Give one word."),
    ]:
        if task not in ("teach", "follow"):
            history = []
            convo = Conversation()
        plan = convo.plan(query, adaptive=True)
        note = Observation(
            session_id="fixture", text=query, modality="text", origin="synthetic"
        )
        start = perf_counter()
        first = None
        answer = ""
        for chunk in respond(
            note,
            service,
            "Discuss",
            Event(),
            chat=chat,
            history=history,
            use_memories=task == "memory",
            image=image_fixture() if task == "vision" else None,
            plan=plan,
        ):
            if first is None and chunk.strip():
                first = perf_counter() - start
            answer += chunk
        report(
            task=task,
            first_text_s=round(first, 3),
            total_s=round(perf_counter() - start, 3),
            answer=answer,
        )
        history.extend(
            [
                {"role": "user", "content": plan.request},
                {"role": "assistant", "content": answer},
            ]
        )
        if task == "follow" and "?" in answer:
            raise ValueError("Unexpected follow-up question")
        if task == "memory" and "observatory" not in answer.lower():
            raise ValueError("Missing fixture memory")
        if task == "vision" and "red" not in answer.lower():
            raise ValueError("Incorrect frame response")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", help="Additional model slug in the same account")
    parser.add_argument("--rounds", default=1, type=int, choices=range(1, 6))
    args = parser.parse_args()
    active = selected()
    if not active:
        parser.error("Choose Test and use in Assistant Models first.")
    try:
        active.budget.check_available()
    except BudgetError as exc:
        parser.error(str(exc))
    chats = [active]
    if args.compare and args.compare != active.model:
        if args.compare not in active.store.models(active.client):
            parser.error("Comparison model unavailable.")
        chats.append(
            PlanChat(
                active.store,
                active.client,
                args.compare,
                testing=True,
                budget=active.budget,
            )
        )
    synth = synthesizer()
    data, rate = synth.create("What is the capital of Ireland?", "af_heart", speed=1.05)
    assert rate == 24000
    sample = (np.clip(resample_poly(data, 2, 3), -1, 1) * 30000).astype("int16")
    listener = Listener(None)
    listener.engine.words(sample.tobytes())
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        service = MemoryService(path / "vault", path / "test.db", {})
        try:
            service.capture_memory(
                "Clockwork short film location: the old hilltop observatory.",
                kind="idea",
            )
            service.capture_memory(
                "Watercolor lesson location: the train station.", kind="idea"
            )
            for chat in chats:
                benchmark(chat, service, sample, synth, listener, args.rounds)
        finally:
            service.close()
            print(
                json.dumps({"plan_usage": active.budget.usage.snapshot()}), flush=True
            )


if __name__ == "__main__":
    main()
