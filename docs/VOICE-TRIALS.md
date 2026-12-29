# Hands-free voice trials

The [simulation runner](SIMULATION.md) exercises the assistant with a disposable user and an in-memory audio output. No microphone, headphones, cloud provider or personal vault are needed. Real speech trials use the local assets described in [Live setup](LIVE.md). The runner never installs models.

| Run | Evidence |
| --- | --- |
| `voice` | Scripted transcripts and tagged output clips pass through the conversation, Study Along host, dispatcher, coordinator, playback queues and temporary vault. No speech models are loaded. |
| `voice --real-voice` | Generated speech from five US and UK voices enters the real listener in 20 ms frames. WebRTC and Silero detect speech, Parakeet recognises it and Kokoro renders replies. Input is accelerated except while a final decode is pending. |
| `voice --real-voice --realtime` | Pace input and output at their sample rates, including normal playback retry delays. Use this mode for timing. Run it alone. |

Example from the checkout in PowerShell

```powershell
.\.venv\Scripts\python.exe -m scripts.simulate voice --real-voice --realtime --seconds 480 --seed 41
```

### What gets checked

- An uninvited question before the wake phrase is ignored. A question and follow-up after the wake phrase require one activation. Breathing noise and a desk impact should trigger neither an interruption nor decoding.
- The actor asks about a siren. A deliberate substitution changes the first recognised term to “iron” after scoring the original transcript. The actor hears the first completed reply from the virtual speaker, checks for “iron” and corrects it as the next phrase plays. A quiet echo of the interrupted fragment enters the microphone track. The assistant must discard stale speech and keep its last completed position.
- A simulated device disconnect exhausts the output retries. After reconnect, spoken resume and repeat requests play the right sentence from the existing answer. A mid-sentence silence in a question about bread should produce one turn. The spoken example waits for “Go on.”
- The actor asks for help, saves and finds a video idea, asks for a briefing, requests deletion and cancels. The runner checks the actual saved record. A quieter request to speak more slowly competes with faint background speech and echo. The synthesizer must receive a reduced speed.

General questions use fixed local response recordings through the application's streaming path. This tests turn handling independently of provider latency and answer quality. Voice commands execute the real local actions in the sandbox. Hardware echo, Bluetooth drivers and a person's judgement of naturalness remain separate checks.

### Course interruption and recovery

The [course cases](../brain/course_voice_trials.py) run under the same worker lock and I/O guard. Each starts a fresh disposable vault. A simulated panel reports a captioned video moving from 24 to 27 seconds at 1.5× and pausing. The Python host receives microphone events, interprets submissions, constructs prompts and streams fixed answers to the in-memory speaker. The trial redelivers each question packet, counts calls at the transport, checks for unexpected actions and reopens the saved activity to compare question text, time and speed.

| Case | Expected outcome |
| --- | --- |
| Interruption and reconnect | After the first sentence about ink, a correction about paper interrupts a partial write. Four failed writes on the corrected answer leave its cursor at one. “Resume speech” finishes sentence two. “Repeat the last sentence” repeats only that sentence. Two tutor calls and two saved questions remain. |
| Reconnect with Emma | Repeat the same scenario with Emma instead of Michael saying “Resume speech”. An added word during recognition can accidentally start another discussion. |
| Quiet speech and overlap | A media voice asks to save an idea before wake. It leaks into a quiet, two-part question after wake. Expect one wake cue, one complete question and no note, bookmark or pending approval. |
| Printing press, 2, 5 and 12 seconds | After “For the next print to look different”, keep the thought local through the gap. Submit one combined question when the learner finishes. A perfect transcript split between two requests still fails. |

Scripted mode exercises the first row at the transcript boundary. The local model runs add the other rows, two simulated desk impacts and an exhale during the blocked write, and a quiet copy of the consumed fragment over the correction. Each input track is synthetic. The retry fault, blocked device and course clock are simulated. No live browser, headset, microphone, system audio or Bluetooth route participates.

In the JSON report, inspect `results[0].cases` for names beginning with `course`. Each step counts listener submissions and fixture requests independently. A split can produce an extra request without duplicating identical text. `intact` checks the essential words in order. `voice_at_input_ms` and `before_continuation_ms` are offsets on the generated input track. They remain useful during acceleration. Only paced runs report wall-clock reaction times.

| Paced metric | Interval |
| --- | --- |
| `course_answer_ms`, `held_answer_ms` | Last audible sample of the clean learner track to first meaningful reply at the virtual output. Ordinary and long-pause questions are separate. |
| `wake_to_cue_ms` | Wake detection to the first audible sample of “Yes?” |
| `speech_to_stop_ms`, `onset_to_stop_ms` | Start of the learner's correction or confirmed listener onset to cancellation of the blocked output |
| `replay_ms` | End of a spoken navigation command to first local replay audio |

The timing uses monotonic timestamps and sample offsets. Input uses an absolute amplitude threshold of 300 in 16-bit PCM before attenuation and mixing. Output uses 0.01 on the synthesiser's floating-point scale. The assigned noise, gain and signal-to-noise ratio describe digital tracks only. The worker summary gives counts, medians and nearest-rank p95 for the available timings. Check case failures and sample counts before comparing runs.

### Reading the report

The events list records the seven synthetic capability requests, including pending and cancelled actions, for the overall coverage and manual intervention counts. Other speech cases have their own results and timing. Optional human samples never become capability requests.

Word errors count substitutions, omissions and insertions after lowercasing and stripping punctuation. Check the reference word count alongside the error rate. Wake gating, noise and the actor's perception of the assistant are separate checks. Task checks use the required intent and resulting state. A harmless transcription difference can therefore appear even when a task succeeds.

Real-time trials report median and p95 delay from the final audible input sample to the first non-silent reply sample reaching the virtual output. The presence reply is measured separately. Timing includes endpoint detection, decoding, local turn handling and synthesis. It excludes physical device buffers, UI scheduling and cloud generation. The interruption metric starts when the listener confirms onset. A blocked virtual output represents an incomplete write.

On 27 December 2026, the real-time sandbox run with seed 41 passed seven synthetic scenarios in 107 seconds and peaked at 1,409 MiB of resident memory. Across 11 answers the median was 1,441 ms and the p95 was 2,030 ms. The single presence reply took 929 ms. All 64 scored input words matched. This small, controlled sample gives a regression baseline. It cannot establish how well the assistant recognises a particular person's voice.

### Course baseline on 28 December 2026

The [#30](https://github.com/Joheb133/personal-assistant/issues/30) paced run used seed 41, the application at `ec6978a`, full Kokoro, Parakeet v3 and the Natural endpoint. Nine of 13 cases passed. The entire worker ran for 255 seconds and peaked at 1,979 MiB. Five ordinary course answers reached the virtual sink in a median 1,271 ms and a p95 of 1,324 ms. That sample includes the two answers before a failed recovery. The single wake cue took 51 ms. Both corrections stopped the blocked write 66 ms after the first learner speech sample. The time from confirmed onset to stop rounded to zero milliseconds.

The quiet question measured −38.3 dBFS RMS with a digital signal-to-noise ratio of 22.3 dB. It produced one correct request. Neither desk noise nor breathing interrupted playback. The successful recovery took 939 ms to resume and 917 ms to repeat. The saved position stayed at 27 seconds and 1.5× throughout. The trial observed no unintended dispatcher actions or extra notes.

Four cases failed. In each printing press trial all 46 words matched, yet the listener submitted the opening after about one second of silence. The host saved two questions. In the alternate recovery, Emma's “Resume speech” became “Resume speech, yeah.” The host made a third tutor request and saved another question. Michael's control resumed locally. These four extra requests came from different recognised phrases. Redelivering the same packet caused no duplicate requests.

A paced replay substituted the listener and spoken draft from `77c69b3` in a disposable worker. All five selected cases passed. Michael's recovery, quiet speech and the three pauses produced six intact tutor requests. For three ordinary answers the median was 1,286 ms and p95 was 1,340 ms. For the three held questions the median was 1,352 ms and p95 was 1,369 ms after the final word. The wake cue took 51 ms. This small sample excludes Emma's recovery.

An accelerated compatibility replay also loaded the Python playback parser from `fac686a`. All 13 cases passed. The added “yeah” remained the only word error in 254 words. Each pause produced one intact request and each recovery left two questions at 27 seconds. The browser panel and other client changes still need integrated checks.

Headset output, microphone capture, Bluetooth reconnect and multipoint handover are untested. The trial leaves system routing untouched. Natural learner pauses, comprehension, live provider latency and a physical player's exact return position still need separate evidence.

### Integrated replay · 28 December 2026

The full paced run with the shared listener, both clients and the playback fix passed all 13 cases with seed 41. It used the merged voice code at `13501ed`. The real-time worker took 263 seconds and peaked at 1,980 MiB. The recogniser added one word in 254. No question was sent early or lost, and no nuisance sound interrupted a reply. All three printing-press pauses produced one request each. Both simulated reconnects resumed locally, including the recognised “Resume speech, yeah.”

Five ordinary course replies reached the silent output in a median 1,270 ms and a p95 of 1,294 ms. Three held replies took a median 1,337 ms and a p95 of 1,338 ms from the last word. These measurements include recognition and synthesis with fixed tutor replies. The [Chromium exercise](STUDY.md#reproduce-the-checks) separately checks live model responses and the pause and return commands. Neither run measures a physical headset.

### Whisper Large v3 Turbo

On 29 December 2026 the [desktop worker](../brain/turbo_native.py) reproduced all 78 prompted outputs from a synthetic whisper.cpp Vulkan trial on a Windows RX 9070 XT. The initial prompt was the same for every clip, with eight terms including SQLite and ONNX Runtime. Clearing it on the same loaded model reproduced the unprompted output on all 30 clips where the raw text differed.

In the original benchmark, normalised word error fell from 3.80% to 3.13% with hints. Clean wake phrases matched in 7 of 12 cases either way. One noisy wake result got worse. Peak dedicated GPU memory was 1,954 MiB. These isolated clips do not measure physical microphone accuracy, false activation, echo or end-to-end response time.

### Optional human samples

With permission to use a recording, add `--fixtures PATH` to a real voice trial. Choose a directory of 1–12 paired WAV and UTF-8 text files, such as `clip01.wav` and `clip01.txt`. Each WAV must contain one 0.2–30 second mono 16 kHz, 16-bit PCM utterance and stay under 1 MB. Each reference transcript is limited to 4,096 bytes and 200 words. The worker scores recognition only. It never submits these utterances as commands. The report excludes audio, transcripts and original filenames. Temporary copies are removed with the sandbox.

## Streamed openings

On 29 December 2026 the [read-aloud queue](../brain/voice.py) was compared with `e846392` on a Ryzen 7 9700X. Both used the same warm full Kokoro model on CPU, Heart at 1.05× and 24 kHz. Each pair streamed the same synthetic answer through `Speaker.feed`, alternating order between pairs. A silent sink received complete clips in memory. The joined text matched each answer. Every clip had at least ten active 10 ms frames above −50 dBFS.

Times in milliseconds start at the stream clock, before the first delta. Ready means the first clip reached the sink. The margin is the least time left before a playing clip would end when the next arrived, assuming instant playback. A negative margin predicts a gap.

| Delivery | Pairs | Previous median ready | New median ready | Minimum new margin |
| --- | ---: | ---: | ---: | ---: |
| 72 chars at 60 chars/s | 5 | 1835 | 967 | 526 |
| 72 chars at 160 chars/s | 5 | 1092 | 562 | 725 |
| 72 chars in one batch | 3 | 634 | 301 | 707 |
| 72 chars, uneven | 3 | 1747 | 770 | 419 |
| 139 chars at 60 chars/s | 3 | 3559 | 1002 | 483 |
| Cache, uneven | 3 | 1955 | 1352 | 1168 |
| Pressure, uneven | 3 | 1889 | 896 | 529 |
| “But only if” at 60 chars/s | 2 | 1536 | 1565 | One clip |
| 72 chars at 60 chars/s, 1 s stall | 2 | 2855 | 962 | -475 |

The 72-character sentence was “The distance doubles, so the trip takes twice as long at the same speed.” With four characters per delta, the [opening rule](../tests/test_streaming_speech.py) waited for 40 characters and sent “The distance doubles,” to Kokoro. Its first active frame started 40 ms into the clip. A separate prototype that released the same clause after 24 characters gave median readiness of 620 and 371 ms at 60 and 160 characters/s. It knew the sentence in advance. The streaming rule waits for four complete words of a likely consequence and at least 14 characters after the break. It leaves “and” attached because a later qualification can change the claim.

The uneven 72-character run cycled through 3, 13, 1, 6, 17, 2 and 9 characters at 85 characters/s with a 250 ms pause after character 40. Two other uneven runs at 80 characters/s explained caching and gas pressure with 220 and 300 ms pauses. The stall added one second after character 40 to the regular 60 characters/s run. The 139-character version extended the trip through the mountains and queued a second clip before the sentence ended.

**Coverage beyond the timing examples.** A separate silent test replayed 36 synthetic explanations across caching, computing, maths, astronomy, conversational pauses and lists. It counted the input characters received before the first phrase was available. All 36 retained their spoken words with one, four or 17 characters per delta, uneven delivery and a single batch. Five started earlier in each streamed condition. With four-character deltas those five saved 11–43 characters, median 27. The median across all 36 was zero. One maths answer waited one extra delta at widths one and four to distinguish “x.” from a dotted abbreviation. A space restored the sentence boundary. Single-batch delivery had no text wait to save.

The [regressions](../tests/test_streaming_speech.py) also cover replay after a variable, option letter or half-open interval, a qualification arriving after “and it holds”, and long web links crossing the phrase limit. The speech filter recognises HTTP, HTTPS, FTP and www. prefixes, consumes the destination up to whitespace and keeps only bounded state between deltas. It can omit punctuation or text attached to a link without a space.

These are small, warm samples. A long provider stall or a continuation without a useful break can exhaust the first clip. The English rules can miss a good opening or misread a later qualification. Live generation, device buffering, listening quality and perceived pauses remain untested.
