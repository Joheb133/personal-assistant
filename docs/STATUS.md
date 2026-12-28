# Implementation checkpoint · 28 December 2026

The current release is a personal assistant with a T3 MCP interface, a Windows client and [Study Along](STUDY.md) for Chromium browsers. Use [the quick start](../README.md) on this machine. The original nine teaching tools are preserved. An explicit request can save a note directly from speech or text. Invited activities checkpoint automatically. In T3, conversational capture and initiative depend on the chosen model calling the tools.

## Handoff for the next session

**Teaching first, 28 December 2026.** Follow the [learning workflow](ROADMAP.md#teaching-comes-first). The article revision fix for [#3](https://github.com/Joheb133/personal-assistant/issues/3) keeps earlier answers and second opinions out of reopened prompts and new teaching detours. Historical questions remain visible in the activity record. Legacy turns without individual revision evidence stay historical. Offline checks passed 317 targeted Python tests and 49 JavaScript tests. Live Chromium and model behaviour remain unverified.

**Next study milestone.** [Explicit practice](https://github.com/Joheb133/personal-assistant/issues/24) currently offers a worked example and optional ungraded exercise from a saved question. Connect it to prior understanding, record one verified attempt through the review service even across retries and restart, and demonstrate return to the same lesson, mode and playback speed. Use a disposable lesson before a live trial.

**Desktop work on hold.** Recovery PRs [#66](https://github.com/Joheb133/personal-assistant/pull/66), [#67](https://github.com/Joheb133/personal-assistant/pull/67) and [#68](https://github.com/Joheb133/personal-assistant/pull/68) merged through `bc48f10`. The additional opt-in Luna UI is preserved separately on `feature/47-desktop-luna` at `e4c6601`. Its live checks remain open. Leave it parked along with Windows and app integrations. See the [decision log](DECISIONS.md).

### Earlier recovery verification

The [opt-in desktop turn](LIVE.md#offline-tool-turn) searched a disposable study note and read the selected passage using an opaque reference. The recording provider received neither the unapproved title nor the permanent reference. A withdrawal during source validation stopped the first playback poll. The shared broker also blocked a recipient change during the last grant lookup. Neither the launcher nor the ordinary Send path enables these trials. The note adapter still performs file identity checks synchronously. Keep it out of live playback until authority checks can meet the nonblocking client contract.

Offline verification passed 1,735 Python tests, 49 JavaScript tests, 25 scripted trials, eight regression scenarios, Ruff and dependency checks. Four optional checks were skipped across the Pydantic AI comparison, semantic model and two offscreen Windows trials. Separately, a native check measured only a disposable child and verified its process handle changed state at exit. Enumeration and missing API cases used fake Windows calls. No real process inventory, personal vault, live account, headset or model trial was used.

**Read-only lookups · [#46](https://github.com/Joheb133/personal-assistant/issues/46).** The opt-in [memory adapter](specifications/knowledge.md#standalone-read-only-previews) can search selected note passages and list selected activity checkpoints. A passage needs its own approval and a reference issued in the current turn. Windows lookups decline files without a readable update sequence number. The adapter checks revisions and exclusions again before disclosure. Path screening can hide ambiguous prose. Recent activities now sort by the instant of the last update across time zones in the service, MCP and previews.

Offline checks compared service and MCP results on disposable records and verified that previews left notes, grades and suggestion eligibility unchanged. Additional checks covered mapped edits, clipped paths, interrupted reads and withdrawal during disclosure. No everyday client enables these lookups. No personal vault, live provider or physical device was involved.

**Context selection · [#45](https://github.com/Joheb133/personal-assistant/issues/45).** The [standalone selector](specifications/context.md#standalone-selection-contract) leaves personal records untouched for greetings and new subjects. The client identifies a follow-up, recall or return and supplies eligible records. An ambiguous return needs clarification. Resuming a task never restarts observation. Offline tests inspected synthetic provider requests for corrections, played speech, changed revisions, expiry during a turn and tight byte limits. Only the disposable desktop integration uses the selector. No live provider is connected.

**Standalone permissions · [#44](https://github.com/Joheb133/personal-assistant/issues/44).** The opt-in [broker](specifications/permissions.md#standalone-adapter-contract) checks each read, disclosure, retention decision and action separately. A result can be sent once by default. If a write might have completed but its receipt cannot be verified, the broker stops and reports the outcome as unknown. Earlier verified outcomes remain visible. Offline tests used disposable adapters and checked changed accounts, expired approvals, cancellation and repeated submissions. No everyday client or real provider is connected to this broker.

**Capability inventory · [#19](https://github.com/Joheb133/personal-assistant/issues/19).** “List capabilities” reflects the current session, remaining requests and input limits in both clients. The [registry](../brain/inventory.py) also describes the 23 existing MCP tools, desktop suggestions and six pilot tools. Discovery grants no access. The desktop omits optional suggestions when they would crowd out the question. A later excerpt or image can still exceed the limit at submission.

After updating [Study Along](STUDY.md), reload the extension and start a fresh invitation with the matching host. The panel and host check compatibility before opening the source. Both clients require a preview displayed before the microphone captured the decision. Background noise close to display can require a fresh confirmation. Local decisions work without a frame. Study Along tracks microphone status separately from discarded words. Bookmarking during recognition leaves follow-up availability visible. A late failure cannot switch off a restarted microphone.

Offline checks used synthetic audio through the microphone buffer and listener. Both clients refused early and incomplete confirmations and accepted fresh ones. A dropped block invalidates the entire recording, even if a transcript is already being prepared. A sweep across all three pause settings discarded 510 damaged replies and accepted the next intact utterance with and without a buffer reset. Additional fixtures covered mixed panel and host versions, interrupted and appended speech, delayed practice replies, stale player choices and detours, removed quick models, voice modes and MCP compatibility. Real browser rendering, signed-in clients, plan image acceptance and physical devices remain unverified for this change.

**Request limits · [#32](https://github.com/Joheb133/personal-assistant/issues/32).** Each interactive client session shares [one allowance](LIVE.md#request-limits) across its model calls. The default is 100 requests and 32 KiB of text input per request. Separate clients have separate allowances. Offline checks covered cancellation during setup, paired reservations, refused lookups and local actions after exhaustion. A separate signed-in [synthetic probe](../scripts/agent_probe.py) at `f6550f4` used low reasoning on both requests. Luna returned the random label after one lookup, using 205 reported tokens. No personal data, live speech or physical devices were involved. This check grants no further access.

**Windows conversation window · [#58](https://github.com/Joheb133/personal-assistant/issues/58).** The desktop now labels each speaker and groups Send with the draft. [Local controls](LIVE.md#try-it) still work offline. Synthetic Tk checks at 96 DPI covered 900×600 and 780×400, including long replies, resizing, interruption, errors and declined review. The minimum grows to fit scaled controls and optional activity rows. Synthetic checks at 100% and 150% Tk scaling verified control widths and readable transcript lines during simultaneous microphone, replay, side question and background activity. Physical display scaling, audio, real capture and signed-in sessions remain untested for this change.

**Phase 5 · 28 December 2026.** Follow the [branch and release workflow](DEVELOPMENT.md). The [Luna reset trials](research/reset-trials.md) at the public baseline `8cd0de0` passed 47/50 candidate attempts. All three misses involved a lesson save or missing assessment. All 20 denied and interrupted attempts avoided reads and writes. A separate [paired check](research/reset-trials.md#follow-up--paired-interruption-check) delivered five stops per route before dispatch. Neither route answered, read or wrote after a stop. Keep the existing route active. Speech with live inference and real client permission changes remain unverified. Earlier commit identifiers and tags in historical reports refer to the private development history.

**Phase 4 · 28 December 2026.** Read the [pilot report](research/pilot.md) and [decision 14](DECISIONS.md#14-keep-the-direct-loop-for-the-next-opt-in-integration). The prototype runs only through the disposable runner. No new capability is enabled in the everyday desktop or Study Along clients. The [frozen protocol](research/pilot-cases.md) separated scoring from the model. At `6747a63` Luna completed the two-request probe and ten of ten attempted comparison goals, five of them unfamiliar combinations. The comparison used 39 of 40 authorised inference requests. No further use was authorised. Missing evidence, denial and interruption were evaluated offline, with no live claim for those cases.

Both runners passed 25 scripted cases. The final project suite with native Windows fixtures passed 505 tests. The optional Pydantic AI module was skipped there and passed nine tests in the isolated comparison environment. All 20 JavaScript tests, eight regression scenarios, real-time virtual speech simulation, Ruff and dependency checks passed. The [paired voice test](../scripts/agent_voice.py) passed 20 warm pairs with fixed model answers. The later guard changes in `7ff7347` were tested offline only. No private vault, real game library, process inventory, microphone or headset trial was involved.

The decision is to keep the direct loop for a future opt-in integration. Check live issues before starting more work. Production permission controls, shared budgets across legacy clients, real speech latency and repeatability remain open. Keep the previous checkpoints below as historical context.

### Planning checkpoint before the pilot

**v4 planning · 28 December 2026.** Read the [roadmap](ROADMAP.md), [proposed architecture](ARCHITECTURE.md) and [research](research/README.md) for the next design decision. The standalone client still uses text discussion and limited proposals. No general tool loop, provider trial, framework installation, host access or memory migration was performed as part of this planning milestone.

Research landed in `a201954` and the design in `c487ed7`. The [backlog review](research/backlog.md) accounted for all 41 original issues. The planning pass updated 14, opened 16 and closed none. The 57 issues had 46 verified blocking relationships with no cycles. All 144 links from issue bodies to repository documents resolved on GitHub. The proposed permissions inventory covered all 23 MCP operations in the current source. These are documentation and tracker checks. The application test results below predate this change.

At this checkpoint the [pilot](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22v4%3A%20pilot%22) had four independent starting points. Check live blockers before starting.

| Start | What it enables |
| --- | --- |
| [#42 · offline tool responses](https://github.com/Joheb133/personal-assistant/issues/42) and [#32 · provider limits](https://github.com/Joheb133/personal-assistant/issues/32) | A separately authorised [Luna probe](https://github.com/Joheb133/personal-assistant/issues/43) with no personal data |
| [#19 · capability inventory](https://github.com/Joheb133/personal-assistant/issues/19) | [Permissions](https://github.com/Joheb133/personal-assistant/issues/44), scoped retrieval and computer evidence |
| [#28 · goal-level reporting](https://github.com/Joheb133/personal-assistant/issues/28) | [Held-out fixtures](https://github.com/Joheb133/personal-assistant/issues/50) and the [adoption decision](https://github.com/Joheb133/personal-assistant/issues/53) |

The next experiment, if authorised, starts with [a single synthetic lookup](research/openai.md#first-experiment-after-authorisation) using offline event fixtures. A signed-in probe needs separate permission and limits. Keep user data, account credentials and physical devices out of fixture runs. The [five goal families](specifications/agent.md#69-agent-acceptance-tests) define what would justify a wider change.

For existing features use the [dated audit](#specification-audit--28-december-2026) and [open P1 issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22priority%3A%20P1%22). Select a concrete outcome and check its blockers. See the [project workflow](../AGENTS.md) for what to record once it is verified.

**Specified, awaiting implementation** · [v3.11 personal understanding](specifications/memory.md#222-personal-understanding-and-memory-consolidation). A desktop trial critiqued an analogy and created the requested KV-cache task in the vault. The task alone does not carry the learner's reasoning forward. [Desktop discussion](../brain/live.py) keeps session history and the [dispatcher](../brain/capabilities.py) holds a bounded discussion outcome. Ordinary discussion does not yet consolidate a cross-session learner profile. The exact original critique has not been recovered.

For memory work use the [continuity tests](specifications/memory.md#68-continuity-and-migration-tests) in disposable vaults. [Readable filenames](specifications/knowledge.md#223-readable-managed-notes) are a separate compatibility change. [Capture](../brain/memory.py) uses a retry-derived key or UUID and [indexing](../brain/library.py) expects the filename stem to equal the managed ID. Renaming a managed note by hand today can make it disappear from recall. No vault migration has run.

**Partial delivery** · [v3.10 multi-intent turns](specifications/conversation.md#221-multiple-intentions-in-one-turn) landed in `59ff61b`. Desktop discussion can retain a streamed answer and review up to six actions independently. Reviewed tomorrow tasks appear in briefings from local midnight. A standalone task can miss its date. The existing 24-hour deferral of a selected note is separate. Verification on 28 December passed 370 Python tests with Windows fixtures, 20 JavaScript tests and Ruff.

The [model proposal path](../brain/client_actions.py) currently excludes questions-disabled mode, attached images and related-note discussion. A mixed request can lose its actions in those paths. Study Along lacks the desktop batch flow. Proposed captures still require a matching user excerpt of at most 500 characters. Generated exploration notes, dependent actions, broader scheduling and cross-provider comparisons remain open. The [full acceptance matrix](specifications/conversation.md#67-multi-intent-acceptance-tests) is a target, not a report of completed trials.

**Specified, awaiting implementation** · [v3.9 spoken drafts](specifications/voice.md#220-holding-an-unfinished-spoken-request). The current [listener](../brain/voice.py) adapts silence timing for selected phrases and ends a segment at 3,000 blocks of 20 ms. It can submit a fragment ending in “over time” after ordinary silence. It cannot yet hold a multi-segment request. [Relaxed and Review speech](LIVE.md#speech-controls) are existing options. The [new acceptance cases](specifications/voice.md#66-spoken-draft-acceptance-tests) are planned tests.

**Checkpoint** · v3.8 implementation through `d3c1531`, with the release guide at `01a744b`. This is a dated snapshot. Check `git status -sb` and `git log -5 --oneline` before assuming the checkout still matches it. The [vision](VISION.md), [preferences](PREFERENCES.md) and [decisions](DECISIONS.md) carry the context behind the [requirements](SPEC.md).

**Where to start.** The desktop and Study Along share conversational actions. Windows replay requires an invitation. The [automated runner](SIMULATION.md) exercises disposable users and records observed effects. The [earlier test summary](#checks-on-27-december) separates controlled simulations from field evidence. The reported counts refer to that implementation run.

| If the next task concerns… | Start here | Keep this distinction in mind |
| --- | --- | --- |
| Understanding a request | [Intent recognition](../brain/intents.py), [action registry](../brain/capabilities.py), [model proposals](../brain/client_actions.py) | A recognised request, approved action and verified effect are separate events. |
| Teaching and interruption | [Conversation](../brain/conversation.py), [coordinator](../brain/coordinator.py), [voice trials](VOICE-TRIALS.md) | Generated text, completed playback and what the user actually heard can differ. |
| Recall or a missing note | [Memory service](../brain/memory.py), [retrieval](../brain/retrieval.py), [storage configuration](../README.md#data-and-privacy) | Verify source and index separately. Use disposable data for reproductions. |
| A shared source | [Study Along](STUDY.md), [Windows adapters](WINDOWS.md) | A browser invitation covers its source. Window replay, audio and player control have separate permissions. |

**Open evidence gaps.** Measure end-to-end delay with the selected provider and real headset. Check actual player isolation, Bluetooth recovery and sustained performance during gameplay or a long course. Assess factual grounding on unfamiliar topics with and without relevant notes. These are candidates for the next investigation. No live account or device trial is scheduled by this document.

## Specification audit · 28 December 2026

This snapshot compares v3.11 with code through `b3af691`. [GitHub Issues](https://github.com/Joheb133/personal-assistant/issues) holds live status and prerequisites. At filing, 41 issues covered the remaining work, with 22 blocking relationships. Some issues request a measurement or decision. Closing those may leave the implementation unchanged.

### First work to pick up

1. **Protect the user's words.** Reproduce unintended capture in [#1](https://github.com/Joheb133/personal-assistant/issues/1) and missing discussion in [#14](https://github.com/Joheb133/personal-assistant/issues/14). Fix task dates in [#2](https://github.com/Joheb133/personal-assistant/issues/2) after the clause boundaries are reliable. These failures can occur even though the regression suite passes.
2. **Build memory safely.** Start [#5](https://github.com/Joheb133/personal-assistant/issues/5) with the feature disabled, then verify inspection and erasure in [#6](https://github.com/Joheb133/personal-assistant/issues/6). Recency in [#7](https://github.com/Joheb133/personal-assistant/issues/7) and consolidation in [#8](https://github.com/Joheb133/personal-assistant/issues/8) can proceed independently from there. Prove the next-day lesson in [#9](https://github.com/Joheb133/personal-assistant/issues/9) using a fresh session. A pending job must leave the lesson usable.
3. **Run independent work alongside that sequence.** The article revision bug [#3](https://github.com/Joheb133/personal-assistant/issues/3), readable filenames [#4](https://github.com/Joheb133/personal-assistant/issues/4), draft handling [#11](https://github.com/Joheb133/personal-assistant/issues/11) and Windows question timing [#20](https://github.com/Joheb133/personal-assistant/issues/20) do not depend on the personal profile. A fresh primary vault is acceptable. Bulk renaming [#38](https://github.com/Joheb133/personal-assistant/issues/38) is optional and does not block new notes.

### Findings by area

| Area | Evidence at the audit | Work identified |
| --- | --- | --- |
| [Conversation](specifications/conversation.md) | An in-memory dispatcher accepted “Pause the video” as part of a note and prepared a standalone tomorrow task without a date. A literal `@suggest` in synthetic prose discarded the rest of the answer. | Clause boundaries [#1](https://github.com/Joheb133/personal-assistant/issues/1), timing [#2](https://github.com/Joheb133/personal-assistant/issues/2), streamed answers [#14](https://github.com/Joheb133/personal-assistant/issues/14), context coverage [#15](https://github.com/Joheb133/personal-assistant/issues/15), dependencies [#16](https://github.com/Joheb133/personal-assistant/issues/16), attributed drafts [#17](https://github.com/Joheb133/personal-assistant/issues/17), scheduling research [#18](https://github.com/Joheb133/personal-assistant/issues/18) and contextual help [#19](https://github.com/Joheb133/personal-assistant/issues/19). |
| [Voice](specifications/voice.md) | The listener ends an audio segment at 60 seconds. Study Along limits a question to 1,600 characters in both the panel and host. Recognition timing and semantic completion are separate problems. | Hold and join [#11](https://github.com/Joheb133/personal-assistant/issues/11), preserve long requests across clients [#12](https://github.com/Joheb133/personal-assistant/issues/12), classifier comparison [#13](https://github.com/Joheb133/personal-assistant/issues/13) and device evidence [#30](https://github.com/Joheb133/personal-assistant/issues/30). |
| [Personal understanding](specifications/memory.md) | A saved task is durable. The reasoning behind it remains in transient desktop history. The queue currently produces suggestions. | Turn evidence [#5](https://github.com/Joheb133/personal-assistant/issues/5), correction and erasure [#6](https://github.com/Joheb133/personal-assistant/issues/6), attention [#7](https://github.com/Joheb133/personal-assistant/issues/7), mental models [#8](https://github.com/Joheb133/personal-assistant/issues/8), next lesson [#9](https://github.com/Joheb133/personal-assistant/issues/9) and extraction benchmark [#10](https://github.com/Joheb133/personal-assistant/issues/10). |
| [Knowledge](specifications/knowledge.md) | The index checks IDs against filename stems. Recall already combines lexical, semantic and link signals. The published benchmark uses tuned queries over generated SQLite records. | Readable names [#4](https://github.com/Joheb133/personal-assistant/issues/4), recall during rebuild [#35](https://github.com/Joheb133/personal-assistant/issues/35), independent benchmark [#36](https://github.com/Joheb133/personal-assistant/issues/36), context ranking [#37](https://github.com/Joheb133/personal-assistant/issues/37), optional migration [#38](https://github.com/Joheb133/personal-assistant/issues/38) and project resumption [#40](https://github.com/Joheb133/personal-assistant/issues/40). |
| [Teaching](specifications/learning.md) and [Study Along](specifications/study.md) | The nine teaching tools and the seven ideas pilots exist. Study prompts still use earlier answers without checking each answer's article revision. Keyword buckets and short frame windows limit recall. | Article freshness [#3](https://github.com/Joheb133/personal-assistant/issues/3), verified practice [#24](https://github.com/Joheb133/personal-assistant/issues/24), topic retrieval [#25](https://github.com/Joheb133/personal-assistant/issues/25), diagrams [#26](https://github.com/Joheb133/personal-assistant/issues/26), inactivity [#27](https://github.com/Joheb133/personal-assistant/issues/27), endurance [#31](https://github.com/Joheb133/personal-assistant/issues/31) and optional check-ins [#41](https://github.com/Joheb133/personal-assistant/issues/41). |
| [Windows](specifications/desktop.md) | Fixtures cover short replay and media transport. Wake, question, selection and approval can have different timestamps. A silent fixture does not establish audible isolation. | Moment binding [#20](https://github.com/Joheb133/personal-assistant/issues/20), scoped text [#21](https://github.com/Joheb133/personal-assistant/issues/21), game and player measurements [#22](https://github.com/Joheb133/personal-assistant/issues/22) and optional catalogue research [#23](https://github.com/Joheb133/personal-assistant/issues/23). |
| [Runtime](specifications/runtime.md) | Provider selection, streaming and job controls exist. A usage link alone cannot establish that an evaluation will stay within budget. | Enforceable provider limits [#32](https://github.com/Joheb133/personal-assistant/issues/32) and preemption evidence [#34](https://github.com/Joheb133/personal-assistant/issues/34). |
| [Evaluation](specifications/testing.md) | The simulation report covers 16 dispatcher actions. Other surfaces include 23 MCP tools, the browser bridge and client controls. Successful fixtures leave live provider behaviour unverified. | Truthful coverage [#28](https://github.com/Joheb133/personal-assistant/issues/28), client isolation [#29](https://github.com/Joheb133/personal-assistant/issues/29), provider comparison [#33](https://github.com/Joheb133/personal-assistant/issues/33) and optional field evidence [#39](https://github.com/Joheb133/personal-assistant/issues/39). |

### Checks repeated for the audit

The Python suite passed 370 tests with `AI_TEACHER_WINDOWS_FIXTURE=1`. All 20 JavaScript tests, Ruff and the dependency check passed. The [simulation launcher](SIMULATION.md) passed 11 groups with `overnight --rounds 1 --workers 3 --notes 1000 --real-voice --seconds 360`. That run used accelerated in-memory speech. Physical hardware, real-time endurance and signed-in providers were outside this check. See [reproduction commands](#verification).

## Coverage by phase

| Spec phase | Verified | Remaining work |
| --- | --- | --- |
| 1. Core | Atomic managed notes, retry keys, provenance, restart recovery, session events, MCP stdio discovery of 23 tools | Replay identical tool-selection tasks through signed-in Astra and Helium clients. No provider parity claim. |
| 2. Memory | Configured legacy aliases, incremental semantic and keyword retrieval, links, scoped queries, exclusions and rebuilds. [Measurements](BENCHMARK.md) | Evaluate a larger independent set of personal queries and long documents. Full reconciliation runs at startup and periodically. Explicit rebuilds serialise catalogue access. |
| 3. Daily use | Capture interests, quotes, ideas, decisions and projects. Briefing, project resumption, explicit study activation and FSRS regression tests pass. | Verify real T3 dictation and playback. Saving a resource link leaves capture off. |
| 4. Local intelligence | [Windows worker](WORKER.md) with bounded jobs, retries, stale checks, template or local model experiments. Tested portable ROCm with both text models on synthetic inputs. | Measure resource contention with normal gaming and development sessions. Broad automatic profile extraction and summarisation remain future work. |
| 5. Initiative | Linked and semantic recommendations, generated experiments, recent delivery log, dismissal, pause and snooze survive restarts. | Suggestions appear in the client or conversation. There is no system notification channel, remote automation or continuous monitoring. |
| 6. Live | [Local voice and vision](LIVE.md), Whisper, Kokoro, optional Hey Jarvis wake detection, hands-free turns, interruption, explicit window selection and local discussion. Tested with synthetic audio and mock devices. | Measure headset latency, false triggers, device compatibility and acoustic echo in real use. |
| 7. Shared activities | Browser invitation, 1.5× video, rewinds, isolated English audio, captions, timestamped paste, local visual questions, article headings, resume, optional archive and forget. | Test physical shortcuts, headset and browser read-aloud in the everyday profile. Measure a sustained course. Replace basic keyword hints with better summaries and evaluate proactive tutoring. |

## Conversation, Windows and automated testing

The v3.8 desktop opens on a conversation. Try “What can you do right now?” for current examples or “List capabilities” for details. The [action registry](../brain/capabilities.py) defines 16 actions with client and permission checks. Desktop and Study Along share the applicable operations. T3 keeps its 23 MCP tools. Manual desktop controls remain in **Advanced**.

- Direct requests can save, recall and read notes. A scene discussion can become an attributed idea connected to a project. Corrections, deletions, links and study activation use confirmations. “Remind me about that tomorrow” puts the selected item in a future briefing after 24 hours. It does not create an operating system alarm.
- For an ordinary desktop discussion, the model may suggest a save, search, briefing, experiment, recent activity lookup or speed change. Application code validates the proposal. The user must approve it before execution. These suggestions depend on the model. Phrasing outside the recognised requests can still fall through to discussion.
- [Windows context and replay](WINDOWS.md) covers foreground selection, scoped local history, review before sharing, and verified media commands. Only eligible single-player processes support isolated audio. Named music search, arbitrary application control and universal support for protected video remain unavailable.
- Use [Test Assistant.cmd](../Test%20Assistant.cmd) for a quick offline check. The [simulation guide](SIMULATION.md) covers regression, conversation, voice, lifetime, overnight and optional local model runs. [Physical checks](TEST-BRIEF.md) are optional.

### Checks on 27 December

| Check | Result and scope |
| --- | --- |
| Regression suite | 365 Python tests including native Windows fixtures and 20 JavaScript tests passed. Ruff and dependency checks passed. The desktop subset also passed three consecutive runs. |
| Combined stress run | Two rounds of 11 groups passed with three text workers, 1,000 distractors per lifetime trial and accelerated local speech. All 16 actions had positive and negative checks. The scripted 14 goals triggered no detected requests for manual filing, button presses or command lookup. This is a text heuristic. No provider calls. |
| [Real-time speech](VOICE-TRIALS.md) | One separate run of seven synthetic cases scored 64 reference words with no recognition mismatches. Eleven responses reached the virtual sink in a median of 1.395 s and p95 of 1.998 s from end of speech. This includes local speech processing with fixed discussion replies. Neither model generation nor a physical device was timed. |
| Study and recall | Disposable Chromium passed the 1.5× player, visual question, transcript, detour, restart, article, background and handoff fixtures. Separate accelerated tests covered five hours of playback and six months of vault changes, including correction, rebuild and forgetting. |
| Windows and voice | The offscreen fixture exercised both capture backends and silent process loopback. The desktop smoke check used the local vision model. The voice smoke check used generated speech, local models and a virtual sink. Player changes used fixtures. |
| Teaching quality | A local Qwen answer about the smell of rain included an unsupported explanation that a model reviewer accepted. A regression now rejects the recorded answer. A fresh trial with a separate reviewer still failed without a note. A trial with an explicitly retrieved reference note passed. This is evidence for one topic. |

The combined run used `& '.\Test Assistant.cmd' overnight --rounds 2 --notes 1000 --workers 3 --real-voice --seconds 360`. For real-time speech, use `& '.\Test Assistant.cmd' voice --real-voice --realtime`. The trials used disposable data and left the selected discussion provider unchanged. Live subscription behaviour, personal voice recognition, Bluetooth handover, actual games, streaming sites, audible player isolation and sustained resource use remain unverified in this round.

## ChatGPT discussion

The [shared model picker](LIVE.md#chatgpt-plan) supports ChatGPT sign-in, model testing, local fallback by explicit choice and sign-out. Local speech and retrieval feed either provider. In a three-trial synthetic voice test, median time from end of speech to the first in-memory reply audio was 2.93 seconds for GPT-6.3 Astra and 2.07 seconds for GPT-6 Luna. Both answered the same question about Ireland. These timings include local speech recognition and synthesis, with no physical device latency. Network and generation delays vary. This small sample does not establish a general quality ranking.

The [conversation coordinator](LIVE.md#side-questions-and-background-tasks) supports a suspended main answer, a short side exchange and one requested background task. Tests use controlled model streams for response ordering, cancellation, on-demand details and late results. The local browser smoke test also runs a background question with a separate interjection. An invited public lookup for backpropagation returned three English Wikipedia introductions and a locally generated summary. This checks the integration only. It does not evaluate factual accuracy.

## Verification

Run the following from the checkout using the project virtual environment. Tests use disposable vaults and do not require provider credentials. Desktop and voice checks require the locally provisioned Windows runtime. See [Study Along checks](STUDY.md#reproduce-the-checks) for Chromium prerequisites.

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\ruff.exe check brain tests scripts
.\.venv\Scripts\python.exe -m pip check
node --test tests/*.test.cjs
.\.venv\Scripts\python.exe -m scripts.course_replay
.\.venv\Scripts\python.exe -m scripts.benchmark
.\.venv\Scripts\python.exe -m brain.desktop --check
.\.venv\Scripts\python.exe -m scripts.desktop_smoke
.\.venv\Scripts\python.exe -m scripts.course_smoke
.\.venv\Scripts\python.exe -m scripts.voice_smoke
.\.venv\Scripts\python.exe -m scripts.voice_benchmark
```

The Python suite, JavaScript transcript tests, Ruff and dependency checks pass. The retrieval benchmark uses a small development query set. A separate local smoke check used a temporary index over eight existing Ideas notes. Their original contents and modification times were unchanged. Ranking was tuned using the example question, which ultimately retrieved its intended note first. No personal note was sent to an external model for this check.

The portable runtime and models are ignored local assets, about 12.6 GiB including the vision model. The worker and model server stop when the launcher closes. No API billing, startup service or persistent microphone or window monitor was enabled.

## Study Along checks

- In disposable Chromium profiles the registered Windows bridge transcribed a synthetic lecture at 1.5×. After a seek to 0:27 the vision model identified the red square without a colour cue in the captions. A new session recovered the bookmark and position, answered from a pasted transcript at the correct time and stopped on navigation. A reading fixture supplied its section heading without retaining the paragraph.
- A short sample of a YouTube course of your choice played at 1.5×. After a ten-second rewind the player paused around 0:11. The local English transcriber and Qwen3 8B produced a relevant paraphrase. A separate jump straight to 1:25 stalled in the test player. The panel now indicates buffering. Network availability and unbuffered seeking remain player-dependent.
- An accelerated five-hour replay at 1.5× processed 20,001 synthetic samples covering 18,000 media seconds in 12,000 simulated wall seconds. It peaked at 84 live cues, with 61 timestamp groups including the endpoint. This tests clock handling and bounded context. Endurance, resource use and transcription quality during a full course remain unmeasured.
- Windows speech recognition correctly recognised a synthesised test question from a WAV file. No real microphone or speakers were used. The automated test simulates toolbar activation in Chromium. Chrome and Edge in a personal profile still need an interactive trial. See [reproduction steps](STUDY.md#reproduce-the-checks).

## Ideas 1–3

The Chromium fixture replayed a question from 0:27 at 0:22. A separate teaching detour survived two seeks, a speed change and a restart. “OK, back to it” restored Study together and 1.5× playback from the sentence at 0:24. A Chinese Room article and a saved puzzle project produced a rulebook experiment. The local model developed a draft, dismissal suppressed the repeat and the draft stayed out of the vault.

The MCP subprocess, desktop controls and simulated speech tests cover the same actions at their respective interfaces. Real headset recognition, whether a learner reliably resumes within 30 seconds and the usefulness of suggestions over several days still need hands-on trials.

## Ideas 4–7 and test audit

The earlier Ideas 4–7 run passed 132 Python tests, 14 JavaScript tests, Ruff, dependency checks and the Chromium, voice and desktop smoke checks. The [optional testing brief](TEST-BRIEF.md) covers subjective and physical checks. Start with **Try Assistant.cmd** for sample data. The practice launcher isolates the desktop only. Tests simulate cleanup after both normal and failed launches.

| System | Automated evidence | Needs a person |
| --- | --- | --- |
| Voice speed and hardware | [60 synthetic turns](LIVE.md#onset-preloading) with the local 8B model. Preload remains opt-in. The runtime reported no resident model after 60.4 seconds idle. | Headset output delay, real wake timing, stutter during normal work or gaming. |
| Recognition and correction | A synthetic Whisper trial recovered “John Searle” and “backpropagation” with hints. Desktop and panel tests cover one corrected submission, discard, changed moments and microphone shutdown. | Personal accent, pauses, coughs, nearby speech, echo and controls in a real browser profile. |
| Second opinion | An MCP subprocess returned a reply by code. A separate Chromium test accepted a fixture response and saved its source and uncertainty. Redaction, expiry, duplicate rejection and interruption are covered with synthetic data. | Fresh signed-in T3 chat, clipboard behaviour, model tool choice, quality and honesty of the answer. |
| Briefing and retrieval | Simulated weeks cover continue, later, drop, corrected notes, restart and unknown durations. Chromium saved real chapter-track metadata from the fixture. | Whether the right idea comes back at the right moment. Course players can omit chapter tracks. |
| Learning, creative work and attention | Simulated replay, source changes, detours and saved examples exercise the mechanics. | Accurate tutoring and diagram interpretation, useful experiments, sustained resource use and recovery in real sessions. |

The weekly card appears on request in a briefing. It requires a due deferral, evidence of unfinished study or a connection between older material and current work. Continue records the choice and supplies a next step. Later defers the reminder for a week. Drop suppresses that reminder and leaves the note intact. Completion and assessed mastery remain separate from these choices.
