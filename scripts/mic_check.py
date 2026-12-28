"""Check the configured input and optional wake scores without saving or decoding speech."""

import argparse
import time

import numpy as np
import sounddevice as sd

from brain.voice import MicBuffer, preferences, resolve, wake_detector


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wake", action="store_true")
    parser.add_argument("--seconds", type=int, default=8, choices=range(1, 61))
    args = parser.parse_args()
    prefs = preferences()
    device, channels, name = resolve(sd, "input", prefs["input"])
    channel = prefs["channel"]
    detector = wake_detector() if args.wake else None
    buf = MicBuffer()
    print(f"{name} | channel {channel} | 16 kHz | no recording", flush=True)
    with sd.RawInputStream(
        device=device,
        channels=channels,
        samplerate=16000,
        dtype="int16",
        blocksize=320,
        callback=buf.receive,
    ):
        print("Say Hey Jarvis." if detector else "Speak now.", flush=True)
        start = time.monotonic()
        group = []
        for i in range(args.seconds):
            peak = np.zeros(channels)
            score = 0
            for _ in range(50):
                block, _ = buf.read(320)
                samples = np.frombuffer(block, dtype=np.int16).reshape(-1, channels)
                levels = np.abs(samples.astype(np.int32)).max(axis=0)
                peak = np.maximum(peak, levels)
                if detector:
                    selected = (
                        levels.argmax() if channel == "Auto" else int(channel) - 1
                    )
                    group.append(samples[:, selected])
                    if len(group) == 4:
                        score = max(
                            score, *detector.predict(np.concatenate(group)).values()
                        )
                        group.clear()
            meters = " | ".join(
                f"Input {j}: {20 * np.log10(v / 32768):.1f} dBFS"
                if v
                else f"Input {j}: zero"
                for j, v in enumerate(peak, 1)
            )
            result = (
                f" | wake {score:.3f}" + (" DETECTED" if score >= 0.5 else "")
                if detector
                else ""
            )
            print(f"{i + 1}s | {meters}{result}", flush=True)
        print(f"{args.seconds * 50} blocks in {time.monotonic() - start:.2f}s")


if __name__ == "__main__":
    main()
