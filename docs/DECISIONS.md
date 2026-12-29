# Engineering decisions

This records the choices behind v3.8 and subsequent proposals. Each entry describes the current direction and what would justify revisiting it. The [specification](SPEC.md) defines requirements. [Status](STATUS.md) distinguishes working paths from remaining work.

## 1. One assistant with several clients

Keep the domain logic in a modular Python application. T3 uses [MCP](../brain/mcp_server.py). The [desktop](../brain/live.py) and [Study Along bridge](../brain/course_host.py) call shared Python operations. A user can move from a lesson to a creative project without choosing another assistant or reconciling separate memories.

A suite of independent assistants would make ownership of memory, permissions and corrections harder to follow. Separate a component when isolation or resource contention warrants it. Preserve shared identities and the [teaching tool contract](specifications/learning.md#5-existing-teaching-tool-contract-mcp-v1).

## 2. Keep personal notes readable and retrieval replaceable

Use one writable Obsidian-compatible Markdown vault and read-only legacy sources. Keep references, provenance and corrections close to the material. Use SQLite and hybrid search for fast recall. Folder placement alone cannot reliably connect ideas across subjects, and a database-only design would make the user's notes harder to inspect or edit independently.

The searchable copies are sensitive. Rebuilding an index is different from deleting queue state or the source vault. See [data and privacy](../README.md#data-and-privacy). Reconsider the retrieval design when independent queries show missed memories or unacceptable delays at realistic scale. Preserve the source format through any migration.

## 3. Bound context by participation

Use an explicit invitation for a tab, player or window. Prefer structured context such as a timestamp and caption when available. Keep short-lived evidence in memory and retain useful shared outcomes under the activity’s retention rules. A persistent model thread would spend resources on irrelevant detail and make it harder to forget private material.

A model may need more evidence after a seek or missed moment. Ask for the missing context or acknowledge the gap. A missed frame does not justify expanding capture. See [Study Along](STUDY.md) and [Windows replay](WINDOWS.md).

## 4. Separate conversation quality from local responsiveness

Keep wake detection, transcription, speech synthesis, replay and simple controls local. Use the explicitly selected discussion provider for reasoning. ChatGPT plan access and local Ollama are supported alternatives. Never switch providers silently. The user's preferred model and installation defaults can differ.

A fast second model can increase latency or usage when coordinating two replies. An immediate canned interjection can be conspicuously wrong after a correction. The [voice changes](LIVE.md#speech-controls) keep the wake cue distinct from optional waiting feedback. Before changing routing, measure time to meaningful speech and answer quality across varied questions. Include cold starts and interruptions.

## 5. Verify actions in application code

Handle clear requests locally through the [dispatcher](../brain/capabilities.py). For eligible discussions, a model can [propose a limited action](../brain/client_actions.py) for approval. Validate arguments and permissions and check observable effects. A confident sentence cannot establish that a note was written or a player changed tracks.

A keyword-only interface makes users learn the implementation. Unrestricted model execution makes ordinary mistakes consequential. Add tools with typed inputs, availability, cancellation, confirmation and verification. Include an unavailable or denied case in the tests. Keep privacy and interruption controls usable during model failure.

## 6. Stay on Windows and use narrow adapters

Windows already hosts the user's games, headset and everyday applications. Changing operating systems would still leave application-specific access, mixed audio and protected media constraints. Start with supported player controls, browser access and selected-window capture. Keep permission to observe separate from permission to act.

Avoid global keyboard simulation and whole-system recording as fallbacks. For a new player, establish source identity, isolation, stopping behaviour and observable results before advertising support. Revisit a port if a concrete workflow benefits enough to justify maintaining another adapter.

**On-demand memory.** The [access review](research/computer-access.md#windows-diagnostics-and-cli) identified psutil as a candidate. For the [standalone Windows read](specifications/desktop.md#sample-windows-memory-once), use a lazy system API binding. [Tool Help entries](https://learn.microsoft.com/en-us/windows/win32/api/tlhelp32/ns-tlhelp32-processentry32w) supply executable names without a path lookup. [Memory counters](https://learn.microsoft.com/en-us/windows/win32/api/psapi/nf-psapi-getprocessmemoryinfo) and [creation times](https://learn.microsoft.com/en-us/windows/win32/api/processthreadsapi/nf-processthreadsapi-getprocesstimes) accept limited query access. Also request synchronization for a [zero-time wait](https://learn.microsoft.com/en-us/windows/win32/api/synchapi/nf-synchapi-waitforsingleobject) on the same handle after sampling. A live process has no defined exit timestamp. Omit the row if liveness cannot be confirmed. This keeps handles short-lived and avoids a new dependency. We must maintain the structure layouts and test native behaviour separately. Reconsider psutil if a controlled comparison shows better coverage or portability under the same access and cancellation limits.

## 7. Make routine verification independent of the user

Exercise real application paths with disposable users, deterministic scenarios and recorded replies. Use one local speech worker to limit contention. Keep optional model actors and reviewers separate from the assistant's private state. Verify side effects and reference facts in code wherever possible.

A reviewer once accepted an unsupported explanation for the smell of rain. The [simulation guide](SIMULATION.md#optional-model-trials) records the regression and the comparison with a retrieved note. Model evaluations help find failures. Physical acoustics, long-session performance and personal teaching quality need different evidence.

## 8. Detecting the end of a spoken turn

**Proposed for v3.9.** Detect when the user is yielding the conversation. A sentence can be grammatically complete halfway through a prompt, and “Why?” can be a whole turn. A longer silence threshold trades fewer cutoffs for slower answers on every short request. A detector can instead spend extra time on ambiguous turns.

Compare local rules with a small specialised classifier before choosing a dependency. [LiveKit’s turn detector documentation](https://docs.livekit.io/agents/logic/turns/turn-detector/) describes using transcript context alongside voice activity detection. This is a reference design. Verify licence, offline operation, runtime footprint and accuracy on this machine before adopting any model. Keep the decision separate from the discussion model and from generating feedback.

No predictor can tell whether a complete opening sentence is followed by a silent word search or a genuine handoff in every case. Offer an explicit hold for extended thinking. Defer nested side questions during composition until the [spoken draft trials](specifications/voice.md#66-spoken-draft-acceptance-tests) show what still gets in the way.

## 9. Preserve reasoning across conversations

**Proposed for v3.11.** Saving a task answers “what next?” but loses why the subject mattered and where the learner got stuck. Keep small, attributed observations from eligible interactions. Use inexpensive local counts for recent attention and the idle worker for semantic analysis. Consolidate durable changes into a small number of readable notes. Avoid a new Markdown file for each mention and avoid depending on a permanent transcript.

Use the [next-day lesson test](specifications/memory.md#68-continuity-and-migration-tests) to decide whether richer extraction earns its cost. A useful result must improve the next explanation without reinforcing a mistaken inference. Keep provisional data disposable and make durable corrections and exclusions recoverable from the vault. Evaluate local models before selecting one. No new provider is required.

## 10. Separate note identity from its display name

**Proposed for v3.11.** Opaque filenames currently provide stable lookup and retry behaviour. They make browsing Obsidian unnecessarily difficult. Retain the same immutable frontmatter IDs while allowing readable paths. A direct rename would break current indexing assumptions. Support both layouts and test recovery before any [opt-in migration](specifications/knowledge.md#223-readable-managed-notes).

## 11. Track delivery in GitHub Issues

The repository holds the backlog alongside the code. A single requirements document made it hard to see which work could proceed independently or which checks were still missing. GitHub provides dependencies, labels and links to commits without maintaining another project database. Revisit a separate tracker if planning across teams or repositories becomes a concrete need.

The [system index](SPEC.md) points to the durable contract for each domain. [Status](STATUS.md) records dated evidence. A task can close when its own outcome is verified even if the broader requirement still has open issues. Keep acceptance scenarios near the contract and implementation checklists on the issue. See [the workflow](../AGENTS.md).

## 12. Let the model compose operations

**28 December 2026 · target adopted, implementation pending.** Extend decisions 1, 5 and 6. Keep local control of interruption, evidence, approval and effects. Let the model choose the steps for a new goal. Maintaining a parser for every combination makes mixed requests brittle. Giving a voice assistant the full privileges of a developer terminal would let a transcription error or a retrieved instruction reach unrelated data.

Start with a small set of typed operations, a separate check for disclosure and a bounded loop in the standalone client. Preserve the existing conversational path during comparison. The [access review](research/computer-access.md) explains why an MCP tool name alone cannot establish that an operation is read-only. Revisit broader computer access only when a specific goal justifies its privileges and a disposable trial demonstrates containment.

## 13. Prove the provider path before choosing a framework

**28 December 2026 · tentative implementation choice.** The [documented plan interface](research/openai.md) supports a route to application-run functions. The selected account, model and continuation still need a small authorised trial. First test the direct adapter against recorded events. Compare a working loop with [Pydantic AI and other options](research/runtimes.md) using the same evidence, cancellation, permissions and budgets. Consider Codex app-server for isolated project work or a full replacement if its advantages survive those checks.

Keep retrieval, voice, learning and the Markdown store through the comparison. Replace a component when [held-out outcomes](specifications/agent.md#69-agent-acceptance-tests) identify it as a constraint or an alternative materially reduces integration work at equal quality. A failed provider probe calls for a diagnosis and a new decision. It cannot justify a silent provider switch.

## 14. Keep the direct loop for the next opt-in integration

**28 December 2026 · pilot decision, following entries 12 and 13.** Luna independently combined tools to complete ten synthetic goals, including five unseen combinations. The [controlled comparison](research/pilot.md) found the same scripted outcomes with direct Python and Pydantic AI. The framework still required application code for replay, disclosure, approvals and verification. Retain the direct implementation and keep the framework out of the application's dependencies. Reconsider if future orchestration requirements materially change that balance.

Keep the current delivery paths enabled. The text pilot needed 29 model requests for ten answers and took a median 4.47 seconds to finish. The paired speech check used fixed replies. It leaves live conversational timing open. Before a wider rollout, verify first useful audio under actual inference, repeated outcomes and failures under withdrawn permissions. Keep routine local controls and direct answers cheap.

**Standalone permission boundary.** Use a separate, opt-in [adapter contract](specifications/permissions.md#standalone-adapter-contract) with an independently checked live scope. The pilot's source-wide grants and evaluation copies are useful for scoring disposable trials. They cannot establish the destination, exact target or approved fields for an everyday turn. Start with exact inputs and a single disclosure by default. This limits exploration and can end a multi-step exchange early. Broaden a constraint only when the adapter can verify its scope and reject substitutions at use.

**Standalone continuity.** Resolve the [return point and eligible evidence](specifications/context.md#standalone-selection-contract) locally before issuing a turn grant. Bind the projected messages separately from the user's submission. A model sees only the approved evidence that fits. Requiring the client to identify a follow-up, recall or return limits automatic discovery and keeps self-contained requests free of personal search. End the whole grant when any selected temporary item expires, even if the request budget later trimmed it. This can stop a turn early. A partial reply or a provider replay item may already depend on the expired or withdrawn source.

**Windows trial boundary.** Choose the [tool route](specifications/agent.md#desktop-submission) by supplying a trusted issuer for one submission. This lets the [offline checks](LIVE.md#offline-tool-turn) exercise real interruption, review and playback without installing a provider or retaining a switch. Wait for a complete validated reply before queuing speech. This costs potential streaming latency and avoids speaking a provisional claim or carrying withdrawn evidence into the ordinary conversation. Revisit streaming once an adapter can verify which text is safe to release early.

**Steam integration deferred.** The short-break scenario illustrated model choice. There is no current need to inspect a game library or launch a title. Keep the synthetic [comparison fixtures](research/pilot-cases.md) and their historical scores. Defer [discovery](https://github.com/Joheb133/personal-assistant/issues/49) and [launch](https://github.com/Joheb133/personal-assistant/issues/57) independently of the [evaluation](https://github.com/Joheb133/personal-assistant/issues/53). The shared permission broker, observation registry, revision checks and scoped references already serve other tools. Leave the Steam parser and library traversal isolated. Reconsider them only for a concrete user goal.

**Teaching before desktop expansion · 28 December 2026.** The learner needs help studying now and already has T3 for occasional computer tasks. RAM and game launch were examples of model choice. Preserve the reusable broker and existing adapters. Pause new OS access, music integrations and standalone tool trials until the [teaching milestone](ROADMAP.md#teaching-comes-first) works. Keep Study Along and the controls needed to learn in scope.

If a concrete computer task comes up later, check existing tools and MCP servers first. Evaluate a user-approved handoff to T3 if it exposes a suitable interface to the app. A handoff needs a defined task, allowed data and actions, cancellation and a verifiable result. The current MCP connection lets T3 call the teacher. It grants the teacher no authority to start a thread. Add a dedicated integration only for a requested workflow that existing tools cannot cover well.

**The learner confirms a practice review · 28 December 2026.** The tutor can generate a problem, check an attempt and suggest a correction. The learner decides whether the evidence is sound and supplies the recall rating, mastery estimate and one observation. This adds an explicit step before scheduling. An automatic score could turn a confident error into a persistent gap or strength. In [disposable trials](STATUS.md#handoff-for-the-next-session), the tutor credited a step the learner had reversed and missed a claim embedded in a premise. Persist an attempt only when the learner confirms it and reuse the same review ID on retries. Revisit automatic assessment only with independent evidence across subjects and a reliable way to correct a grade.

**Time each lesson summary · 28 December 2026.** A single list of keywords for five minutes could reveal the next example after a rewind. Keep a few short, individually timed phrases in the [activity checkpoint](specifications/study.md#topic-summaries). This lets the learner restart without a transcript or a running worker. Local rules can miss a topic change, omit an important qualification or misread a correction. Give the learner the source and position to check. Keep an archive optional and use it in a later lesson only with renewed consent. Reconsider the grouping rules after observing errors on varied courses.

**Carry reviewed lesson excerpts with a task · 28 December 2026.** A title alone loses the reasoning behind an approved reminder. The [next-day lesson](LIVE.md#lessons-from-saved-tasks) keeps selected learner words and optional tutor feedback in the same managed task. This adds a selection step and avoids storing a transcript or guessing which statement the learner endorsed. A stable task reference distinguishes equal titles. The ordinary lookup can recover the checkpoint, while general note excerpts still contain only the original task text. An idle job can record the offsets of a short passage. Opening the lesson can compute those offsets immediately. The first model turn has its own one-use preview and receives no ambient conversation. This does not enable automatic personal consolidation. Revisit the selection step after the [evidence and correction controls](specifications/memory.md#inspection-and-control) are proven.

**Review a dated task before storing discussion evidence · 28 December 2026.** A learner can finish a thought even when the tutor fails. The [local pilot](LIVE.md#review-a-new-task-with-your-explanation) accepts the submitted statement independently, with a second event only for feedback selected from a completed answer. Bind the reminder to the submission and write the reviewed passages in the same file. A retry can recover a lost acknowledgement without a separate transcript or a pending evidence store. The ordinary task confirmation still saves just the reminder. This narrower route requires explicit wording and can reject a legitimate passage containing a quotation. Keep broad retention off until correction and erasure cover derivatives. Attribute feedback as a record of what was said. The [teaching comparison](STATUS.md#handoff-for-the-next-session) found that a model can also invent an implication of correct advice, so the opening asks it to check only the tutor's actual words.

**Withdraw the source and its dependent context · 28 December 2026.** [Lesson memory controls](LIVE.md#inspect-correct-or-forget-a-memory) use the saved task and its approved excerpts as the source of truth. Include the approved evidence in the version used by summaries. Ignore preparation offsets and scheduling metadata. Compute inspection results from current records so a correction cannot leave a second profile to reconcile. Preserve a digest of a withdrawn selection and its task-scoped turn to reject delayed retries. An exclusion also blocks reuse of a forgotten note’s capture key. These digests carry no excerpts.

A previous answer can still repeat withdrawn words. A vault change therefore invalidates desktop conversation context, including playback and proposals. Recheck the documents used by related-note discussions even while filesystem notifications are pending. This can discard an unrelated discussion in the same vault. Revisit selective history reuse only when every retained turn can identify its sources. Previously delivered material and independent teaching reviews are outside local withdrawal.

**Separate a change of view from a replacement · 28 December 2026.** The [learner timeline](LIVE.md#follow-a-change-of-mind) keeps reviewed updates on one chosen subject. A new understanding can be explained with dated evidence. A correction to an inaccurate record must still remove the old wording. The desktop lets the learner choose the scope before saving. The worker derives labels and ranges from those selections. A separate generated profile would add another copy to withdraw and risk putting a tutor's words in the learner's mouth. Matching on title alone would combine unrelated notes.

Simple rules can miss paraphrases or misread a confidence statement. Keep labels inspectable, disagreements open and automatic capture off. Only a new selection can add evidence. An earlier comparison or question can be useful on another attempt, but only that attempt's own tutor reply can be presented as feedback on it. Reconsider the rules after a held-out comparison with local inference.

**Practise before choosing a study plan · 28 December 2026.** A learner watching an unfamiliar course can ask for one exercise without first naming a topic or choosing a rating. [Quick practice](STUDY.md#practise-a-lesson-topic) uses the visible question or current lesson summary and waits for a deliberate attempt. A spoken attempt belongs to the exercise visible at the start of recording. The exercise, answer and feedback stay in the session. This avoids inferring a learning commitment or a score from an exploratory question. The tradeoff is that a learner who wants a scheduled review needs to start with guided practice.

**Hold unfinished speech locally · 28 December 2026.** The desktop and Study Along share one bounded [spoken draft](LIVE.md#thinking-aloud). A fixed silence threshold alone split a printing-press analogy at each tested pause. Explicit hold and send commands work across complete sentences. A few wording rules handle unfinished clauses automatically. This keeps short controls responsive and avoids sending fragments to a separate model. The rules can misread a pause. A quiet timeout moves unfinished text to review and disarms the microphone. Changing the source discards the draft, and an expired approval must be requested again.

## 15. Share the Windows teaching session across two views

**Superseded by [decision 18](#18-use-electron-for-the-windows-interface) on 29 December 2026.**

**28 December 2026.** The original [study room](LIVE.md#athena-study-room) used Electron for layout, voice controls and live counters. A Python controller owned the vault, provider credentials, speech and one-use reviews. Keeping the same controller let specialist windows reuse consent checks. The cost was a Chromium runtime and a hidden Tk window. The classic launcher still worked without Node or Electron.

The sandboxed renderer loaded bundled assets from an allowlist and used a narrow preload interface without direct Node or network access. The host resolved short-lived lesson selections locally. A speech decision required the current proposal to become visible in a focused room or the classic review. This avoided a new HTTP listener or browser registration.

## 16. Let the discussion model select app documentation

**29 December 2026.** A spoken question about when speech starts included an incidental reference to chat. The local reader answered about memory. For open-ended questions about Luna, the [guide lookup](../brain/guide_lookup.py) gives the configured model a short index and validates the returned section identifiers. A second call receives only the question, the selected reference material and relevant session settings. This adds latency and can consume two requests. It keeps reference material out of ordinary lessons and gives the model no filesystem or action permissions.

Explicit local searches and live status controls remain available without inference. The initial distinction between app questions and ordinary discussion still depends on phrasing. Revisit that boundary with examples of missed questions and false matches in actual lessons.

## 17. Recognise editable wake phrases locally

**29 December 2026.** The installed openWakeWord model recognises “Hey Jarvis”. Renaming a label cannot change what it detects. Keep that detector for the default. For editable phrases, compare a short, complete utterance with the saved phrase using the microphone's local recogniser. This lets a learner change the phrase immediately without collecting training examples. The comparison costs more CPU and adds a pause before the cue. Revisit dedicated wake models if headset trials show frequent misses, false starts or excessive idle load.

**Athena comparison · 29 December 2026.** Keep exact local recognition for live custom phrases. A [synthetic trial](research/athena-wake.md) recovered some missed calls with a whole-utterance acoustic classifier. It also exposed false wakes on similar names. Allow an explicit offline comparison only. Reconsider live use after independent speech and room trials show a useful gain without added false activations.

## 18. Use Electron for the Windows interface

**29 December 2026.** [Decision 15](#15-share-the-windows-teaching-session-across-two-views) kept a second interface for settings, lesson history and approvals. Switching windows complicated focus checks and clearing pending work. Even controller tests depended on a window system. Keep one [Electron room](LIVE.md#athena-study-room) for those controls and run Python without widgets. This preserves the existing service and consent boundaries. The separate model shortcut opens the same picker with a settings-only host so an unavailable provider cannot prevent changing the default.

The desktop now requires Electron. Missing assets lead to setup instructions. Study Along and MCP remain independent. Keep renderer access limited to bundled assets and explicit commands. Require a current, visible review in the focused room before accepting a spoken decision. Exercise the controller headlessly and run [renderer checks offscreen](SIMULATION.md#hidden-desktop-checks) without taking desktop focus. A hidden test cannot establish that a real user saw or approved a prompt.

## Optional Vulkan microphone transcription

**29 December 2026.** Keep Automatic as the default. In the [synthetic comparison](VOICE-TRIALS.md#whisper-large-v3-turbo), Turbo with learner-supplied vocabulary handled several technical terms better. The extra download, GPU memory and startup check warrant a separate choice. Isolate the pinned whisper.cpp library in a hidden worker so native failures can end listening without closing the room. Keep one context per listening session and release it on stop. This trades startup time for predictable GPU release.

## Maintaining the record

When a choice changes, add the reason, alternatives considered, evidence and consequences. Mark the earlier entry as superseded and link to its replacement. Keep experimental results and open checks in [status](STATUS.md). Record a proposal as tentative until it has actually been adopted.
