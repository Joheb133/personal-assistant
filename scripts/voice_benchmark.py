"""Time three voice loading policies in a private runtime. No devices or vaults.

Run with python -m scripts.voice_benchmark on a machine with local voice assets.
Each pair starts unloaded. Cold evicts again before the follow-up, hold uses the
normal 60-second lease and wake also starts loading on the microphone onset
event. A generated question is replayed at real speed. Speech models stay warm.
Time ends at the first non-silent output sample available to the playback layer,
excluding the physical audio device. VRAM is Ollama's resident model estimate.
"""

import argparse
import json
import os
from http.client import HTTPConnection
from statistics import median
from threading import Event, Thread
from time import perf_counter, sleep
from unittest.mock import patch

import numpy as np
from scipy.signal import resample_poly

from brain.desktop import local_runtime
from brain.live_session import LocalChat, VoiceWarmup
from brain.voice import Listener, Speaker, synthesizer
from scripts.voice_smoke import blocks


def runtime(port, path, payload=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=60)
    try:
        if payload is None:
            conn.request("GET", "/api/" + path)
        else:
            conn.request("POST", "/api/" + path, json.dumps(payload))
        reply = conn.getresponse()
        if reply.status != 200:
            raise RuntimeError(f"Local {path} failed with status {reply.status}")
        return json.load(reply)
    finally:
        conn.close()


def vram(port):
    return sum(model["size_vram"] for model in runtime(port, "ps")["models"]) / 2**20


def unload(port, name):
    if runtime(port, "ps")["models"]:
        runtime(
            port,
            "chat",
            {"model": name, "messages": [], "stream": False, "keep_alive": 0},
        )
        for _ in range(120):
            if not runtime(port, "ps")["models"]:
                return
            sleep(0.1)
        raise TimeoutError("Cold start requires the prior model to unload")


def monitor(stop, lag):
    """Scheduling jitter as a proxy for responsiveness, not graphics performance."""
    while True:
        t = perf_counter()
        if stop.wait(0.05):
            return
        lag.append((perf_counter() - t - 0.05) * 1000)


def one_turn(chat, warmup, sample, history, synth, listener):
    silence = np.zeros(20800, dtype="int16")
    samples = np.concatenate([silence[:4800], sample, silence])
    marks = {}
    ready = Event()
    errors = []

    def source():
        start = perf_counter()
        marks["end"] = start + 0.3 + len(sample) / 16000
        for i, block in enumerate(blocks(samples)):
            sleep(max(0, start + (i + 1) * 0.02 - perf_counter()))
            yield block

    def heard(key, value=""):
        if key == "onset" and warmup:
            warmup.start(chat, enabled=True)
        if key == "voice":
            marks["question"] = value

    def first(audio, rate, stop):
        signal = np.flatnonzero(np.abs(audio) > 0.01)
        if signal.size:
            marks.setdefault("audio", perf_counter() + signal[0] / rate)
            ready.set()

    listener.consume("once", source(), heard, None, Event())
    question = marks["question"] + " Answer in one short sentence."
    assert "ireland" in question.lower(), question
    speaker = Speaker(errors.append, first, lambda: synth)
    try:
        answer = ""
        for part in chat.stream(question, history, None, Event()):
            answer += part
            speaker.feed(part)
        speaker.feed("", True)
        if not ready.wait(10) or "dublin" not in answer.lower():
            raise RuntimeError((answer, errors))
        history.extend(
            [
                {"role": "user", "content": question},
                {"role": "assistant", "content": answer},
            ]
        )
        return round(marks["audio"] - marks["end"], 3)
    finally:
        speaker.close()


def run(name, rounds):
    synth = synthesizer()
    data, rate = synth.create("What is the capital of Ireland?", "af_heart", speed=1.05)
    assert rate == 24000
    sample = (np.clip(resample_poly(data, 2, 3), -1, 1) * 30000).astype("int16")
    listener = Listener(None)
    listener.engine.words(sample.tobytes())
    chat = LocalChat(name)
    results = {mode: [] for mode in ("cold", "hold", "wake")}
    with (
        local_runtime() as (port, names),
        patch.dict(os.environ, AI_TEACHER_OLLAMA_PORT=str(port)),
    ):
        if name not in names:
            raise ValueError(f"{name} must be installed locally.")
        print(
            json.dumps({"model": name, "idle_mib": vram(port), "rounds": rounds}),
            flush=True,
        )
        for i in range(rounds):
            for mode, pairs in results.items():
                unload(port, name)
                history = []
                warmup = VoiceWarmup() if mode == "wake" else None
                stop = Event()
                lag = []
                worker = Thread(target=monitor, args=(stop, lag), daemon=True)
                worker.start()
                try:
                    first = one_turn(chat, warmup, sample, history, synth, listener)
                    if mode == "cold":
                        unload(port, name)
                    resident = vram(port)
                    follow = one_turn(chat, warmup, sample, history, synth, listener)
                finally:
                    stop.set()
                    worker.join()
                row = {
                    "first_s": first,
                    "follow_s": follow,
                    "between_mib": round(resident, 1),
                    "jitter_max_ms": round(max(lag), 2),
                }
                print(json.dumps({"pair": i + 1, "policy": mode, **row}), flush=True)
                pairs.append(row)
        for mode, pairs in results.items():
            summary = {}
            for key in pairs[0]:
                numbers = [r[key] for r in pairs]
                summary[key] = {
                    "median": round(median(numbers), 3),
                    "worst": max(numbers),
                }
            print(json.dumps({"policy": mode, "summary": summary}), flush=True)
        start = perf_counter()
        while runtime(port, "ps")["models"] and perf_counter() - start < 75:
            sleep(1)
        print(
            json.dumps(
                {
                    "after_idle_mib": vram(port),
                    "idle_s": round(perf_counter() - start, 1),
                }
            ),
            flush=True,
        )
        if runtime(port, "ps")["models"]:
            raise TimeoutError("Model did not expire after the conversation")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="qwen3:8b")
    parser.add_argument("--rounds", default=10, type=int)
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("--rounds must be at least one")
    run(args.model, args.rounds)
