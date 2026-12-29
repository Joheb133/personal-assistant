"""Optional higher quality local speech. Only the explicit installer uses the network."""

import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

from . import turbo_assets
from .course_audio import Transcriber
from .turbo import Turbo

DATA = Path(__file__).resolve().parents[1] / "data"
PARAKEET = "parakeet-v3"
REPO = "https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx/resolve/14bad591109f9512ad41f964d38c55b3c5d4a67e"
FILES = {
    "config.json": (
        221,
        "eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c",
    ),
    "vocab.txt": (
        93939,
        "d58544679ea4bc6ac563d1f545eb7d474bd6cfa467f0a6e2c1dc1c7d37e3c35d",
    ),
    "nemo128.onnx": (
        138778,
        "52a876971ab68a567d3654ae5790234601146ca2808381204e00fdc5b99a3c07",
    ),
    "decoder_joint-model.int8.onnx": (
        23543873,
        "4a4a463225c6fb65618ce2d26b4a38e825a372a170b7dcbc1cd23a3e6d6dc5b0",
    ),
    "encoder-model.int8.onnx": (
        636386400,
        "9aae7296cc0207f48dab8f983a8a359ec21cf7bdc224d0e70af1a817681cc441",
    ),
}
KOKORO = "kokoro-v1.0.onnx"
KOKORO_SIZE = 325532387


def turbo_root():
    return DATA / "whisper-turbo"


def require_turbo():
    if not turbo_assets.supported():
        raise ValueError(turbo_assets.UNSUPPORTED)
    if not turbo_assets.available(turbo_root()):
        raise ValueError(turbo_assets.MISSING)


def load_turbo(*, stop=None):
    """Open installed, verified files only. The caller owns close()."""
    return Turbo(turbo_root(), stop)


def _install(dest, url, size, expected):
    dest.parent.mkdir(exist_ok=True, parents=True)
    if dest.exists():
        with dest.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() == expected:
                return
    with TemporaryDirectory(dir=dest.parent) as work:
        path = Path(work) / dest.name
        digest = hashlib.sha256()
        with path.open("wb") as temp, urlopen(url, timeout=180) as source:
            while chunk := source.read(1024 * 1024):
                if temp.tell() + len(chunk) > size:
                    raise ValueError(f"Oversized download for {dest.name}")
                temp.write(chunk)
                digest.update(chunk)
        if path.stat().st_size != size or digest.hexdigest() != expected:
            raise ValueError(f"Bad checksum for {dest.name}")
        path.replace(dest)


def install():
    for name, (size, checksum) in FILES.items():
        _install(DATA / PARAKEET / name, f"{REPO}/{name}", size, checksum)
    _install(
        DATA / "voice" / KOKORO,
        f"https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/{KOKORO}",
        KOKORO_SIZE,
        "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
    )


def session_options(limit=8):
    import onnxruntime as ort

    opt = ort.SessionOptions()
    opt.intra_op_num_threads = min(limit, max(1, (os.cpu_count() or 8) // 2))
    opt.add_session_config_entry("session.intra_op.allow_spinning", "0")
    return opt


def installed():
    root = DATA / PARAKEET
    return all(
        (root / name).is_file() and (root / name).stat().st_size == size
        for name, (size, _) in FILES.items()
    )


def load_parakeet():
    import onnx_asr

    if not installed():
        raise FileNotFoundError("Run python -m brain.speech_models first.")
    # An existing local directory and no repository ID force offline loading.
    return onnx_asr.load_model(
        None,
        path=DATA / PARAKEET,
        quantization="int8",
        providers=["CPUExecutionProvider"],
        sess_options=session_options(6),
    )


class MicrophoneTranscriber(Transcriber):
    """Microphone only. Source audio and timestamps stay on the CPU transcriber."""

    def __init__(self):
        super().__init__()
        self.parakeet = None
        self.failed = False
        self.prefer_whisper = False
        self.turbo = None

    def close_turbo(self):
        if self.turbo is not None:
            self.turbo.close()
            self.turbo = None

    def prepare(self):
        if (
            self.turbo is not None
            or self.prefer_whisper
            or self.hotwords
            or self.failed
        ):
            return False
        if self.parakeet is None:
            try:
                self.parakeet = load_parakeet()
            except Exception:  # noqa: BLE001 - optional local runtime or weights unavailable
                self.failed = True
                return False
        return True

    def words(self, pcm):
        if self.turbo is not None:
            return self.turbo.words(pcm, hotwords=self.hotwords)

        import numpy as np

        samples = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768
        if len(samples) < 3200 or np.max(np.abs(samples)) < 0.003:
            return ""
        if self.prepare():
            try:
                return self.parakeet.recognize(samples).strip()
            except Exception:  # noqa: BLE001 - retry this same turn on local Whisper
                self.parakeet = None
                self.failed = True
        return super().words(pcm)


if __name__ == "__main__":
    install()
