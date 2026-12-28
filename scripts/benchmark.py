"""Run from the checkout using python -m scripts.benchmark; synthetic data only."""

import argparse
import ctypes
import json
import os
import platform
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from importlib.metadata import version
from math import ceil
from pathlib import Path

from brain import retrieval

SCHEMA = """
CREATE TABLE documents(ref TEXT PRIMARY KEY,title,body,kind,vault,status,captured_at,meta,revision,path);
CREATE TABLE links(src TEXT,dst TEXT,PRIMARY KEY(src,dst));
CREATE INDEX incoming_link ON links(dst);
"""

# Each item is (query, expected title, expected passage).
LABELS = [
    (
        "returning home and personal growth",
        "Learning Sesotho to explore my country",
        "Who was the kid who left? Who was the kid who came back?",
    ),
    (
        "consciousness Searle",
        "Philosophy seminar",
        "John Searle on artificial intelligence and consciousness",
    ),
    (
        "languages to study",
        "Spanish class",
        "Vocabulary and grammar from my French and Spanish lessons",
    ),
    (
        "digital camera optics",
        "Photography",
        "I like changing the lens aperture when taking photographs.",
    ),
    ("distributed tracing", "Backend", "Tracing failures in distributed applications"),
    (
        "turn a novel into cinema",
        "Adaptations",
        "The director based his film on my favourite book.",
    ),
    ("playlist for a long run", "Exercise", "Music to listen to while jogging"),
    ("a classic strategy board game", "Chess", "Queens and knights defend the king."),
]
TOPICS = [
    "meal prep",
    "gardening",
    "interior decoration",
    "sailing",
    "computing",
    "professional writing",
    "scientific method",
    "running shoes",
    "shopping",
    "patterns in jazz",
    "cooking",
    "bicycle repairs",
    "infrastructure",
    "digital art",
    "home improvements",
    "cinema",
    "file formats",
    "translations",
]


def corpus(size):
    for i, (_, title, text) in enumerate(LABELS):
        yield str(i), title, text
    for i in range(len(LABELS), size):
        a, b = TOPICS[i % len(TOPICS)], TOPICS[i // len(TOPICS) % len(TOPICS)]
        yield (
            str(i),
            f"Notebook {i}: {a}",
            f"Compare {a} to {b}. Notes from experiment {i}.",
        )


def peak_mib():
    if sys.platform == "win32":
        counters = (ctypes.c_size_t * 10)()
        # PROCESS_MEMORY_COUNTERS starts with two DWORDs then PeakWorkingSetSize.
        ok = ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.c_void_p(-1), ctypes.byref(counters), ctypes.sizeof(counters)
        )
        return round(counters[1] / (1024**2), 1) if ok else None
    import resource

    return round(
        resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        / (1024**2 if sys.platform == "darwin" else 1024),
        1,
    )


def measure(conn, mode, rounds):
    os.environ["AI_TEACHER_EMBEDDINGS"] = mode
    latencies = []
    hits = []
    for n in range(rounds):
        for i, (query, _, _) in enumerate(LABELS):
            start = time.perf_counter()
            result = retrieval.search(conn, query, 5)
            latencies.append((time.perf_counter() - start) * 1000)
            if result["semantic"] != (mode == "on"):
                raise RuntimeError(result["warnings"])
            if not n and str(i) in [r["ref"] for r in result["results"]]:
                hits.append(i)
    return {
        "median_ms": round(statistics.median(latencies), 2),
        "p95_ms": round(sorted(latencies)[ceil(0.95 * len(latencies)) - 1], 2),
        "hits": hits,
    }


def run(size, rounds):
    with tempfile.TemporaryDirectory() as root:
        path = Path(root) / "synthetic.db"
        conn = sqlite3.connect(path)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(SCHEMA)
            conn.execute("BEGIN")
            retrieval.init(conn)
            start = time.perf_counter()
            for item in corpus(size):
                conn.execute(
                    "INSERT INTO documents(ref,title,body) VALUES(?,?,?)", item
                )
                retrieval.upsert(conn, *item)
            conn.commit()
            lexical_time = time.perf_counter() - start
            lexical = measure(conn, "off", rounds)
            os.environ["AI_TEACHER_EMBEDDINGS"] = "on"
            start = time.perf_counter()
            if warning := retrieval.flush(conn):
                raise RuntimeError(warning)
            conn.commit()
            embedding_time = time.perf_counter() - start
            hybrid = measure(conn, "on", rounds)
            print(
                json.dumps(
                    {
                        "size": size,
                        "lexical_s": round(lexical_time, 2),
                        "embedding_s": round(embedding_time, 2),
                        "disk_mib": round(path.stat().st_size / 1024**2, 1),
                        "peak_mib": peak_mib(),
                        "lexical": lexical,
                        "hybrid": hybrid,
                    }
                ),
                flush=True,
            )
        finally:
            conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes", type=int, nargs="+", default=[1000, 10000, 200000])
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    print(
        platform.platform(),
        sys.version,
        sqlite3.sqlite_version,
        shutil.disk_usage(".").free,
        {
            pkg: version(pkg)
            for pkg in ["numpy", "safetensors", "tokenizers", "sqlite-vec"]
        },
        flush=True,
    )
    for count in args.sizes:
        run(count, args.rounds)
