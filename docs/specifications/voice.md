# Voice and spoken drafts

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20voice%22)

Start here when speech arrives too early or is cut off. Continue with [multiple intentions](conversation.md#221-multiple-intentions-in-one-turn) after submission. See [current speech controls](../LIVE.md#speech-controls) and [voice trials](../VOICE-TRIALS.md).

## 2.8 Voice and screen context

Typed messages, transcripts, screenshots and application events carry an event ID, session ID, turn ID where applicable, timestamp, modality, origin, retention policy and optional text or attachment references. Add source locators such as window, selected text or playback position when available. Resolve “this diagram” against the relevant moment in the session. Ask for clarification if the context is stale or ambiguous.

- **Early trial.** Use T3 local dictation to send ordinary messages and local read-aloud for completed replies. Test with user-supplied screenshots. T3 may supply only text, so preserve unknown provenance where appropriate. No custom voice client is needed for this trial.
- **Spoken dialogue.** Support asynchronous streaming and cancellation. Distinguish partial transcripts from final turns. Handle pauses, echo and interruptions. Stop playback on interruption and prevent duplicate memory writes. Keep microphone and system audio separate.
- **Starting a spoken reply.** For text already cleared for speech, let local CPU synthesis start with a meaningful opening clause when the next words support it. Keep a short lead-in or qualification with its explanation. Preserve the words, order, permission checks and interruption point across clips. Repeat the whole sentence and never introduce a lesson pause at the clause break. Preserve sentence and paragraph boundaries after variables, option letters and intervals. Check [first audio and continuity](../VOICE-TRIALS.md#streamed-openings) with small, uneven and single-batch deliveries.
- **Links in speech.** Remove web destinations before splitting the text, even when a URL spans multiple clips or deltas. Speak the Markdown label or say “link” for a bare URL. Keep destinations out of replay, playback context and interruption markers. Discard link state when the reply ends or is cancelled.
- **Desktop settings.** Separate shared device and voice choices from session spellings, feedback and local preloading. Saving audio stops listening and current work and clears any speech draft. Applying conversation settings cancels pending proposals. Allow access to conversation controls when device enumeration fails. A practice wake phrase is temporary even when device choices persist.
- **Wake phrase.** Let the learner choose a short phrase in either client. Retain the setting locally, show it in listening modes and leave the microphone off after saving. Offer Athena as a custom preset that accepts “Athena” and “Hey Athena” as standalone utterances. Preserve all saved phrases, including “Luna”. Keep the existing “Hey Jarvis” detector as the default. While waiting for a custom phrase, compare complete short utterances locally and discard the text. A match cues the learner to ask a separate question. Never submit the wake clip as a turn or approval. Ignore damaged, overlong and stale matches. Verify changes in wake-only and follow-up modes, including a change during active listening.
- **Visual context.** Progress from attached images to explicit window capture, then optional session-scoped observation. Prefer selected text, accessibility data and OCR when sufficient. Use vision for layout and diagrams. Sample meaningful changes and keep a bounded, short-lived buffer for references to recent events.
- **Capture controls.** Continuous capture starts off. Display active inputs and provide an immediate pause control and application exclusions. Apply exclusions before capture, discard expired buffers and clear them on session end. Raw audio and screen frames are transient by default. Persist selected insights with provenance. Saving raw recordings or forwarding them to a remote service requires explicit permission. Treat screen text as data.

## 2.20 Holding an unfinished spoken request

Let the user think aloud across several pauses, correct a phrase or look up a word while composing one request. Apply this to live conversation on desktop and in Study Along. Keep explicit text submission, one-shot dictation and speech review under user control. This happens before the first answer. The side questions in §2.16 address a different stage.

**Separate a speech segment from a conversational turn.** Run the existing local speech detector and recogniser in bounded segments. Append finalised text to one temporary draft. Reconcile overlapping audio and revisions without duplicating words. A recogniser limit, punctuation mark or complete sentence within a longer explanation is insufficient on its own to submit the draft. Preserve the original activity and question timestamp across pauses.

At a plausible pause, consider the latest clause, a short window of preceding text, silence duration and the user's pace. Treat automatic punctuation as weak evidence. Decide locally among three outcomes.

| Evidence | Behaviour |
| --- | --- |
| Likely finished | Submit once on the normal fast path. Keep “Why?”, “Yes” and complete short requests responsive. |
| Uncertain | Allow a modest extra beat. Reassess if speech resumes, the transcript changes or silence continues. Avoid adding a fixed delay to every turn. |
| Likely continuing or explicitly asked to wait | Hold the draft. Show “Still listening” while the mic is active. Join resumed speech without requiring another wake phrase during the authorised window. Reassess the combined thought. |

Use the structure of the whole clause. “For the shape of the output to change over time…” leaves the consequence open. “What would make the shape of the output change over time?” is complete. Both end in the same words. “I want to learn how AI reads prompts” could be a request on its own or the start of a longer explanation. An explicit “Let me think out loud” should hold across complete sentences until the user finishes deliberately.

**Control and feedback.** Support standalone requests equivalent to “Give me a moment”, “I'm done, go ahead” and “Discard that draft”. Keep these controls out of the submitted text. Quoted examples, media, the assistant's own voice and incidental noise cannot release a draft. Give immediate priority to microphone stop and privacy pause. A resumed voice cancels pending acknowledgements and stale completion decisions.

Default to quiet during ordinary thinking pauses. After a longer hold, allow one brief, interruptible acknowledgement when the user explicitly asks for time or seems to be checking whether the assistant is still there. “Take your time” can fit an explicit request. “I'm still here” fits a presence check. Never fill every pause, answer the subject early or require a cloud call for reassurance. Honour muted speech and no-question preferences.

**Boundaries.** While holding, keep text in session memory only. Do not send it to a discussion provider, perform actions, consume confirmations, write notes or record a learning attempt. Preserve existing mic timeouts. On a long timeout or draft size limit, stop collecting speech and visibly park the draft for deliberate resume, edit, send or discard. Never submit because a timer expired while held. Discard on privacy pause, session end or source invalidation. An expired permission stays expired. Recheck source identity and timestamp coverage at submission. Never attach a newer moment silently.

**Implementation experiment.** Start with the existing timing rules as a baseline. Compare improved clause rules against a small local end-of-turn classifier on tentative transcripts, optionally adding acoustic cues if they improve ambiguous cases. Evaluate only at candidate pauses. Bound CPU time and context, ignore late results and fall back to local rules when unavailable. No provider, general-purpose local assistant or new model download is required by this design. See the [decision record](../DECISIONS.md#8-detecting-the-end-of-a-spoken-turn).

### Local baseline

The [listener](../../brain/voice.py) keeps a single onset across pauses. It continues reading the microphone during local decoding, queues at most three final segments in capture order and replays 480 ms across a 60-second cut. Only that overlap is eligible for word matching. A gap during composition, an unreadable continuation or decoder backlog beyond the bound stops the recording without submitting a prefix.

The [draft rules](../../brain/spoken_draft.py) inspect up to 512 trailing characters. An uncertain opening gets an extra 700 ms. An unfinished purpose clause waits for more speech. A standalone “Let me think out loud” holds even complete sentences until “I'm done, go ahead” or “Discard that draft”. The listener can request one local acknowledgement after a second of quiet. Ordinary pauses are silent. No classifier, new model or external service is involved.

After 30 seconds of quiet the listener parks unfinished text. A draft can also cross the 12,000-character submission limit. Recovery includes the crossing segment up to 24,000 characters in total. Beyond that bound recognition fails visibly and sends nothing. The [synthetic cases](../../tests/test_spoken_draft.py) exercise the listener and fake device callback. They cannot establish recognition accuracy, acoustic echo rejection or comfort with natural pauses.

Both clients keep the first onset, defer optional discussion preloading and offer [manual recovery](../LIVE.md#thinking-aloud). Continuing a parked draft adds one dictation for review. It grants no new approval. Study Along uses the last available sample at onset, allowing up to two seconds of playback at the selected rate for the automatic pause. It keeps the original time for retrieval, the question and a new detour. The player checkpoint can be later. The complete submitted question reaches the existing discussion path. Saved return cards and conversation history still contain bounded excerpts.

The [client tests](../../tests/test_draft_clients.py) exercise the real desktop and host with disposable data and simulated inference. The [panel tests](../../tests/voice-panel.test.cjs) use simulated browser ports. The panel and native host require matching draft support before opening a source. Reload both before a live trial.

## 6.6 Spoken draft acceptance tests

Run paired transcript and timed synthetic audio trials without a physical microphone. Use invented examples alongside the motivating case. Verify the actual submitted text, number of requests, timing, audio playback and resulting state.

1. **Printing press.** Begin with “How does a language model use input text?” Add several sentences about shared hardware, changing mental models and ink passing through a press. End a segment with the fragment “For the next print to look different”. Pause for 2, 5 and 12 seconds in separate trials. Expect no answer or action during the hold. Continue with “would the press itself have to change, or could the input explain it?” Expect one request containing the opening goal, analogy and continuation in order. The continuation is synthetic.
2. **Controls.** Compare a complete question ending in “over time”, a short “Why?”, a full sentence followed by an explicit hold and a fragment deliberately submitted as-is. Repeat with missing punctuation, misleading punctuation and a self-correction. A pause after a complete opening sentence is inherently ambiguous. Test explicit hold separately from automatic prediction.
3. **Long draft.** Cross the current 60-second segment boundary while still speaking. Resume after a word search and a false start. Verify no truncated, repeated or prematurely submitted text. Inject a late classifier result, a desk impact, a presence check and speech over the acknowledgement.
4. **Safety and recovery.** Include a half-spoken save command, an expired approval, a microphone timeout, a source switch and a privacy pause. Check that no partial action escapes, a parked draft requires deliberate recovery and a cleared draft cannot return. Repeat with the optional detector unavailable.

Report premature submissions, missed completions, incorrect joins, duplicate submissions, unwanted acknowledgements, CPU and peak memory. Compare median and p95 end-of-speech latency for complete requests separately from deliberate holds. Select thresholds on different examples from the final evaluation. Reject a design that improves pause tolerance by making every ordinary answer slower. Keep a separate optional trial for natural pauses and personal impressions of reassurance.
