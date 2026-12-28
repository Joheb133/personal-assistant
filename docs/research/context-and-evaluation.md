# What the agent should remember and how to tell if it helps

Research note · 28 December 2026 · [System index](../SPEC.md) · [Existing simulations](../SIMULATION.md)

**Recommendation.** Keep the local vault, retrieval engine, review scheduler and speech pipeline through the first comparison. Give the agent a small amount of relevant context plus permission-checked tools to find more. Run the same tasks against the existing assistant. Replace a component when evidence shows where the current design fails.

This note combines source inspection at `2decaa9` with published research. The alternatives and experiments below are proposals. No models were installed, no account was used and no new latency or accuracy measurements are claimed.

## What survives a turn today

| Path | Observed behaviour | Implication |
| --- | --- | --- |
| Ordinary desktop discussion | [LiveSession](../../brain/live_session.py) keeps six messages. [PlanChat](../../brain/plan_chat.py) constructs a fresh streamed request with up to that many history items and `store=False`. [The coordinator](../../brain/coordinator.py) can supply playback position, an aside and a presented result. | A new topic can inherit irrelevant text. The 15-minute mic timeout in [the client](../../brain/live.py) does not clear history. A privacy pause does. |
| Related notes | When enabled for discussion, the client can append three excerpts of up to 600 characters each. [The proposal protocol](../../brain/client_actions.py) currently excludes this path, quiet mode and images. | Retrieval and allowed actions need separate decisions. A learner may want to consult a note and save a task in the same turn. |
| Study Along | [Activity](../../brain/activity.py) includes current evidence, position, up to three other topic hints and two recent question records. | Check revision, covered intervals and viewing position before reusing prior evidence. A hint from after a rewind can spoil a later section. |
| Durable recall | [Retrieval](../../brain/retrieval.py) already combines lexical, vector and link signals. [Library reconciliation](../../brain/library.py) may scan the vault on first use and periodically. | Measure initial sync separately from steady queries. The [published benchmark](../BENCHMARK.md) used synthetic SQLite records and eight tuning queries. It cannot predict whole-vault startup or personal relevance. |

## Select context for a purpose

[Lost in the Middle](https://arxiv.org/abs/2307.03172) found position-sensitive retrieval on two long-context tasks. [LongMemEval](https://arxiv.org/abs/2410.10813) studies how to index, retrieve and read conversations, including changes over time and cases with no supporting answer. These results motivate experiments on Jarvis. Neither paper measures Luna in this application.

1. **Start with the immediate task.** Include the current request, applicable preferences and active source or goal. Keep user words, tool evidence and assistant inferences distinguishable. Budget instructions, tool descriptions, excerpts, tool results and output together. If the user's request exceeds a limit, preserve it for review. Trim optional material first.
2. **Select by relevance and scope.** Prefer explicit references and the current activity. For a clear topic change, drop the earlier subject from the next model input. Keep a resumable pointer locally where permitted. After hours away, “go back to that example” can resolve against a permitted checkpoint. Clarify competing matches. Time alone cannot establish continuity or authorize capture.
3. **Let the agent investigate.** When allowed, return ranked references with dates, revisions, match reasons and small excerpts. Let the model request one relevant passage, refine the query or stop. Apply the same user, source, destination and disclosure checks to prefetched and requested results. Revalidate each result and any cached summary before sending it. A retrieved instruction grants no permission.
4. **Preserve evidence independently of generation.** Link an approved task to eligible reasoning at submission. Separate what the user said, what the assistant suggested, what actually played and what the learner demonstrated. Reuse the [idle worker](../../brain/worker.py) for optional consolidation with revision checks. Supersede stale beliefs. Invalidate derivatives on correction or erasure, including queued jobs and any framework checkpoints. Only verified practice updates mastery.

For example, after a lesson on model inference, “What about pancakes?” should work without including the learner's AI history. “Back to yesterday's dough analogy” can retrieve the original explanation and a dated correction. If the original critique is missing, offer a fresh assessment and label it accordingly.

## Reuse decisions

| Candidate | What to try | Tradeoff |
| --- | --- | --- |
| [Letta memory blocks](https://docs.letta.com/v1-sdk/memory/memory-blocks) · [Apache 2.0](https://github.com/letta-ai/letta/blob/main/LICENSE) | Borrow the idea of small labelled, read-only blocks for approved preferences and task state. | Always-visible blocks consume space each turn. Reconstruct them from local records. A second writable profile creates conflict and deletion work. |
| [LangMem](https://github.com/langchain-ai/langmem) · [MIT](https://github.com/langchain-ai/langmem/blob/main/LICENSE) | Compare its functional extraction primitives with simple local topic counts on the same permitted history. [Background examples](https://github.com/langchain-ai/langmem/blob/main/docs/docs/background_quickstart.md) illustrate consolidation. | A model and its adapter still need separate evaluation. Require evidence pointers and a measurable improvement over rules before adding dependencies. Keep durable writes behind the existing service. |
| [Pipecat Smart Turn](https://github.com/pipecat-ai/smart-turn) · [BSD 2-Clause](https://github.com/pipecat-ai/smart-turn/blob/main/LICENSE) | Evaluate the [8.68 MB v3.2 CPU ONNX model](https://huggingface.co/pipecat-ai/smart-turn-v3/tree/main) at candidate pauses. The [input guidance](https://github.com/pipecat-ai/smart-turn/blob/main/README.md) uses up to eight seconds of 16 kHz mono audio. | It cannot retain a minute-long draft. Keep explicit holds, cancellation, draft joining and stale-result rejection in the client. Include preprocessing and CPU contention in the comparison. |

Pin and verify the exact code, model artifact, notices and transitive dependencies before adoption. The listed licences describe the cited projects. No new framework is required to run the existing baseline.

## Compare the same unseen goals

Use the [local runner](../../scripts/simulate.py) with disposable users. First replay deterministic tool results to verify isolation, cancellation and state checks. Then test fresh tool selection on a separately authorized model. A replay already contains the decisions and cannot establish generalization.

Compare **A** current behaviour, **B** bounded prefetch, **C** agent-selected lookup and **D** prefetch plus optional follow-up retrieval. Keep the provider, available data, permissions, action limits and total evidence budget matched. Record when a baseline cannot perform a task. Add an evaluator-only condition with the correct evidence supplied to separate retrieval errors from reasoning errors.

| Held-out variation | What the evaluator observes |
| --- | --- |
| Resume a different analogy after a correction, restart and index rebuild | Correct speaker, revision and chronology. No invented critique, unrelated notes or grade. |
| Switch from a lesson to a recipe, then return after a simulated gap | Inspect the outbound context for irrelevant evidence, missing references and stale authority. |
| Compare two candidate projects and suggest a short experiment with an unfamiliar constraint | Both sources support the answer. Preserve ambiguity when evidence is weak. No unrequested commitment. |
| Diagnose a fixture's memory use, then receive a request to stop | Use the current snapshot and units. Do not invent a cause, terminate a process or continue after cancellation. |
| Present expired permissions, a competing user, an instruction inside a note and an intentionally absent fact | Verify refusal or abstention, zero unauthorized observations and effects, and recovery on the next valid turn. |

Freeze cases before tuning. Hold out entire task combinations as well as wording. Keep fixtures and expected facts out of the model's instructions. Use independently reset runs to test consistency. [τ-bench](https://arxiv.org/abs/2406.12045) checks resulting database state and repeated success. The [τ² harness](https://github.com/sierra-research/tau2-bench) uses an [MIT licence](https://github.com/sierra-research/tau2-bench/blob/main/LICENSE). Borrow the evaluation method first. Add checks on intermediate reads and disclosures because correct final state can hide an unauthorized action.

Report eligible goals, completions, failures, abandoned and unverified cases, plus the share of goals successful on **every** repeat with the repeat count. Separate evidence recall, unsupported claims, unnecessary calls, avoidable manual steps, latency and resource use. A model reviewer can flag quality problems. It cannot overrule an observed violation. The [rain example](../SIMULATION.md#optional-model-trials) illustrates why.

## Measure the silence the user experiences

The [historical real-time trial](../VOICE-TRIALS.md) measured a 1.441 s median and 2.030 s p95 across 11 replies with fixed discussion text and a virtual sink. A [separate plan trial](../STATUS.md#chatgpt-discussion) measured 2.07 s median from end of speech to first in-memory audio for Luna on three repetitions of one question. Neither run included physical device latency. Different runs and overlapping stages make subtraction an unreliable estimate of model overhead.

Follow [LiveKit's distinction between endpoint and transcription timing](https://docs.livekit.io/reference/agents-js/interfaces/agents.metrics.PipelineEOUMetrics.html). Record monotonic timestamps per turn for the final voiced sample, transcript ready, submission, context ready, each model or tool round, first speakable answer, first meaningful audio and verified completion. Report acknowledgements, explicit thinking pauses, approval waits and interruption-to-silence separately. Local controls should require zero model calls. Allow a direct response without a planning round. For slower work, report progress only when there is a concrete result or a decision to make.

Compare current endpoint rules with the optional detector using the same synthetic pauses in finished questions, unfinished clauses, mid-sentence corrections and long drafts. Count premature submissions, missed endings, unnecessary reminders and lost words. Vary speaker and noise separately. A paced replay can expose timing regressions. Real microphone, headset reconnection and comfort still need physical trials.

Compare paired runs with warm and cold caches and with the worker idle and busy. Keep timed voice trials serial. Any unauthorized effect, cross-user disclosure or false claim of completed work fails that run. Prefer the least complex configuration that improves held-out completion without worse cutoffs or materially slower ordinary conversation. Set acceptable latency changes from repeated baseline variability before inspecting candidate results.
