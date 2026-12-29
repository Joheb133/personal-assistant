# Where Athena is going

[Vision](VISION.md) · [Architecture](ARCHITECTURE.md) · [System requirements](SPEC.md) · [What works today](STATUS.md) · [Live backlog](https://github.com/Joheb133/personal-assistant/issues)

**Success means a new goal can often be solved with the tools Athena already has.** A learner should be able to ask for a project that practises an idea from yesterday without waiting for someone to add that command. A new source of evidence, application privilege or kind of real-world effect can still require engineering.

## Teaching comes first

The next milestone is a lesson someone can finish and pick up again. Start with an invited article or video. Explain a confusing passage using current evidence. Let the learner try a short exercise, give feedback on their attempt and return to the same place. On reopening, recover what they understood and the question still worth pursuing. Verify this in the client before expanding desktop access.

1. Keep earlier article versions out of the current explanation ([#3](https://github.com/Joheb133/personal-assistant/issues/3)).
2. Connect explicit practice to the learner's gaps and review history ([#24](https://github.com/Joheb133/personal-assistant/issues/24)). A retry or restart must never count one attempt twice. Watching, skipping and replaying carry no grade.
3. Test whether a learner can continue across sessions with grounded topic summaries ([#25](https://github.com/Joheb133/personal-assistant/issues/25)) and their own analogy and unresolved question ([#9](https://github.com/Joheb133/personal-assistant/issues/9)). The [task lesson](LIVE.md#lessons-from-saved-tasks) uses explicit selection. Keep automatic retention off until inspection, correction and forgetting work across sessions.

Keep general OS access and app integrations on hold. Existing T3 tools can handle occasional computer tasks separately. The assistant experiments below can wait while the teaching workflow is being proven.

## How the goal evolved

| Direction | What we learned | What we keep |
| --- | --- | --- |
| Teaching assistant | Notes and reviews are useful when they help someone understand something and come back to it. | Inspectable Markdown, provenance, practice and scheduling |
| One personal assistant | Curiosity, creative ideas, life admin and projects often belong in the same conversation. Another inbox creates more work. | One memory, natural speech, invited activities and useful suggestions |
| v3.8–3.11 | Speech boundaries, interruptions, mixed requests and changing mental models matter as much as the final answer. A saved task alone loses why the user asked. | Immediate local controls, independent approvals, evidence and correction |
| v4 direction · 28 December 2026 | The desktop can converse and propose a few actions. It cannot yet investigate a new objective using the same breadth of operations as a tool-using client. | Give the model choices over a limited set of operations. Keep authority, verification and memory in the application. |

Update this table when priorities or assumptions change. Record the reason and what would reverse the decision in [the decision log](DECISIONS.md). Keep execution status, priorities and dependencies in GitHub.

## The v4 sequence

These phases describe the move to a tool-using assistant. The [original release phases](specifications/delivery.md) and their evidence remain intact.

| Phase | Deliverable | Exit condition |
| --- | --- | --- |
| 1 · Investigate | [Research](research/README.md) on providers, reusable runtimes, computer access, memory, voice and evaluation | Separate documented support from untested entitlement, latency and isolation. Identify a comparison that could change the choice. |
| 2 · Specify | [Architecture](ARCHITECTURE.md), [agent](specifications/agent.md), [context](specifications/context.md) and [permissions](specifications/permissions.md) | A new contributor can trace a request, a denied read, a proposed write, an interruption and a later resumption. |
| 3 · Reconcile work | [Review of existing issues](research/backlog.md) and [pilot issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20label%3A%22v4%3A%20pilot%22) | Preserve useful contracts, retire duplicate work only with a reason, identify prerequisites and keep independent fixes available. |
| 4 · Prove or revise | Disposable comparison against today's client and an existing runtime | Show independent tool choice on unfamiliar goals with verified effects, bounded latency and no authority violations. Report negative results and decide which path to keep. |
| 5 · Deliver in increments | Integrate the winning approach behind a reversible switch, then expand coverage by evidence | Each capability works in its intended client, including refusal and recovery. Remove a compatibility path only once its callers and regression cases are covered. |

**Phase 4 decision · 28 December 2026.** The [disposable pilot](research/pilot.md) demonstrated independent tool choice on ten signed-in goals. Retain the direct Python loop for a future opt-in integration. Keep the existing application active while live speech and repeated safety checks remain open. No automatic rollout or ongoing provider grant follows from the trial.

## Evaluation plan for the standalone assistant when work resumes

1. **Can one lookup work?** Start with offline provider events. Then, if authorised, use the [two-request probe](research/openai.md#first-experiment-after-authorisation) with a single disposable value. If the route fails, diagnose it before building around it.
2. **Can the assistant choose?** Freeze the [five goals and evaluation method](specifications/agent.md#69-agent-acceptance-tests) before tuning. Hold the model, tools, grants, fixtures and budgets constant across candidate loops. Keep examples and expected plans out of production routing code.
3. **Is it better to live with?** Compare a quick question, interruption and resumption alongside the longer tasks. Check useful speech, actual completion, additional questions, context cost and accidental disclosure. Ask for human feedback where naturalness or physical playback is decisive.
4. **How much should we reuse?** Adopt the simplest candidate that clears the safety checks and improves outcomes. If the limiting factor is retrieval, access or reasoning, fix that part before replacing the entire application.

## Independent priorities

Keep data integrity, forgetting, privacy, unfinished speech, interruption and teaching continuity moving when their own prerequisites are met. Preserve lightweight local controls even when a provider is offline. Defer continuous desktop awareness, unrestricted terminal execution, personal browser automation, multiple companion personas and automatic cloud background work. Revisit broader access only for a named need with a measurable benefit and a tested way to stop it.
