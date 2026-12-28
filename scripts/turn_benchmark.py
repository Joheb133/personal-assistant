"""Time first text and real answer audio, without devices or a vault.

Run python -m scripts.turn_benchmark --local qwen3:8b or explicitly pass --plan
to send just the fixed synthetic prompts below to the selected ChatGPT model.
No audio is saved. Latencies start at transcript submission and exclude device
and Bluetooth latency.
"""

import argparse
import json
import os
from threading import Event
from time import perf_counter
from unittest.mock import patch

import numpy as np

from brain.conversation import Conversation
from brain.desktop import local_runtime
from brain.live_session import LocalChat
from brain.plan_chat import selected
from brain.voice import Speaker, synthesizer

QUESTIONS = (
    "What is the capital of Portugal?",
    "Explain why the Moon has phases.",
    "How does compound interest work?",
    "Explain John Searle's Chinese Room thought experiment.",
    "What makes a quiet scene in a film feel tense?",
    "I'm tired. No questions. Explain recursion.",
    "Why does rain smell good?",
)


def measure(chat, synth, question):
    marks = {}
    ready = Event()
    errors = []

    def output(data, rate, stop):
        signal = np.flatnonzero(np.abs(data) > 0.01)
        if not signal.size:
            return
        onset = perf_counter() + signal[0] / rate
        marks.setdefault("answer", onset)
        ready.set()

    speaker = Speaker(errors.append, output, lambda: synth)
    try:
        start = perf_counter()
        plan = Conversation().plan(question, adaptive=chat.cloud)
        if not plan.request:
            raise ValueError(f"Local shortcut for {question}")
        speaker.begin_reply(plan.request, plan=plan)
        answer = ""
        for part in chat.stream(plan.request, (), None, Event(), plan=plan):
            if part.strip():
                marks.setdefault("text", perf_counter())
            answer += part
            speaker.feed(part)
        speaker.feed("", final=True)
        if not ready.wait(15) or errors:
            raise RuntimeError(errors or "No audible answer")
        reply = speaker.reply
        return {
            "model": chat.model,
            "question": question,
            "ms": {key: round((t - start) * 1000) for key, t in marks.items()},
            "first_step": " ".join(reply.pieces[: reply.boundary]),
            "held": reply.held,
            "answer": answer,
        }
    finally:
        speaker.close()


def run(chat):
    synth = synthesizer()
    for question in QUESTIONS:
        try:
            row = measure(chat, synth, question)
        except ValueError as exc:
            row = {"model": chat.model, "question": question, "error": str(exc)}
        print(json.dumps(row), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--local", metavar="MODEL")
    source.add_argument("--plan", action="store_true")
    args = parser.parse_args()
    if args.plan:
        chat = selected()
        if chat is None:
            parser.error("Select a ChatGPT model first.")
        try:
            run(chat)
        finally:
            print(json.dumps({"plan_usage": chat.budget.usage.snapshot()}), flush=True)
    else:
        with (
            local_runtime() as (port, names),
            patch.dict(os.environ, AI_TEACHER_OLLAMA_PORT=str(port)),
        ):
            if args.local not in names:
                parser.error("Choose an installed local text model.")
            run(LocalChat(args.local))


if __name__ == "__main__":
    main()
