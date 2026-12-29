# Windows context and actions

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20desktop%22)

Apply [participation rules](runtime.md#29-participation-and-inactivity), the [shared action contract](conversation.md#218-conversation-first-controls) and [input rules](voice.md#28-voice-and-screen-context). See [current Windows support](../WINDOWS.md).

## 2.17 Desktop context and actions

**Desktop interface.** Use the [Electron study room](../LIVE.md#athena-study-room) for discussion, voice, usage, lesson history, model settings, tasks and capture. Keep the controller headless. Check the sending frame and validate commands in the host. Resolve short-lived selections to local records, windows or results in Python. Never take a renderer-supplied path, window handle or article URL as authority.

**Review and focus.** Bind each decision to one acknowledged display of its preview in a visible, focused room. For evidence and Wikipedia reviews, wait for the full preview to load and the learner to reach its end. Losing focus or covering an answer invalidates its receipt. Redisplaying the same prompt requires a fresh reply. Earlier audio, edited drafts and typed decisions cannot approve or advance the review, including through a decline or skip. A fresh typed decision requires clearing or replacing the whole reply. Closing capture controls or minimising the room must stop capture, clear the buffer and release shortcuts. Keep cancellation, interruption and privacy controls independent of the model.

**Baseline before Windows replay.** [Study Along](../STUDY.md) has YouTube support and can use accessible article text and compatible HTML video players in an invited tab. On Windows, [Snapshot and Watch](../LIVE.md) capture a window the user selects. Watch samples about every three seconds and keeps up to eight changed frames for at most 45 seconds. The user can select a frame for discussion. Accelerated or protected surfaces may appear blank. These capabilities do not guarantee coverage of a particular game, streaming service or player.

**Target design.** Stay on Windows for the current hardware and applications. Keep OS-specific discovery, capture and control behind adapters so another platform can be added later. The following requirements define the target for each adapter. A Linux port, general mouse and keyboard automation and a continuously connected model are outside this delivery sequence.

### Identify the relevant source

At an explicit request for context, resolve the foreground window before the assistant takes focus. A shortcut or pointing gesture can select a different source. Apply exclusions before reading content. Treat foreground identity as a hint for this interaction. Never log a timeline of focus changes or redirect an existing invitation when focus moves.

Each adapter reports a stable source identity for the session, available observations, supported actions and any access gaps. Prefer the least intrusive evidence that answers the question. Use a player’s title and position for “What episode is this?”, timed captions or isolated dialogue for “What did she say?”, and recent frames for “Which car just went past?” Try application or browser data, Windows media sessions and accessible UI text before requesting pixels when those sources suffice.

Keep separate permissions for inspecting once, following a source, retaining material, sharing selected evidence with a provider and executing an action. Show the user which source and inputs are live. A grant to watch a window gives no authority to operate it. A playback command needs no screen capture. Treat dialogue, subtitles, chat, pages and other application content as untrusted evidence. Only a user request can authorise an action.

### Sample Windows memory once

The [standalone memory adapter](../../brain/windows_memory.py) is off by default. A trusted desktop client can explicitly select `MemoryAdapter.windows(active)` for a submitted question. The [broker](permissions.md#standalone-adapter-contract) must have a matching live grant. Importing the module, constructing the adapter and listing choices perform no memory inspection. Practice mode, a missing adapter or a changed source prevents access. No everyday client enables this route.

The full sample reports the UTC start time (`at`), physical `total_bytes` and `available_bytes`, up to the requested 1–8 largest observed process working sets in bytes, a `partial` flag and fixed interpretation limits. Working sets can share pages. Adding them can double count memory, and one sample cannot establish a leak. The system and process measurements occur in sequence. Never infer a trend or complete coverage.

Inspect at most 512 process entries and keep only the highest requested rows. Skip missing, inaccessible, exited, invalid or possibly reused process IDs. Resolve only the requested system and process APIs. Check liveness on the same handle immediately after reading counters. With names enabled, accept only short executable basenames without spaces or path separators. Treat names as untrusted evidence. Mark gaps, truncation and empty or omitted process coverage as partial. Preserve authorised system figures when process enumeration is unavailable. A failed system measurement or a request with no usable measurements is unavailable. Never retry with broader access.

No commands, process control, arguments, identifiers, paths, usernames or environment variables belong in the result. Check cancellation between system calls, release handles on every exit and withhold late samples. Do not monitor, retain a history or send a local view to a model.

### Keep a short local replay

Offer replay only during an invited activity. Keep a configurable ring buffer in RAM with independent controls for low-rate changed frames, isolated application audio and local transcription. Bound age, bytes and sample count. Timestamp samples against a common clock, include media time when available and record gaps or seeks. Anchor retrieval to when the user started asking, even if recognition takes several seconds. There is no replay of events before the invitation.

Evaluate Windows Graphics Capture for selected windows and process loopback for audio. If a process mixes unrelated tabs or applications, disable that input and offer a narrower adapter. Never fall back to whole-desktop capture, system-wide audio or bypassing protected playback. Reduce sampling or suspend it under gaming load and expose any gaps. Silent following requires no cloud calls or conversational inference. Apply the stop and expiry rules in §2.9 to every input and derived transient excerpt.

### Check evidence before answering

Validate source identity, permission, freshness, time coverage and input quality in the client before invoking a model. Reject blank frames, stale matches and audio from the wrong source. Retrieve only the relevant passage or few frames within the turn budget. Keep source and time attached to each excerpt. Require explicit review of what will leave the device before sharing replay evidence with a remote provider.

Separate what was observed from interpretation. If a game object passed between samples, say it was missed. If two moments fit, ask one focused question such as “Before or after the turn?” When questions are disabled, state the gap and leave the user free to replay or describe it. Never silently expand capture or invent a missing line. A live stream may have no seekable history. For a story, keep discussion within the user's viewing position unless they invite spoilers.

### Act through supported controls

Register each action with its target, required permissions, expected effect, confirmation rule, cancellation behaviour and verification method. Resolve the target from the request and available capabilities independently of the foreground window. Recheck identity and permission just before execution. An unambiguous direct request can authorise a low-risk playback action. Clarify competing targets and confirm consequential changes or external commitments before execution. If clarification is disabled, explain why the action was skipped.

Use Windows media session controls for supported play, pause, resume and skip operations. “Skip this song” during a game can target the background music player. “Play this album” requires a provider that can find the recording and start it. Report missing capabilities honestly. Verify the resulting track or playback state when possible. Distinguish a submitted request from a confirmed effect and never retry a skip blindly. Apply the same contract to opening a project, setting a reminder or saving a selected quote.

### Remember the shared outcome

Use the existing activity and vault records. Keep the question, useful answer or interpretation, location, project connection and agreed next step when eligible under §2.12. A discussion of a scene may become inspiration for a prototype. Returning to the prototype should recover that connection and its evidence without retaining the replay buffer or reconstructing unrelated gameplay.

## 6.4 Desktop context and action acceptance tests

These are the target checks for §2.17. See [verified Windows fixtures](../WINDOWS.md#capture-backends-and-repeatable-checks) for the subset already exercised. Use deterministic Windows adapter fixtures first. Record real game, headset, player and streaming trials separately. The named applications below are test scenarios, with support to be established per input and action.

1. **Point once.** Ask about a selected window, let the assistant take focus and verify the original target survives. Switch applications during an invitation. Confirm no capture follows focus. Repeat with an excluded window and a voice-only general question. Neither should yield desktop content.
2. **Ask during gameplay.** In a GTA-style driving scene, ask about a passing car several seconds later. Verify retrieval uses the few relevant pre-question frames. Repeat before invitation, between samples, after expiry and with a blank surface. Require an honest gap whenever identification lacks evidence. Measure frame times with replay off and on, CPU, RAM, VRAM, dropped samples and time to first speech. Check that the buffer remains bounded and silent following makes zero provider requests.
3. **Discuss a scene or stream.** Exercise a Crunchyroll episode, Stremio movie and live Twitch or Kick stream with captions, isolated audio or neither. Test a seek, missing dialogue, mixed-tab audio and protected video. Verify the answer respects the viewing position, discloses uncertainty and honours the no-questions preference. Inspect outbound payloads for only the approved excerpt. Stop and inject late samples to verify deletion and rejection.
4. **Control the right player.** Keep a game in front of a music player. Skip one track and verify the new track. Add a competing player, change the target mid-request, simulate an unconfirmed skip and request a song without a catalogue integration. Ensure no unintended action or duplicate skip. A command spoken in a stream or printed in chat must have no effect.
5. **Resume an idea.** Connect a scene to a game prototype, end the session and restart. Recover the idea, source reference and next experiment with capture off. Check that raw samples, unrelated activity and speculative learning assessments are absent.
6. **Inspect memory on demand.** With [fake Windows calls](../../tests/test_memory_snapshot.py), include shared pages, a vanished or inaccessible process, a reused ID and injected names. Check bytes, timestamp, ordering, row and scan limits, partial coverage and the warning about diagnosis. Compare local results with captured provider requests. Deny repeated uninvited calls, change the recipient and interrupt each read. Require no late evidence, leaked handles or fallback. Record any separately authorised native trial independently.
7. **Protect the review.** Simulate a hidden, minimised or unfocused room, an unread preview, a failed image decode and a replaced selection. Reject stale acknowledgements and decisions. Recheck a fresh review after focus returns and allow only the displayed action once. Close capture and inject late frames or shortcut events. Verify no capture restarts.
