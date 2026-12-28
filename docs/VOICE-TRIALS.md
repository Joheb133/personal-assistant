# Hands-free voice trials

The [simulation runner](SIMULATION.md) exercises the assistant with a disposable user and an in-memory audio output. No microphone, headphones, cloud provider or personal vault are needed. Real speech trials use the local assets described in [Live setup](LIVE.md). The runner never installs models.

| Run | Evidence |
| --- | --- |
| `voice` | Scripted transcripts and tagged output clips pass through the conversation, dispatcher, coordinator, playback queues and temporary vault. No speech models are loaded. |
| `voice --real-voice` | Generated speech from four US and UK voices enters the real listener in 20 ms frames. WebRTC and Silero detect speech, Parakeet recognises it and Kokoro renders replies. Accelerated input is suitable for regression. |
| `voice --real-voice --realtime` | Pace input and output at their sample rates, including normal playback retry delays. Use this mode for timing. Run it alone. |

Example from the checkout in PowerShell

```powershell
.\.venv\Scripts\python.exe -m scripts.simulate voice --real-voice --realtime --seconds 360 --seed 41
```

### What gets checked

- An uninvited question before the wake phrase is ignored. A question and follow-up after the wake phrase require one activation. Breathing noise and a desk impact should trigger neither an interruption nor decoding.
- The actor asks about a siren. A deliberate substitution changes the first recognised term to “iron” after scoring the original transcript. The actor hears the first completed reply from the virtual speaker, checks for “iron” and corrects it as the next phrase plays. A quiet echo of the interrupted fragment enters the microphone track. The assistant must discard stale speech and keep its last completed position.
- A simulated device disconnect exhausts the output retries. After reconnect, spoken resume and repeat requests play the right sentence from the existing answer. A mid-sentence silence in a question about bread should produce one turn. The spoken example waits for “Go on.”
- The actor asks for help, saves and finds a video idea, asks for a briefing, requests deletion and cancels. The runner checks the actual saved record. A quieter request to speak more slowly competes with faint background speech and echo. The synthesizer must receive a reduced speed.

General questions use fixed local response recordings through the application's streaming path. This tests turn handling independently of provider latency and answer quality. Voice commands execute the real local actions in the sandbox. Hardware echo, Bluetooth drivers and a person's judgement of naturalness remain separate checks.

### Reading the report

The events list records the seven synthetic capability requests, including pending and cancelled actions, for the overall coverage and manual intervention counts. Other speech cases have their own results and timing. Optional human samples never become capability requests.

Word errors count substitutions, omissions and insertions after lowercasing and stripping punctuation. Check the reference word count alongside the error rate. Wake gating, noise and the actor's perception of the assistant are separate checks. Task checks use the required intent and resulting state. A harmless transcription difference can therefore appear even when a task succeeds.

Real-time trials report median and p95 delay from the final audible input sample to the first non-silent reply sample reaching the virtual output. The presence reply is measured separately. Timing includes endpoint detection, decoding, local turn handling and synthesis. It excludes physical device buffers, UI scheduling and cloud generation. The interruption metric starts when the listener confirms onset. A blocked virtual output represents an incomplete write.

On 27 December 2026, the real-time sandbox run with seed 41 passed seven synthetic scenarios in 107 seconds and peaked at 1,409 MiB of resident memory. Across 11 answers the median was 1,441 ms and the p95 was 2,030 ms. The single presence reply took 929 ms. All 64 scored input words matched. This small, controlled sample gives a regression baseline. It cannot establish how well the assistant recognises a particular person's voice.

### Optional human samples

With permission to use a recording, add `--fixtures PATH` to a real voice trial. Choose a directory of 1–12 paired WAV and UTF-8 text files, such as `clip01.wav` and `clip01.txt`. Each WAV must contain one 0.2–30 second mono 16 kHz, 16-bit PCM utterance and stay under 1 MB. Each reference transcript is limited to 4,096 bytes and 200 words. The worker scores recognition only. It never submits these utterances as commands. The report excludes audio, transcripts and original filenames. Temporary copies are removed with the sandbox.
