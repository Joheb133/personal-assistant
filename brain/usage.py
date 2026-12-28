"""Session-only ChatGPT counters. No prompt, response or account identifiers."""

from contextvars import ContextVar
from threading import Lock
from time import monotonic

branch = ContextVar("usage_branch", default="main")


def token_counts(raw):
    if not isinstance(raw, dict):
        return {}
    counts = {}
    for key in ("input_tokens", "output_tokens", "total_tokens"):
        value = raw.get(key)
        if type(value) is int and 0 <= value < 2**53:
            counts[key] = value
    for parent, key in (
        ("input_tokens", "cached_tokens"),
        ("output_tokens", "reasoning_tokens"),
    ):
        details = raw.get(parent + "_details")
        value = details.get(key) if isinstance(details, dict) else None
        if type(value) is int and 0 <= value <= counts.get(parent, -1):
            counts[key] = value
    return counts


def quota(headers):
    windows = {}
    for name in ("primary", "secondary"):
        prefix = "x-codex-" + name + "-"
        try:
            used = float(headers[prefix + "used-percent"])
            minutes = int(headers.get(prefix + "window-minutes", 0))
        except (KeyError, ValueError, OverflowError):
            continue
        if 0 <= used <= 100 and 0 <= minutes <= 525600:
            windows[name] = {"used_percent": used, "minutes": minutes}
    return windows


class Usage:
    def __init__(self, limit):
        self.origin = monotonic()
        self.limit = limit
        self.lock = Lock()
        self.calls = []
        self.windows = {}
        self.version = 0

    def start(self, model):
        with self.lock:
            index = len(self.calls)
            self.calls.append(
                {
                    "model": model,
                    "branch": branch.get(),
                    "running": True,
                    "start_ms": round((monotonic() - self.origin) * 1000),
                }
            )
            self.version += 1
            return index

    def update(self, index, **fields):
        with self.lock:
            if windows := fields.get("quota"):
                self.windows = windows
            self.calls[index].update(fields)
            self.version += 1

    def snapshot(self):
        with self.lock:
            return {
                "session_limit": self.limit,
                "last_quota": self.windows.copy(),
                "calls": [dict(row) for row in self.calls],
            }

    def display(self):
        data = self.snapshot()
        calls = data["calls"]
        totals = []
        for field, label in (
            ("input_tokens", "in"),
            ("cached_tokens", "cached"),
            ("output_tokens", "out"),
            ("reasoning_tokens", "reasoning"),
        ):
            values = [row[field] for row in calls if field in row]
            number = f"{sum(values):,}" if values else "--"
            if values and len(values) < len(calls):
                number += f" ({len(values)}/{len(calls)} reported)"
            totals.append(f"{number} {label}")
        limits = []
        for name, window in data["last_quota"].items():
            period = str(window["minutes"]) + " min" if window["minutes"] else name
            limits.append(f"{period} {window['used_percent']:g}% used")
        quota_text = (
            "Last reported quota: " + ", ".join(limits)
            if limits
            else "Plan quota unavailable - see Manage usage"
        )
        summary = f"Session requests {len(calls)}/{self.limit} | " + " | ".join(totals)
        running = sum(row["running"] for row in calls)
        if running:
            summary += f" | {running} running"
        rows = []
        for i, row in enumerate(calls, 1):
            state = "running" if row["running"] else f"{row['elapsed_ms']} ms"
            values = " / ".join(
                str(row.get(k, "--"))
                for k in (
                    "input_tokens",
                    "cached_tokens",
                    "output_tokens",
                    "reasoning_tokens",
                )
            )
            rows.append(f"{i}. {row['model']} ({row['branch']}) {values} | {state}")
        return summary + "\n" + quota_text, "\n".join(rows)
