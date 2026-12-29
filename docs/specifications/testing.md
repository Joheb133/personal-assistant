# Automated testing and evaluation

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20testing%22)

Run [the simulation launcher](../SIMULATION.md) before arranging [optional physical checks](../TEST-BRIEF.md). Additional scenarios live with their owners in [Study Along](study.md#63-shared-activity-acceptance-tests), [Windows](desktop.md#64-desktop-context-and-action-acceptance-tests), [voice](voice.md#66-spoken-draft-acceptance-tests), [conversation](conversation.md#67-multi-intent-acceptance-tests) and [memory](memory.md#68-continuity-and-migration-tests).

## 2.19 Automated user testing

The v4 pilot adds [unfamiliar goals](agent.md#69-agent-acceptance-tests), [context changes](context.md#610-context-acceptance-tests) and [authority checks](permissions.md#611-permission-acceptance-tests). Running a recorded plan can demonstrate a control or safety property. Evidence of independent tool choice requires a model that has not seen the plan.

Build a reusable runner around the existing temporary vaults, course replay, browser checks and in-memory voice tests. Exercise the same conversation, dispatcher, service and persistence paths used in normal sessions. Direct tool tests still check individual contracts. Only a run through the user interface or its normal input path counts as evidence of conversational task completion.

**Isolation.** Give each simulated user a disposable vault, legacy fixtures, database, indexes, preferences, job queue, activity history, browser profile and simulated desktop. Bind every participating client and worker to that environment. Fail closed if any component would use personal paths, credentials, devices or live actions. Disable network access by default. Test cleanup after cancellation and crashes, and check for writes outside the sandbox or leakage between users. The current desktop practice launcher alone does not isolate Study Along and T3.

**Desktop focus.** Run Python controller tests without widgets and Electron checks [offscreen](../SIMULATION.md#hidden-desktop-checks) with a disposable profile. Fail a smoke run that shows a window or takes focus. Keep real visibility and focus checks active. Simulate native state transitions separately to cover accepted and refused reviews. Report real-device and interactive evidence separately.

**Three roles.** A scripted or small-model actor receives a private goal, facts, speaking style and constraints. It can adapt to replies, hesitate, interrupt, contradict itself or abandon a task. The assistant under test gets only what it would observe in normal use. An independent evaluator can review pacing, relevance, factual grounding and unnecessary friction against a rubric. Code verifies effects using reference facts, tool events, files, database state, played audio and simulated device state. A favourable model review cannot override a failed check.

**Execution and cost.** Support deterministic offline scripts and recorded responses for regression. Run live model trials separately with synthetic data, an explicitly authorised provider, supported access and per-run limits on requests, duration and spending. Keep credentials outside simulated users. Stop at the limit and report incomplete coverage. Parallelise independent text and vault runs within resource limits. Start with one queued worker for local speech inference and reserve the machine for one real-time latency trial at a time. Measure contention before increasing concurrency.

**Voice loop.** Feed generated speech from varied voices and permitted human recordings into the real listener in timed blocks. Send recognised turns through the assistant and capture actual synthesised output in a virtual audio sink. Let the actor react to what played, including partial speech before an interruption. Keep captured microphone input, media audio and assistant output distinct. Inject pauses, noise, echo, overlaps and device failures independently. Distinguish accelerated event simulation, real-time in-memory audio and physical headset measurements.

**Long-term use.** Advance a simulated clock across months of sessions, reminders, reviews, corrections, inactivity and restarts. Seed conflicting preferences, similar ideas, stale projects and distractors at the vault sizes in §6.2. Compare the resulting vault, retrieval and review state with the expected history after edits, reindexing and forgetting. Keep accelerated time separate from sustained resource and latency measurements.

## 6.1 First usable release (phases 1–3)

Use temporary vaults and synthetic fixtures. Exercise the public tools across restarts and a full index rebuild. The scenarios below define observable outcomes.

1. **Capture without organising.** Save a rough game mechanic, an unclassified thought, a quote and a five-hour video URL. Preserve wording and available provenance. Retry a request without creating duplicates. Do not invent a transcript or attribution.
2. **Learn from conversation.** Mention an interest in Searle during ordinary conversation without a save command. In a later session, retrieve the interest and motivation. A suggested reading topic is visibly attributed to the assistant. Neither entry changes the study agenda.
3. **Choose to learn.** Browse saved interests, select one for a short lesson and link the resulting teaching records to the original interest. Verify that starting a lesson grants no mastery.
4. **Recover a vague memory.** Place a plain Markdown note about learning Sesotho and the child who left and came back in a read-only fixture. Ask for the video about returning home and personal growth. Find the note among unrelated results even when the key search terms are absent. Quote the supporting passage and link the correct vault. Verify the legacy tree is unchanged.
5. **Develop an idea.** Revisit a project related to a saved idea. Suggest a concrete experiment grounded in both records. Preserve the original idea. Dismiss the suggestion and verify it stays dismissed after a rebuild.
6. **Correct and forget.** Correct an inferred preference, forget a writable note and exclude a legacy note. Confirm obsolete claims no longer guide answers and removed material stays out of search, derived suggestions and rebuilt indexes.
7. **Protect the existing teacher.** Run the teaching regression suite. Verify prerequisite ordering, requirement gaps, mastery, FSRS scheduling, idempotent grading, append-only review history and reconstruction from Markdown.

8. **Exercise T3.** Dictate an idea, read the reply aloud, then recover the idea in another session. Discuss a supplied diagram using an image-capable model. Record microphone, playback and provider checks separately from automated fixture tests.

## 6.2 Engineering checks

- **Scale and retrieval.** Benchmark synthetic vaults at 1,000, 10,000 and 200,000 notes. Report indexing time, disk use, peak RAM/VRAM, median and p95 query latency and top-five recall on labelled queries. Compare lexical and hybrid retrieval. Verify a single edit leaves unchanged passages untouched. Repeat with embeddings offline.
- **Provider portability.** Replay equivalent synthetic capture, recall, reasoning and teaching tasks across available providers. Record tool selection, attribution errors, duplicate writes, latency and usage when exposed. Document missing capabilities. Keep automated core tests independent of paid services.
- **Background safety.** Interrupt jobs, restart the worker and rebuild the index. Verify results appear once. Forget a source while its job is running and confirm no output survives. Test foreground preemption, budget exhaustion and offline operation with outbound API calls blocked.
- **Live interaction.** Replay timestamped events before using real devices. Test interrupted playback, partial transcripts, delayed screenshots, paused capture, excluded windows and buffer expiry. Verify no raw media persists by default. Measure time to first audible response and interruption delay on the target machine.

## 6.5 Hands-off acceptance and regression testing

Provide one launcher with the following modes. Map every registered capability to a scenario, its expected effects and a check for refusal, failure or unavailability. Cover the existing scenarios in §§6.1–6.4 as their adapters become available. List gaps explicitly.

| Mode | What it exercises |
| --- | --- |
| Quick | Offline checks after a change, including isolation, tool contracts, permissions and representative conversational tasks. |
| Regression | Replay previously discovered failures with fixed inputs and expected state. |
| Conversation | Goal-driven actors vary phrasing, knowledge, patience, interruptions and decisions across topics. |
| Voice | Run the speech loop with controlled timing, noise, recognition errors and simulated device changes. |
| Lifetime | Simulate months of use and measure retrieval, vault growth, duplication, stale claims and recovery. |
| Overnight | Combine bounded runs, sustained operation, restarts and resource monitoring. Produce a report unattended and release workers on completion. |

### Required end-to-end scenarios

1. **Use conversation alone.** Ask what the assistant can do with an integration disabled. Enable it in the fixture and repeat. Save and recover an idea, change speech speed, request a briefing and cancel a pending action without opening settings or task controls. Repeat by text and voice. Verify the advertised capabilities, actual effects and absence of duplicate writes.
2. **Remember across sessions.** Mention a documentary about returning home casually, clarify the intended idea, revise one detail and ask about growth weeks later. Restart and rebuild among similar notes. Confirm the right source and correction survive. Forget the idea and verify it stays absent. A second simulated user must never find it.
3. **Adapt to the person.** Alternate a learner asking about recursion, a tired user requesting no questions and a casual mythology discussion. Interrupt with a side question, then resume. Verify that spoken pacing matches intent, the answer continues from what played and no unearned mastery is recorded.
4. **Recover from audio failures.** Include “siren” misheard as “iron”, breathing, desk impacts, mid-sentence silence, overlapping media speech and a disconnected output device. Check correction, false triggers, premature submission, interruption, replay and recovery without another model request for already generated speech.
5. **Catch false success.** Deny a write, interrupt a job, replay a request and simulate an ambiguous media target. Verify that reports match actual effects, no unrelated state changes and no sandbox accesses a real device or account. Repeat a known failure after the fix and retain the regression case.

### Evidence for each run

Report task completion alongside **avoidable manual interventions per task**. Count required button presses, command lookups and manual filing separately from necessary consent, meaningful clarifications and unavoidable OS steps. Include abandoned and failed tasks. Routine supported flows should require zero avoidable interventions.

Track unnecessary questions, unsupported claims, false recall, duplicate records, missed or premature turns, false interruptions, transcription errors, median and p95 time from end of speech to first audible answer, resource peaks and provider usage. Time acknowledgements separately. Any unauthorised capture, disclosure or action fails the run.

For each failure retain a minimal, sanitised reproduction with seed, synthetic starting state, configuration, event timing, tool calls, expected and actual effects, and permitted audio fixtures or regeneration instructions. Preserve recorded responses for deterministic replay when allowed. Report passed, failed, skipped and unverified checks separately. Distinguish simulated, live-provider and physical-device results. Reserve user feedback for subjective teaching quality, naturalness and real conditions the harness cannot reproduce.
