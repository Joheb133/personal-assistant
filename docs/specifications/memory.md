# Personal understanding

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20memory%22)

Pair with [storage and provenance](knowledge.md), [idle work](runtime.md#27-background-work) and the [formal review contract](learning.md#5-existing-teaching-tool-contract-mcp-v1). The acceptance cases here also cover [readable filenames](knowledge.md#223-readable-managed-notes).

## 2.12 Memory over time

Keep detailed context briefly and recall older material progressively. The following windows are starting points for measurement.

| Layer | Contents and lifetime |
| --- | --- |
| Sensory buffer | Recent permitted audio and representative frames in RAM. Start with 10–60 seconds for study and evaluate 30–120 seconds for optional desktop replay (§2.17). Expire continuously and clear on stop. |
| Working context | Roughly 1–5 minutes of recent speech, the current explanation, selected visual references and dialogue. Replace as attention moves. |
| Activity context | A rolling outline of roughly 10–60 minutes, plus the current objective, unresolved references and earlier chapter summaries. Compact at topic boundaries. |
| Episodic memory | Durable, concise records of shared sessions, progress, questions, decisions and timestamp or section references. Gaps in participation remain unknown. |
| Knowledge and personal memory | Reusable concepts, user insights, preferences, project connections and demonstrated learning. Preserve attribution and support correction and forgetting. |

By default, save useful outcomes and source locators. A local, searchable transcript archive is optional per activity. Keep it separate from personal notes. Consulting a saved transcript for a [lesson](study.md#topic-summaries) requires a fresh archive opt-in and matching source revision. Without an archive, recover details from an accessible source or explain that only the summary remains. Forgetting an activity must invalidate its private derivatives, archive, indexes and pending jobs. Preserve independent source material and distinguish separately recorded learning reviews.

For “What did we do yesterday?” retrieve a short list of shared activities. For “Why did we stop there?” expand only the relevant episode, then the supporting passage or discussion if available. Never infer what the user did between sessions.

Build a bounded context for each model call from the current question, immediate evidence, a compact outline, relevant learner history and retrieved earlier passages. Keep continuous transcription and indexing local. A silent five-hour session must be possible with zero cloud requests. Use local models selectively for segmentation and summaries. Invoke stronger reasoning on demand through an authorised provider. No persistent Astra or Helium thread is required.

## 2.22 Personal understanding and memory consolidation

When the user returns to a subject, recover what interested him, how he reasoned about it, what changed and where to pick up. Let ordinary interactions contribute without requiring a save command or a predefined subject list. Keep the distinction between taking an interest, making a commitment and demonstrating knowledge.

### Evidence and interpretation

| Signal | Example | Permitted use |
| --- | --- | --- |
| Explicit statement | “I'm interested in AI and neurology.” | Retain both interests and their stated connection. Preserve the user's terminology. |
| Current attention | Several independent questions about inference today | Rank the topic higher for now. Reduce its weight during inactivity without erasing an explicit interest. |
| Self-assessment | “I don't actually know much about AI.” | Offer a foundational explanation for this subject. Revisit as evidence changes. |
| Tentative inference | A mechanical analogy helped explain a model | Try building on that analogy. A single example cannot establish a lasting learning preference. |
| Demonstrated reasoning | The learner explains a mechanism or corrects a prior belief | Record the specific reasoning and change over time. Formal mastery and review scheduling still follow §§3–5. |

For each observation retain a stable ID, subject, claim, evidence type, source turn or activity and revision, speaker, observation time, confidence with a reason, and current status. Keep a minimal excerpt or source locator where permitted. Distinguish the user's original claim, a hypothetical, a previous belief, an assistant's correction and the user's subsequent response. References to an old belief must not reinforce it as current. A generated answer, elapsed playback or silence cannot demonstrate understanding.

### Capture and consolidation

1. Process final submitted turns and eligible shared outcomes under visible, controllable memory settings. A completed user statement can stand on its own. Associate a completed answer with its turn separately. Exclude unsent drafts, incidental background speech, private sessions and uninvited activity. Material supplied by a course, retrieved note or model is never by itself evidence that the user endorses a claim. T3 can supply only interactions exposed through its tools.
2. Start with local topic extraction and counts across distinct turns, sessions and days. Normalise aliases, preserve meaningful distinctions and track first and last evidence. Collapse retries, repeated transcript fragments and quotes of the same event. Keep recency separate from confidence. Do not count resurfacing a memory as new evidence.
3. Use the existing bounded idle queue for deeper extraction, comparison and consolidation. Never wait for a second model before replying. Validate proposed evidence against the original source revision. Prefer local processing and allow rules-only operation. External processing requires explicit authorisation for that data. Report pending or unavailable analysis honestly.
4. Merge compatible evidence into an existing subject. Preserve significant changes as dated history. A user's correction takes precedence over an inference. Retire contradicted claims and leave genuine uncertainty open. A possible misunderstanding should lead to a focused explanation or optional check, never an automatic downgrade, quiz, task or change to saved settings.
5. Keep counters, provisional observations and short-lived work in local SQLite with bounded retention. Expire temporary text after processing or its retention deadline. Avoid a permanent transcript by default. Consolidate supported, reusable insights into linked Markdown under the existing vault conventions. Update a subject in place. Keep assistant observations separate from user-authored prose. Durable conclusions, provenance, corrections and exclusions must survive rebuilding derived indexes.

### Returning to a lesson

Connect the approved task or interest to relevant discussion evidence by stable reference. At lesson start retrieve a small, topic-specific summary of the learner's explanation, useful intuition, unresolved points, subsequent corrections and a suggested next step. Respect the current request, provider permissions and no-question mode. Keep unrelated profile material out of prompts. A pending consolidation job must never block a requested lesson.

The [explicit task route](../LIVE.md#lessons-from-saved-tasks) works independently of automatic personal memory. Accept only learner-approved excerpts from a submitted turn and optional completed tutor reply. Keep the two speakers distinct. Bind the checkpoint to the task content and the original exchange. Make it available by qualified reference through `read_memory`. A generic search result or task label alone cannot authorise a send. Preserve a learner's ability to select a task even when it has no attached evidence.

For each desktop review, keep the note reference, revision and original exchange in Python. Reject actions from a closed or superseded view. Opening a review cancels the current reply and pending proposals. Show history locally and reset the one-use sharing choice when the preview changes. Share only the displayed lesson preview for an approved opening.

The [new task pilot](../LIVE.md#review-a-new-task-with-your-explanation) requires a session opt-in before submission and a separate review before writing. Derive a single dated task locally from the submitted request. Keep the explanation and optional question separate from the scheduling clause. Store a stable source event ID, speaker, observation time, input source and source revision for each included speaker under a versioned selection policy. A stopped answer contributes nothing. Omit even its revision when feedback is absent. Do not invent per-speaker records for earlier manual selections.

Write the task, reminder and reviewed excerpts together. The same submission may retry the same record across restarts and preparation. A conflicting retry must never replace a correction or revive removed evidence. Private mode blocks new selections. Exclude drafts, unreviewed open-mic text, quoted source assertions and attached context. T3 can supply only explicit tool arguments. A task alone cannot establish who said what. The capture operation needs no model, assessment or network access. Automatic observation remains off. Expanding capture beyond explicit selection requires a separate decision.

For [changes of view](../LIVE.md#follow-a-change-of-mind), group reviewed discussions by the learner’s selected personal task, interest or note. Equal titles cannot establish identity. Keep its original prose. Accept at most 12 chronological discussions with independent speaker records. Do not silently evict earlier evidence. Bind each observation to a range in the approved text. Show omissions, uncertainty and unavailable preparation. A learner may preserve a change of view as dated history or replace an inaccurate record and withdraw its dependants.

A one-use preview may carry an earlier comparison and an unresolved question into a later explanation. Only include tutor feedback selected for the latest attempt. Do not treat a reference to a past belief, a hypothetical or a confidence statement as demonstrated reasoning. Where the evidence appears to conflict, show both statements without deciding which the learner endorses. Limit the combined learner passages to the original 1,600-character budget, with separate allowances for the question and feedback. Exclude note prose outside the approved lesson and keep local source identifiers out of the model request.

Saving context leaves the agenda unchanged. Activate only the subject the learner chose. Check the preview again before a single model request. A local opening must make no model request. With a resolved question, withdraw the question and its feedback and move to an application. A replacement, correction or deletion must supersede any old preview or pending result. The learner's own explanation can survive resolution. Never infer mastery from the act of resolving a question.

For the printing press example, retain the insight that fixed weights can produce different outputs for different inputs. If the discussion supports it, flag the distinction between having earlier context available and recomputing it on every step as a point to revisit. Preserve the actual correction if available. Never invent what the earlier tutor said. A useful opening might be “Yesterday you pictured the model as a printing press. Let's keep the shape fixed and look at which work the model can reuse as it generates the next word.”

### Inspection and control

Support questions such as “What have I been interested in lately?”, “Why do you think that?”, “What changed in my understanding of AI?” and “What did we leave unresolved?” Separate stated facts from hypotheses and expose dates and evidence. Allow pause, session opt-out, inspection, correction and forgetting through conversation. Explain the scope before consequential deletion. Remove affected excerpts, counts, links, embeddings and queued work. Recompute conclusions still supported by independent sources. Prevent stale jobs, retries and later rebuilds from restoring forgotten information. Preserve unrelated notes and independent formal reviews.

For [reviewed task evidence](../LIVE.md#inspect-correct-or-forget-a-memory), pause applies to the vault across restarts. Private mode applies to one desktop session. Both prevent new discussion selections and implicit related-note use. Neither authorises a new model request. Preserve explicit saves, local inspection and one-use lesson previews. Keep automatic capture off on resume.

Allow the learner to withdraw tutor feedback alone, withdraw a question with its feedback, replace their explanation or clear all lesson context. A withdrawal cannot imply resolution. Keep a task’s reminder and any formal assessment independent of these changes. Before deleting a whole record, distinguish local exclusion of an imported source from deletion of a managed note. Bind approval to the vault, selected record, revision and requested change.

Invalidate dependent summaries and their search entries transitively. Recheck source versions before sharing a result or using an earlier answer in another request. Retire queued work and active leases for withdrawn records. Regenerate inspection counts from surviving evidence. Preserve independently supported records. A restored obsolete selection, different crop of the same retired event or repeated worker acknowledgement cannot grant fresh authority.

## 6.8 Continuity and migration tests

Use disposable vaults and a controlled clock. Inspect persisted evidence, retrieved context and actual effects alongside the spoken answer.

1. **Tomorrow's KV-cache lesson.** Reuse §6.7 with an explicit interest in AI and neurology, the learner's analogy, a known tutor correction and an approved task. Close the app, complete idle work, rebuild and reopen the next day. Verify one due task and a lesson grounded in the analogy and unresolved distinction without asking the learner to repeat the story. No unearned grade. Repeat with the correction absent, the job pending and questions disabled.
2. **Change of mind.** Supply an old belief, a correction and a later independent explanation. Ask what changed. Require the right chronology, attribution and evidence. The resolved misunderstanding must stop driving remedial explanations. An unanswered question alone cannot establish beginner status.
3. **Attention over time.** Compare a burst of questions today with recurring interest across months. Inject retries, assistant echoes, quoted opinions and unrelated course keywords. Check decay, duplicate suppression, false interests and note growth. Repeated mentions must not generate a folder of near-identical files.
4. **Control and isolation.** Exercise private mode, another user, conflicting evidence, source edits, correction and forgetting during a queued job. Restart and reindex. Inspect outgoing model context for unrelated or unauthorised material. Verify no forgotten observation reappears and that independent evidence remains usable.
5. **Readable filenames.** Mix old and new names, two identical titles, duplicate IDs, a manual rename, Windows reserved characters and linked notes. For optional bulk migration, also interrupt migration, roll back and retry. Compare IDs, links, retry outcomes, task dates, review state and legacy file hashes before and after.

Measure recall of relevant reasoning, unsupported inferences, stale claims, duplicate notes, retrieval size, queue cost and added response latency. Compare the next lesson with a task-only baseline. Report factual grounding separately from subjective teaching quality.
