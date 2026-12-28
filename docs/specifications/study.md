# Study Along

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20learning%22)

Read [participation rules](runtime.md#29-participation-and-inactivity) before changing capture. Use the [teaching contract](learning.md) for verified practice. See [current browser behaviour](../STUDY.md).

## 2.10 Shared activities and attention

An activity is a shared task that can span multiple conversations. Keep its stable ID, source identity and revision, purpose, participation mode, start and stop times, progress, topic boundaries, unresolved questions and linked memories. Each live session gets fresh capture permissions. Persist the checkpoint independently of the provider thread and disposable indexes. Replayed events must not duplicate notes or reviews.

| User intent | Behaviour while participating |
| --- | --- |
| “Just follow along.” | Stay quiet, track progress and keep enough recent context to answer questions. |
| “Help me learn this.” | Track concepts and prerequisites. Offer checks at useful boundaries, respecting the user's preference for interruptions. |
| “Teach me that part.” | Pause the shared explanation as appropriate, probe understanding, teach and practise. Return to the previous mode afterwards. |
| “Let's implement it together.” | Connect the explanation to a project, record decisions and identify the next experiment. Extend observation to a project window only when invited. |

Use inexpensive signals first. Discard silence, duplicates and irrelevant transitions. Index meaningful sections and associate diagrams with their explanations. A pause or rewind may help locate a question. Neither establishes confusion, attention or mastery. Keep the lecturer's claims, assistant interpretations, user reasoning and verified review outcomes distinct. The user can think aloud, draw or practise without maintaining a parallel set of notes.

## 2.11 Course and reading inputs

1. **Identify the source.** Prefer a user-activated browser adapter. Read the selected video's ID, URL, title, duration, chapters, playback state, speed and media time when available. Track media time separately from wall time. Handle seeking, rewinding, buffering and playback at different speeds. Record covered intervals so skipping ahead does not imply completion.
2. **Follow speech locally.** Prefer reliable time-aligned captions. Otherwise transcribe the selected tab's audio locally. Evaluate a local transcription engine such as Whisper on the target PC. Keep the lecturer, user microphone and assistant playback separate. If the chosen source cannot be isolated, explain the gap and offer captions or user-supplied material. Never silently widen capture to all computer audio.
3. **Resolve visual references.** Use slide changes, selected regions, accessible text and OCR to identify useful frames. Invoke vision selectively. Align speech and visuals to the question's timestamp. A question about “those two terms” should use the relevant diagram even if the lecturer has just advanced. Acknowledge missing or unclear evidence.
4. **Support reading.** For a wiki article, use the page identity, revision when available, heading, section anchor and selected passage. Prefer accessible text over screenshots. Save the last meaningful location and discussion. A linked article is a separate source. Do not collect general browsing history.
5. **Support natural controls.** Route requests to pause, resume, bookmark, seek to a previous explanation, discuss or practise through the appropriate adapter. Verify the resulting position. If the adapter cannot control playback, say so and keep discussion available.

### Topic summaries

Keep bounded local summaries in the activity checkpoint. Label captions, transcribed course audio and article sections separately. Retain the source identity, revision and locator. Distinguish summaries from current observations, the learner's question and previous explanations. A summary can support a qualified paraphrase. Request a replay or the current passage for exact wording.

Require actual playback before saving a video topic. Split on gaps, speaker changes and chapter boundaries. Preserve independently timed details so a rewind can cut through a topic. For ordinary questions, select up to three summaries from the current played interval at or before the cursor. An explicitly open question can carry its own earlier context. Keep the replay target available after a rewind. For articles, require a matching section and verified revision. Exclude highlighted selections and pasted transcripts from summaries.

Following quietly and combining topics must work offline. The lesson remains usable before the [idle job](../WORKER.md) runs. Recheck the completed activity revision and job lease before publication. A retry, foreground interruption, new session or deletion must never restore superseded material.

## 2.13 Returning to a question or idea

Save one candidate question per source at submission so an interrupted answer cannot lose it. An explicit open question takes precedence over later discussion. Keep learner words, assistant explanations and assessed practice distinct. Track deliberate returns within 30 seconds, dismissals and skips. Never infer confusion from playback.

For [guided practice](learning.md#guided-practice-in-study-along), honour the current question setting. A local preview makes no model request. Starting the exercise preserves an existing teaching detour or pins the current position, speed and mode. Retire the draft on interruption, seek or a new invitation. A skipped exercise leaves the return point available. Require a matching player confirmation before clearing the pin on return.

With listening enabled, accept an explicit spoken request to practise the current passage or a visible question. Use an ungraded exercise by default. Accept “My answer is…” as an attempt only if the exercise was already displayed when the recording started and remains current at submission. Honour speech review. Keep playback commands local, including recovery after an output failure. A return to the lesson restores the original mode as well as playback.

Keep one teaching detour per activity. Preserve its origin, speed, prior mode and replay boundary through follow-ups, seeks and restarts. Confirm the player or section reached the target before clearing the pin. A changed source requires an explicit invitation. A changed article revision requires checking the section again.

Ground each experiment in two eligible records. Store the proposal separately with evidence references. Honour pause, snooze and dismissal across clients and suppress proactive repeats of the same experiment for 24 hours. Before generating local variations, recheck both excerpts and feedback. Keep variations in the session.

## 2.14 Voice, second opinions and weekly returns

- **Latency.** Keep speculative loading optional. Trigger it at a wake event or speech onset in a discussion. Send an empty local request, allow a 30-second preload and retain an answered model for 60 seconds. Following silently and typing into a draft must never trigger the optimization.
- **Corrections.** Let the learner review recognized speech before submission. Suspend listening during edits. Preserve the active timestamp or section, discard a stale draft and accept one corrected question. Use only approved session spellings as recognition hints.
- **Second opinions.** Show an editable text-only prompt for the last completed question. The learner initiates copying and sending. Include no raw media, unrelated notes or hidden context. Accept one same-machine return for ten minutes or let the learner enter an answer. Persist only on explicit save, with provenance and uncertainty alongside the original turn.
- **Weekly returns.** Offer at most one optional unfinished item per rolling week when a briefing is requested. Explain why it is relevant. Defer it seven days or suppress future reminders on request. Require a player-supplied chapter containing the saved position before quoting time remaining. Track explicit choices separately from completed work.

## 6.3 Shared activity acceptance tests

Use synthetic media and article fixtures for automated replay. Run a separate five-hour trial with an invited course and record any unavailable adapter or device checks. The user should never have to file a note, attach a screenshot or name a tool to complete these scenarios.

1. **Invite and follow.** Save a course link and verify all inputs remain off. Select the video and say “Watch this with me.” Confirm visible scope, silent following and local operation with cloud access blocked. Test both captioned and uncaptioned sections. Measure transcription lag, missed segments, CPU, peak RAM/VRAM, buffer sizes and model calls over five hours.
2. **Pause and ask.** Pause after a diagram changes and ask “Why are we multiplying those together?” Ground the answer in the correct explanation and diagram. Repeat after a seek and at increased playback speed. Ask for clarification when the evidence has expired. Verify assistant speech never becomes lecturer or learner evidence.
3. **Teach and return.** Request a detour into the chain rule, practise and resume at the previous position. Verify the assistant distinguishes exposure from assessed reasoning. Replaying a segment must not create another grade.
4. **Resume without a thread.** End the activity, restart with an empty model context and ask to continue another day. Recover the correct position, covered intervals, chapter summary, unresolved question and any verified learning gaps. Never enable capture on restart alone.
5. **Read together.** Invite the assistant into one wiki article. Ask about a selected sentence, leave and return. Recover the relevant section and discussion. On reopening, reuse question excerpts and second opinions only when their recorded revision matches a known current revision. Keep older and unverifiable turns labelled in the activity history, within the same retention limit. A missing revision permits discussion during this invitation only. Do not use an unverified return point or detour to resume automatically.
6. **Respect the boundary.** Switch to an unrelated tab, play a game, encounter autoplay, revoke permission and inject late capture events. Verify no unrelated content enters storage, logs, jobs or model requests. After stop, verify all capture ends and buffers empty. Check that the assistant can describe shared activities without inventing the rest of the day.
7. **Sleep, consolidate and forget.** Verify zero inference while sleeping. Exercise idle consolidation and foreground preemption without live capture. With transcript retention both enabled and disabled, forget an activity mid-job and rebuild the indexes. Confirm no private activity data resurfaces.

8. **Return and create.** Interrupt inference, reopen the question and verify its original location. Rewind twice during a detour, restart and restore playback at 1.5×. Reject a failed return without losing the pin. Pair a Chinese Room article with a game project, develop the experiment, dismiss it and confirm the draft stays out of the notes.
