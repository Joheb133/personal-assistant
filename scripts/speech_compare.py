"""Compare local recognition on fixed, generated inputs. No devices, vault, or cloud."""

import re
from statistics import median
from time import perf_counter

import numpy as np
from scipy.signal import resample_poly

from brain.course_audio import Transcriber
from brain.speech_models import MicrophoneTranscriber
from brain.voice import synthesizer

QUESTIONS = (
    "Where did the word siren come from?",
    "No, I said siren. Where do they come from?",
    "Are sirens from Greek mythology?",
    "Wait, do Romans have a mythology?",
    "What is iron made of?",
    "How do noise cancelling headphones work?",
    "Why does bread rise?",
    "Did John Searle write about artificial intelligence?",
    "Help me understand backpropagation.",
    "Explain the Chinese room argument.",
    "Go on.",
    "Read the rest.",
    "Please pause the answer.",
    "No questions tonight.",
)


def words(text):
    return re.findall(r"\w+", text.lower().replace("cancelling", "canceling"))


def samples(synth):
    rng = np.random.default_rng(216)
    for voice in ["af_heart", "bm_george", "bf_emma", "am_michael"]:
        for question in QUESTIONS:
            audio, rate = synth.create(question, voice, speed=1.05)
            assert rate == 24000
            speech = resample_poly(audio, 2, 3).astype("float32")
            for noisy in (False, True):
                wave = np.pad(speech, (3700, 3200))
                if noisy:
                    wave = (
                        wave + np.std(speech) * 0.18 * rng.standard_normal(len(wave))
                    ) * 0.21
                pcm = (np.clip(wave, -1, 1) * 30000).astype("<i2").tobytes()
                yield voice, question, noisy, pcm


def main():
    new = MicrophoneTranscriber()
    if not new.prepare():
        raise RuntimeError("Install Parakeet with python -m brain.speech_models")
    old = Transcriber()
    synth = synthesizer()
    rows = []
    for voice, question, noisy, pcm in samples(synth):
        for name, engine in (("Whisper", old), ("Parakeet", new)):
            start = perf_counter()
            result = engine.words(pcm)
            ms = round((perf_counter() - start) * 1000)
            if new.failed:
                raise RuntimeError("Parakeet failed during comparison.")
            matched = words(result) == words(question)
            rows.append((name, matched, ms))
            if not matched:
                print(
                    name,
                    voice,
                    "quiet + noise" if noisy else "clean",
                    question,
                    "=>",
                    result,
                )
    for name in ("Whisper", "Parakeet"):
        seen = [(match, ms) for key, match, ms in rows if key == name]
        print(
            name,
            sum(match for match, _ in seen),
            "/",
            len(seen),
            "matched, median",
            median(ms for _, ms in seen),
            "ms",
        )


if __name__ == "__main__":
    main()
