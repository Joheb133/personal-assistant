"""Accelerated five-hour playback clock. Synthetic captions, no network or private notes."""

import tempfile
import time
from pathlib import Path
from unittest.mock import patch

from brain.activity import Activity
from brain.memory import MemoryService


def main(folder):
    service = MemoryService(folder / "vault", folder / "replay.db", {}, watch=True)
    wall = time.perf_counter()
    cpu = time.process_time()
    tick = 0
    peak = 0
    try:
        with patch(
            "socket.create_connection", side_effect=AssertionError("Unexpected network")
        ):
            a = Activity(
                service,
                {
                    "kind": "video",
                    "title": "Synthetic replay",
                    "url": "https://study.invalid/trace",
                },
                timer=lambda: tick,
            )
            for i in range(20_001):
                tick = round(i * 0.6, 2)
                assert a.observe(
                    {
                        "seq": i,
                        "at": round(i * 0.9, 2),
                        "rate": 1.5,
                        "session": a.session,
                        "epoch": 0,
                        "playing": True,
                        "caption": f"Example {i // 4} uses partial derivatives and local gradients.",
                    }
                )
                peak = max(peak, len(a.recent))
            assert a.state["covered"] == [[0, 18000]]
            assert peak <= 240 and len(a.counters) <= 12
            a.stop()
            assert not a.recent
            print(
                "Media seconds",
                a.position,
                "simulated wall seconds",
                tick,
                "peak cues",
                peak,
                "outline groups",
                len(a.state["outline"]),
                "elapsed",
                round(time.perf_counter() - wall, 2),
                "CPU seconds",
                round(time.process_time() - cpu, 2),
            )
    finally:
        service.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        main(Path(t))
