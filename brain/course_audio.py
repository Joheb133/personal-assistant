"""English transcription of explicitly selected player audio, local CPU only."""

import base64
import hashlib
from pathlib import Path
from urllib.request import urlopen

WEIGHTS = Path(__file__).resolve().parents[1] / "data" / "whisper-base.en"
REV = "3d3d5dee26484f91867d81cb899cfcf72b96be6c"
FILES = {
    "config.json": "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb",
    "vocabulary.txt": "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    "tokenizer.json": "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    "model.bin": "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef",
}


def install():
    WEIGHTS.mkdir(parents=True, exist_ok=True)
    for name, expected in FILES.items():
        dest = WEIGHTS / name
        if dest.exists() and hashlib.sha256(dest.read_bytes()).hexdigest() == expected:
            continue
        with urlopen(
            f"https://huggingface.co/Systran/faster-whisper-base.en/resolve/{REV}/{name}",
            timeout=90,
        ) as response:
            data = response.read(160_000_000)
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"Bad checksum for {name}")
        dest.write_bytes(data)


class Transcriber:
    def __init__(self, *, can_transcribe=None):
        self.model = None
        self.hotwords = None
        self.can_transcribe = can_transcribe

    def decode(self, pcm, start, end):
        """Map 16 kHz mono samples to media time. Playback speed can differ from wall time."""
        import numpy as np

        if not (0 < end - start <= 100) or len(pcm) > 900_000:
            raise ValueError("Invalid audio window")
        samples = (
            np.frombuffer(base64.b64decode(pcm, validate=True), dtype="<i2").astype(
                "float32"
            )
            / 32768
        )
        if len(samples) < 4000 or np.max(np.abs(samples)) < 0.003:
            return []
        segments = self._segments(samples, vad=True)
        factor = (end - start) * 16000 / len(samples)
        return [
            (round(float(min(end, start + s.end * factor)), 3), s.text.strip())
            for s in segments
            if s.no_speech_prob < 0.7 and s.text.strip()
        ]

    def words(self, pcm):
        import numpy as np

        samples = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
        if len(samples) < 3200 or np.max(np.abs(samples)) < 0.003:
            return ""
        return " ".join(
            s.text.strip()
            for s in self._segments(samples, vad=False)
            if s.no_speech_prob < 0.6 and s.text.strip()
        )

    def _segments(self, samples, vad):
        if self.model is None:
            from faster_whisper import WhisperModel

            if not all((WEIGHTS / f).exists() for f in FILES):
                raise ValueError("Install the local transcription model first")
            self.model = WhisperModel(
                str(WEIGHTS),
                device="cpu",
                compute_type="int8",
                cpu_threads=4,
                local_files_only=True,
            )
        # A private comparison can be cancelled during the first model load.
        if self.can_transcribe is not None and not self.can_transcribe():
            return ()
        segments, _ = self.model.transcribe(
            samples,
            language="en",
            # Short questions often hinge on just the first two words. Compare
            # alternate readings during the existing end-of-speech pause.
            beam_size=3 if not vad and len(samples) <= 10 * 16000 else 1,
            word_timestamps=False,
            condition_on_previous_text=False,
            hotwords=None if vad else self.hotwords,
            vad_filter=vad,
            vad_parameters={"min_silence_duration_ms": 500},
        )
        return segments


if __name__ == "__main__":
    install()
