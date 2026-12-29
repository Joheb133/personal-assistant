# Standalone Athena wake checks

**29 December 2026 · local CPU trial on e846392 with the wake changes.** Compare exact recognition with an additional acoustic check for “Athena” and “Hey Athena”. Neither path sends the wake clip to the assistant. The learner waits for the cue and asks a separate question.

**Scope.** Keep live listening on exact matching. An offline comparison can call `voice.wake_detector("Athena", experimental=True)`, then `gate.matches_clip(pcm, words)` on a complete short mono 16 kHz signed 16-bit little-endian clip and its local transcript. A missing `gate.verifier` means only exact matching is available. The comparison must not arm a microphone or issue a command.

## What the verifier does

The [listener](../../brain/voice.py) keeps the existing short endpoint and local recogniser. A complete exact transcript still works even if the optional models are missing. After a miss, the transcript can veto a candidate. It must contain only one name of five to nine letters starting with A, containing “s” or “th” and ending in “ina” or “ena”, optionally preceded by “Hey”. A saved “Hey Athena” requires “Hey”. No variant can wake by spelling alone.

The [acoustic check](../../brain/athena_wake.py) reuses the installed openWakeWord mel and speech embedding graphs on CPU. It rejects weak or implausibly short or long signals, then measures seven evenly spaced windows across the entire active interval. Two linear classifiers score the normalised embeddings. Only the classifier for the form heard can recover a miss. The [coefficients](../../brain/athena_weights.py) contain no audio. The worker returns one boolean, drops the transcript and never changes the recogniser or its hints. Later speech, dropped blocks, a reset or more than three seconds of capture time invalidate a pending match.

## Experiment

Kokoro int8 generated 494 training examples across 13 voices. Two linear support vector classifiers used the clean speech plus three coloured-noise variants per input, excluding clips outside the duration bounds. Four different voices supplied 244 development clips. We compared three and seven windows, ridge and support vector classifiers, and joint and separate targets. The seven-window separate classifiers let the transcript veto the wrong form. The margins are scores, not probabilities.

The first trial used a margin of 0.65. On five held-out voices Parakeet gained two “Hey Athena” calls, but also woke on one “Atina” and gained no bare “Athena” calls. Whisper gained three “Hey Athena” calls. It already woke on four “Atina” clips and one “a thinner” through exact transcription. We raised the required margin to 0.90, above the largest negative development score (0.864), including mentions rejected by text. Treat the first five voices as diagnostic after making this change.

The fresh challenge used six previously unused Kokoro voice presets with English phonemes and the full-precision synthesiser. These presets normally speak other languages. This stresses synthetic variation without establishing performance on human accents. Negatives included similar names with and without “Hey”, mentions of Athena, commands and approvals. The separate six-voice reference set included quiet and noisy repeats.

Even at 0.90, “Atina” added one false wake for Parakeet and two for Whisper on the fresh challenge. We then required “s” or “th” in the transcript. The table shows regression replays with the original endpoint transcripts and this final check. These sets informed the design or had already been inspected. Numbers show exact matches followed by matches with the verifier.

| Set | Recogniser | Athena | Hey Athena | False wakes |
| --- | --- | --- | --- | --- |
| Development | Parakeet | 7 → 8 / 12 | 5 → 7 / 12 | 0 → 0 / 220 |
| Reference | Parakeet | 1 → 3 / 8 | 6 → 7 / 8 | 0 → 0 / 62 |
| Reference | Whisper base.en | 3 → 5 / 8 | 3 → 3 / 8 | 0 → 0 / 62 |
| First test | Parakeet | 8 → 8 / 15 | 8 → 8 / 15 | 0 → 0 / 325 |
| First test | Whisper base.en | 14 → 14 / 15 | 11 → 12 / 15 | 5 → 5 / 325 |
| Fresh challenge | Parakeet | 1 → 3 / 12 | 2 → 3 / 12 | 0 → 0 / 186 |
| Fresh challenge | Whisper base.en | 2 → 3 / 12 | 1 → 1 / 12 | 8 → 8 / 186 |

## Final held-out check

We froze the verifier and used four new Japanese and Chinese voice presets with English phonemes, 16 calls and 156 negatives per recogniser. This deliberately difficult synthetic set has very low recall. It cannot predict an individual learner's results.

| Recogniser | Athena | Hey Athena | False wakes |
| --- | --- | --- | --- |
| Parakeet | 1 → 1 / 8 | 0 → 0 / 8 | 0 → 0 / 156 |
| Whisper base.en | 0 → 2 / 8 | 0 → 0 / 8 | 4 → 5 / 156 |

Whisper's exact path misheard “Atina”, “Hey Atina” and two “a thinner” clips. The verifier added a false wake on “Asena”, transcribed as “Asina”. Neither recogniser recovered “Hey Athena” here. The extra check typically cost about 6 ms on eligible misses after recognition. This result rules out enabling the experiment for live listening.

In separate listener trials, a reference voice called each form before a question about acceleration in each mode. Parakeet submitted only the question four times. Whisper did so twice and ignored both “Hey Athena” attempts. Neither sent a wake clip. There were no wakes on 46 silence, tone and noise examples with Parakeet or a subset of 12 with Whisper. A longer Whisper noise run exceeded a five-second test timeout. We did not finish that full set. Stale, overlapping, reset, damaged and overlong candidates were tested with simulated input.

## Reproduce

Use the local voice dependencies and installed models. The [trial script](../../scripts/athena_wake.py) generates disposable speech in memory. It alternates wake-only and conversation modes, uses the listener's actual endpoint, waits for each decode on a simulated capture clock and counts onsets. It rejects any submitted turn. Timing failures are exercised separately in the [offline tests](../../tests/test_wake_phrase.py). The recogniser can see a different lead-in and trailing silence here than when transcribing a WAV directly.

```powershell
python -m scripts.athena_wake dev
python -m scripts.athena_wake test
python -m scripts.athena_wake test --whisper
python -m scripts.athena_wake fresh
python -m scripts.athena_wake fresh --whisper
python -m scripts.athena_wake final
python -m scripts.athena_wake final --whisper
python -m pytest -q tests/test_wake_phrase.py
```

The optional `fit` action requires scikit-learn and prints the coefficients for review. Refitting on the same generated training clips reproduced every rounded coefficient. Runtime uses NumPy and ONNX Runtime. No model download, account, microphone or playback device is needed for these checks. Synthetic voices share a generator and repeated examples are correlated. No room audio, real headset, echo, human speech, background conversation or false-wake rate per hour was tested.
