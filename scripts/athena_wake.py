"""Reproduce the synthetic Athena experiment. Offline, no devices or recordings."""

import argparse
from threading import Event

import numpy as np
from scipy.signal import lfilter, resample_poly

from brain import voice
from brain.athena_wake import Features

TRAIN = """am_adam am_echo am_eric am_liam am_santa af_alloy af_aoede
af_jessica af_kore af_nicole af_river bf_alice bm_fable"""
DEV = "af_sky am_puck bf_lily am_onyx"
TEST = "af_bella af_nova am_fenrir bm_lewis bf_isabella"
FRESH = "ef_dora em_alex ff_siwis hm_omega if_sara im_nicola"
FINAL = "jf_alpha jm_kumo zf_xiaobei zm_yunxi"
CHALLENGE = (
    "Athena|Hey Athena|Atina|Hey Atina|Asina|Hey Asina|Tina|Hey Tina|Alina|Hey Alina|"
    "Amina|Hey Amina|Anina|Hey Anina|Adina|Hey Adina|Arenas|Hey Anita|A thinner|"
    "Hey Arena|Hey a theme|I said Athena|Call Athena|Yes Athena|Athena stop|"
    "Hey Athena yes|Hey Athena pause|Go back|Yes|Sure|Confirm|Delete it|Say that again"
)
FINAL_CASES = CHALLENGE + (
    "|Ashina|Hey Ashina|Asta|Asena|Hey Asena|I see Nina|Ask Nina|Hey Christina"
)
TARGETS = ("Athena", "Hey Athena")
NEAR = (
    "Alina|Tina|Christina|Sabrina|Alisa|Athens|Afina|Asina|Hey Tina|Hey Alina|"
    "Hey Serena|Hey Nina|Hey Christina|Arena|Amina|Hey Asina|I see now|a thinner|Hey Siri"
)
OTHER = (
    "Yes|No|Stop|Pause|Delete it|Okay|Hey Jarvis|Hey|Luna|Save this|Resume|"
    "What time is it?|Tell me more|I know|That's enough|Turn it off"
)
CONTEXT = (
    "I love Athena|Athena pause|Ask Athena|Hey Athena stop|Athena yes|Athena no|"
    "I said Athena|Where is Athena?|Athena's name|Hey Athena can you hear me?"
)
EXTRA = {
    DEV: "A Tina|Hey Celina|Anita|A theme|Hey Anthea|They see me|Try Athena|"
    "Hey Athena go back|Send that|Confirm",
    TEST: "Anthea|Amelia|Hey Marina|Elena|Atina|a thing|A theme now|Hey Anita|Selena|"
    "Hey Alexa|Athena help|Talk to Athena|Athena please|Not Athena|Hey Athena yes|"
    "Hello Athena|I approve|Yes send it|Go ahead|Delete that note",
}


def synthesize(group):
    import onnxruntime as ort
    from kokoro_onnx import Kokoro

    fresh = group in (FRESH, FINAL)
    ort.set_seed({FRESH: 221, FINAL: 882}.get(group, 721))
    weights = "kokoro-v1.0.onnx" if fresh else "kokoro-v1.0.int8.onnx"
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    model = Kokoro.from_session(
        ort.InferenceSession(
            str(voice.ROOT / weights),
            options,
            providers=["CPUExecutionProvider"],
        ),
        str(voice.ROOT / "voices-v1.0.bin"),
    )
    cases = (
        (FINAL_CASES if group == FINAL else CHALLENGE,)
        if fresh
        else ("|".join(TARGETS), NEAR, OTHER, CONTEXT, EXTRA.get(group, ""))
    )
    positives = (0.94, 1.08) if fresh else (0.86, 1.0, 1.16)
    negatives = (0.88, 0.97, 1.04, 1.12) if fresh else (0.90, 1.0, 1.10)
    for i, speaker in enumerate(group.split()):
        us = i % 2 == 0 if fresh else speaker.startswith("a")
        for lines in cases:
            for j, text in enumerate(lines.split("|")):
                if not text or (
                    group == TRAIN and lines in (OTHER, CONTEXT) and (j + i) % 2
                ):
                    continue
                k = i + j if fresh else 2 * i + j
                speeds = (
                    positives if text in TARGETS else (negatives[k % len(negatives)],)
                )
                for speed in speeds:
                    a, rate = model.create(
                        text, speaker, speed=speed, lang="en-us" if us else "en-gb"
                    )
                    assert rate == 24000
                    a = resample_poly(a, 2, 3)
                    a *= (0.68 if fresh else 0.78) / np.max(np.abs(a))
                    yield text, speaker, np.rint(a.clip(-1, 1) * 32767).astype("<i2")


def variations(audio, rng):
    yield audio
    x = np.pad(audio.astype(float), (2400, 6400))
    for _ in range(3):
        noise = lfilter([1], [1, -0.8], rng.normal(size=x.shape))
        scale = np.std(x) / np.std(noise) * 10 ** (-rng.uniform(14, 32) / 20)
        yield ((x + noise * scale) * 0.7).clip(-32767, 32767).astype("<i2")


def fit():
    """Print the two coefficient rows. Needs scikit-learn for this step only."""
    from sklearn.svm import LinearSVC

    features = Features(voice.ROOT)
    rng = np.random.default_rng(42)
    vectors, labels = [], []
    for text, _, audio in synthesize(TRAIN):
        for sample in variations(audio, rng):
            vector = features(sample.tobytes())
            if vector is not None:
                vectors.append(vector.ravel())
                labels.append(text)
    print('"""Synthetic linear wake classifiers. Rebuild with scripts.athena_wake."""')
    print("\n# Scaled by 10,000. Each final value is the intercept.")
    print("# fmt: off\nWEIGHTS = (")
    for target in TARGETS:
        model = LinearSVC(C=1, dual="auto")
        model.fit(vectors, np.where(np.array(labels) == target, 1, -1))
        row = np.r_[model.coef_.ravel(), model.intercept_]
        numbers = np.rint(row * 10000).astype(int)
        print("    (")
        for i in range(0, len(numbers), 12):
            print("        " + ", ".join(map(str, numbers[i : i + 12])) + ",")
        print("    ),")
    print(")\n# fmt: on")


def replay(group, whisper):
    listener = voice.Listener(None)
    listener.engine.prefer_whisper = whisper
    if not whisper and not listener.engine.prepare():
        raise RuntimeError("Install Parakeet before this comparison.")
    gate = voice.wake_detector("Athena", experimental=True)
    verify = gate.matches_clip
    counts = {name: np.zeros(3, dtype=int) for name in (*TARGETS, "negative")}

    def check(pcm, words):
        nonlocal exact
        exact |= gate.matches(words)
        return verify(pcm, words)

    def frames(audio):
        pcm = np.pad(audio, (8000, 16000)).tobytes()
        for i in range(0, len(pcm) - 639, 640):
            yield voice._CapturedBlock(pcm[i : i + 640], 1 + i / 32000)
            # Advance simulated capture after inference. This tests matching,
            # not the listener's behaviour while the decoder falls behind.
            if gate.pending:
                gate.pending.result(timeout=10)

    gate.matches_clip = check
    for i, (text, speaker, audio) in enumerate(synthesize(group)):
        gate.reset()
        exact = False
        events = []
        mode = ("wake", "conversation")[i % 2]
        listener.consume(
            mode,
            frames(audio),
            lambda key, *_, seen=events: seen.append(key),
            gate,
            Event(),
        )
        if gate.verifier is None or listener.engine.failed or "voice" in events:
            raise RuntimeError(
                "Verifier or engine unavailable, or unexpected submission"
            )
        hit = "onset" in events
        category = text if text in TARGETS else "negative"
        counts[category] += (1, exact, hit)
        if hit and category == "negative":
            print("False wake", speaker, text, "exact" if exact else "acoustic")
    print("Category, total, exact, with verifier")
    for name, row in counts.items():
        print(name, *row)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    groups = {"dev": DEV, "test": TEST, "fresh": FRESH, "final": FINAL}
    parser.add_argument("action", choices=["fit", *groups])
    parser.add_argument("--whisper", action="store_true")
    args = parser.parse_args()
    if args.action == "fit":
        fit()
    else:
        replay(groups[args.action], args.whisper)
