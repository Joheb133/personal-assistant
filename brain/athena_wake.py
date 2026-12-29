"""Whole-utterance features for the optional local Athena wake check."""

from . import speech_models


class Features:
    """Use the installed openWakeWord front end with no streaming history."""

    def __init__(self, root):
        import onnxruntime as ort

        options = speech_models.session_options(1)

        def session(name):
            return ort.InferenceSession(
                str(root / name), options, providers=["CPUExecutionProvider"]
            )

        self.mel = session("melspectrogram.onnx")
        self.embedding = session("embedding_model.onnx")

    def __call__(self, pcm):
        import numpy as np

        if not 6400 <= len(pcm) < 180 * 640 or len(pcm) % 2:
            return None
        samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
        peak = np.max(np.abs(samples))
        if peak < 100:
            return None
        samples *= 12000 / peak

        # Ignore variable lead-in and endpoint silence. Include everything
        # between the first and last active 10 ms bins, never a sliding hit.
        bins = np.pad(samples, (0, -len(samples) % 160)).reshape(-1, 160)
        rms = np.sqrt(np.mean(bins**2, axis=1))
        active = np.flatnonzero(rms >= 0.075 * rms.max())
        first, end = active[0], active[-1] + 1
        if not 20 <= end - first <= 155:
            return None
        audio = np.pad(samples[first * 160 : end * 160], 6400)
        mel = self.mel.run(None, {"input": audio[None]})[0].squeeze() / 10 + 2
        offsets = np.linspace(0, len(mel) - 76, 7).round().astype(int)
        windows = np.stack([mel[i : i + 76] for i in offsets])[..., None]
        features = self.embedding.run(None, {"input_1": windows})[0].reshape(7, 96)
        return features / np.linalg.norm(features, axis=1, keepdims=True)


class Verifier:
    def __init__(self, root):
        import numpy as np

        from .athena_weights import WEIGHTS

        self.features = Features(root)
        self.weights = np.asarray(WEIGHTS) / 10000

    def __call__(self, pcm, hey):
        vector = self.features(pcm)
        if vector is None:
            return False
        # Require the specific form heard by the recogniser. A strong match
        # for "Hey Athena" cannot rescue a single-word transcript or vice versa.
        row = self.weights[int(hey)]
        # Above the largest negative margin on the development voices,
        # including mentions which the transcript veto would also reject.
        return bool(row[:-1] @ vector.ravel() + row[-1] >= 0.90)


def load(root):
    try:
        if not all(
            (root / n).is_file()
            for n in ("melspectrogram.onnx", "embedding_model.onnx")
        ):
            return None
        return Verifier(root)
    except Exception:  # noqa: BLE001 - custom phrases still work with ASR alone
        return None
