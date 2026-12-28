"""Exercise actual voice engines with generated audio in RAM, without opening devices."""

import os
from queue import Queue
from statistics import median
from threading import Event
from time import perf_counter, sleep
from unittest.mock import patch

import numpy as np
from scipy.signal import resample_poly

from brain.conversation import Conversation
from brain.desktop import local_runtime
from brain.live_session import LocalChat
from brain.provider_budget import ProviderBudget
from brain.voice import Listener, Speaker, synthesizer, wake_detector


def blocks(samples):
    for i in range(0, len(samples) - 319, 320):
        yield samples[i : i + 320].tobytes()


def presence_check(model, listener, sample):
    """Measure an actual local answer without the device, UI or a provider."""
    data = np.concatenate(
        [np.zeros(4800, dtype="int16"), sample, np.zeros(24000, dtype="int16")]
    )
    start = 0
    ready = Queue()
    errors = []
    elapsed = []

    def play(audio, rate, stop):
        first = np.flatnonzero(np.abs(audio) > 0.01)[0]
        ready.put(perf_counter() + int(first) / rate)

    speaker = Speaker(errors.append, play, lambda: model)

    def heard(key, value=""):
        if key == "voice":
            plan = Conversation().plan(value)
            assert plan.instant, value
            speaker.aside(plan.reply)

    def paced():
        for i, block in enumerate(blocks(data)):
            sleep(max(0, start + (i + 1) * 0.02 - perf_counter()))
            yield block

    try:
        speaker.warm()
        for _ in range(3):
            start = perf_counter()
            listener.consume("once", paced(), heard, None, Event())
            elapsed.append(
                round(ready.get(timeout=5) - start - 0.3 - len(sample) / 16000, 3)
            )
        assert not errors, errors
        print(
            "Local presence check, seconds to first signal",
            elapsed,
            "median",
            median(elapsed),
        )
    finally:
        speaker.close()


def main():
    start = perf_counter()
    model = synthesizer()
    print("Load", round(perf_counter() - start, 3))

    def render(text):
        t = perf_counter()
        data, sr = model.create(text, "af_heart", speed=1.05)
        print(
            "Render",
            round(perf_counter() - t, 3),
            "for",
            round(len(data) / sr, 2),
            "seconds",
        )
        assert sr == 24000 and np.max(np.abs(data)) > 0.02
        return (np.clip(resample_poly(data, 2, 3), -1, 1) * 30000).astype("int16")

    wake = render("Hey Jarvis!")
    question = render("Can you explain the diagram on the screen?")
    render("The first step is to look at the graph.")
    silence = np.zeros(20800, dtype="int16")
    listener = Listener(None)
    detector = wake_detector()
    # A desk impact and a short burst of filtered noise should neither
    # interrupt playback nor start a transcription during open listening.
    t = np.arange(8000) / 16000
    knock = (np.sin(2 * np.pi * 90 * t) * np.exp(-t * 45) * 28000).astype("int16")
    air = (
        np.random.default_rng(42).normal(size=len(t)) * np.sin(2 * np.pi * t) ** 2 * 600
    ).astype("int16")
    noise = np.concatenate([silence, knock, silence, air, silence])
    events = []
    listener.consume(
        "chat", blocks(noise), lambda k, v="": events.append(k), None, Event()
    )
    assert events == ["ready"], events
    print("Noise ignored without an interruption or decode")
    for mode, samples in [
        ("once", np.concatenate([silence, question, silence])),
        ("chat", np.concatenate([silence, question, silence, question, silence])),
        (
            "conversation",
            np.concatenate(
                [silence, wake, silence, question, noise, question, silence]
            ),
        ),
        (
            "wake",
            np.concatenate(
                [silence, silence, question, silence, wake, silence, question, silence]
            ),
        ),
    ]:
        events = []

        def record(key, value="", events=events):
            events.append((key, value, perf_counter()))

        listener.consume(mode, blocks(samples), record, detector, Event())
        print(mode, [(k, v) for k, v, _ in events])
        times = [t for k, _, t in events if k in ("decoding", "voice")]
        print("decode", [round(b - a, 3) for a, b in zip(times[::2], times[1::2])])
        phrases = [v for k, v, _ in events if k == "voice"]
        assert len(phrases) == (2 if mode in ("chat", "conversation") else 1)
        if mode == "conversation":
            assert [v for k, v, _ in events if k == "onset"] == ["", "follow"]
        assert all("diagram" in v.lower() for v in phrases)
    for phrase in ("Why does bread rise?", "Go on.", "Read the rest."):
        events = []
        samples = np.concatenate([silence[:4800], render(phrase), silence])
        listener.consume(
            "once",
            blocks(samples),
            lambda k, v="", events=events: events.append((k, v)),
            None,
            Event(),
        )
        heard = next(v for k, v in events if k == "voice")
        print("Short turn", heard)
        assert heard.lower().strip(".!?") == phrase.lower().strip(".!?")
    ready = Event()

    def output(audio, rate, stop):
        if rate == 24000 and len(audio) > 1000:
            ready.set()

    speaker = Speaker(print, output, lambda: model)
    t = perf_counter()
    speaker.feed("Look at the blue line. The rest")
    assert ready.wait(8)
    print("First sentence available before completion", round(perf_counter() - t, 3))
    speaker.close()
    # Pace the input as a real 16 kHz microphone would, including the pause.
    sample = render("What is the capital of Ireland?")
    presence_check(model, listener, render("Can you hear me?"))
    with (
        local_runtime() as (port, _),
        patch.dict(os.environ, AI_TEACHER_OLLAMA_PORT=str(port)),
    ):
        budget = ProviderBudget(plan=False)
        for name in ("qwen3:4b", "qwen3:8b", "qwen3-vl:2b"):
            chat = LocalChat(name, budget=budget)
            for attempt in ("cold", "warm"):
                marks = {}
                ready = Event()

                def heard(key, value="", marks=marks):
                    if key == "decoding":
                        marks["start"] = perf_counter()
                    if key == "voice":
                        marks["question"] = value

                def first(audio, rate, stop, marks=marks, ready=ready):
                    marks.setdefault("audio", perf_counter())
                    ready.set()

                def source(sample=sample, marks=marks):
                    start = perf_counter()
                    marks["speech_end"] = start + (len(silence) + len(sample)) / 16000
                    for i, block in enumerate(
                        blocks(np.concatenate([silence, sample, silence]))
                    ):
                        sleep(max(0, start + (i + 1) * 0.02 - perf_counter()))
                        yield block

                listener.consume("once", source(), heard, None, Event())
                delay = marks["start"] - marks["speech_end"]
                assert "ireland" in marks["question"].lower()
                errors = []
                speaker = Speaker(errors.append, first, lambda: model)
                prompt = marks["question"] + " Give a short answer in one sentence."
                marks["model"] = perf_counter()
                answer = ""
                for part in chat.stream(prompt, [], None, Event()):
                    if part:
                        marks.setdefault("token", perf_counter())
                    answer += part
                    speaker.feed(part)
                speaker.feed("", True)
                assert ready.wait(8) and "dublin" in answer.lower(), answer
                assert not errors, (errors, answer[:220])
                print(
                    name,
                    attempt,
                    "endpoint",
                    round(delay, 3),
                    "remaining decode",
                    round(marks["model"] - marks["start"], 3),
                    "first token",
                    round(marks["token"] - marks["model"], 3),
                    "estimated seconds to first audio",
                    round(delay + marks["audio"] - marks["start"], 3),
                    flush=True,
                )
                speaker.close()


if __name__ == "__main__":
    main()
