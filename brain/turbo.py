"""A resident local Whisper worker. Keep native failures out of both clients."""

import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import Future
from pathlib import Path
from threading import Thread

from . import turbo_assets as assets
from .turbo_assets import TurboError

FAILED = (
    "Turbo stopped. Check the Vulkan driver and restart the mic or choose Automatic."
)


def spellings(terms):
    if (
        not isinstance(terms, list)
        or len(terms) > 8
        or any(
            not isinstance(term, str)
            or not re.fullmatch(r"[\w #+.'’\-]{1,32}", term)
            or not any(c.isalpha() for c in term)
            for term in terms
        )
    ):
        raise ValueError("Use up to eight short names or terms, 32 characters each.")
    return ", ".join(dict.fromkeys(terms)) or None


class Turbo:
    """One caller at a time, as serialised by Listener.decode_lock."""

    def __init__(self, root, stop=None):
        if not assets.supported():
            raise TurboError(assets.UNSUPPORTED)
        if not assets.available(root):
            raise TurboError(assets.MISSING)
        self.stop = stop
        self.process = None
        self._check_stop()
        try:
            self.process = subprocess.Popen(
                [
                    sys.executable,
                    "-B",
                    "-E",
                    "-s",
                    "-m",
                    "brain.turbo_native",
                    str(root),
                ],
                cwd=Path(__file__).resolve().parents[1],
                # Keep account credentials and backend/plugin overrides out of
                # the child. Supply Windows and driver cache locations only.
                env={
                    key: os.environ[key]
                    for key in (
                        "SYSTEMROOT",
                        "WINDIR",
                        "SYSTEMDRIVE",
                        "PROCESSOR_ARCHITECTURE",
                        "TEMP",
                        "TMP",
                        "USERPROFILE",
                        "APPDATA",
                        "LOCALAPPDATA",
                    )
                    if key in os.environ
                },
                creationflags=subprocess.CREATE_NO_WINDOW,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            raise TurboError(FAILED) from None
        if self._exchange().get("ready") is not True:
            self.close()
            raise TurboError(FAILED)

    def _check_stop(self):
        if self.stop is not None and self.stop.is_set():
            raise TurboError("Turbo transcription cancelled.")

    def _exchange(self, pcm=None, prompt=None):
        process = self.process
        if process is None:
            raise TurboError(FAILED)
        reply = Future()

        def run():
            try:
                if pcm is not None:
                    header = json.dumps([len(pcm), prompt]).encode() + b"\n"
                    process.stdin.write(header)
                    process.stdin.write(pcm)
                    process.stdin.flush()
                reply.set_result(json.loads(process.stdout.readline(128 * 1024)))
            except (OSError, ValueError):
                reply.set_exception(TurboError(FAILED))

        Thread(target=run, daemon=True).start()
        deadline = time.monotonic() + 60
        try:
            while True:
                self._check_stop()
                if time.monotonic() > deadline:
                    raise TurboError(
                        "Turbo timed out. Restart the mic or choose Automatic."
                    )
                try:
                    result = reply.result(timeout=0.1)
                    break
                except TimeoutError:
                    continue
            self._check_stop()
            if not isinstance(result, dict):
                raise TurboError(FAILED)
            if result.get("error"):
                raise TurboError(result["error"])
            return result
        except TurboError:
            process.kill()
            self.close()
            raise

    def words(self, pcm, *, hotwords=None):
        if not isinstance(pcm, bytes) or len(pcm) % 2 or len(pcm) > 60 * 32000:
            raise ValueError("Use up to 60 seconds of 16 kHz mono PCM16 audio.")
        if hotwords is not None:
            if not isinstance(hotwords, str) or len(hotwords) > 512:
                raise ValueError("Use up to eight comma-separated spellings.")
            hotwords = spellings([s.strip() for s in hotwords.split(",") if s.strip()])
        self._check_stop()
        text = self._exchange(pcm, hotwords).get("text")
        if not isinstance(text, str):
            raise TurboError(FAILED)
        return text

    def close(self):
        process, self.process = self.process, None
        if process is None:
            return
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()
