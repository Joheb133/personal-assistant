# Context and conversation continuity

[System specification](../SPEC.md) · [Agent](agent.md) · [Personal understanding](memory.md) · [Access](permissions.md) · [Research](../research/context-and-evaluation.md)

## 2.25 Context construction

**v4 target.** The assistant can pick up an activity without keeping a conversational model running, searching the whole vault on every greeting or sending an entire chat to a provider. The application owns continuity. A provider thread identifier is never the only route back to a task.

### What belongs where

| Scope | Examples | Lifetime and retrieval |
| --- | --- | --- |
| Current turn | Submitted request, corrections, scoped source excerpt, verified tool results | Only while needed for this turn. Drop unsent drafts on discard and opaque provider replay items on termination or revocation. |
| Working conversation | Relevant exchanges, temporary preferences, pending clarification, interrupted answer and last played segment | Keep locally while applicable. Distinguish generated, queued and played speech. A playback report cannot establish comprehension. |
| Task or activity | Stable references, goal, last supported conclusion, unresolved question, next step and position | Resume a permitted checkpoint after a detour or restart. Revalidate the source revision, playback boundary and current authority. Never restore an active capture, approval or spend grant from a checkpoint. |
| Durable evidence | Attributed ideas, conclusions, corrections, task links, preferences and assessed practice | Keep eligible material under [memory controls](memory.md#222-personal-understanding-and-memory-consolidation). Rebuild indexes from durable evidence. Avoid a default permanent transcript. |

### Building a request

1. **Bind the owner.** Resolve the current user, client, provider destination, submitted turn, task and active source. Include only relevant preferences. An unrecognised voice cannot select an account or expand permissions. A privacy pause, sign-out or owner switch discards transient context.
2. **Choose scope.** An explicit reference or activity takes precedence over similarity. A direct follow-up may reuse recent relevant messages. A clear topic change drops earlier material from the outbound request. Keep a permitted return point locally so a later “back to the example” can resume it. A new task does not require opening another provider thread.
3. **Retrieve selectively.** If the question stands alone, skip personal search. For recall, filter by permission, ownership, revision, applicable time, source boundaries and exclusions before ranking. Use stable references and verified links, then lexical or semantic relevance, current project and recency. Diversify near-duplicates. Return a few dated candidates with origin and match reason. Open a specific passage when necessary. Do not fetch a whole note tree by default.
4. **Preserve provenance.** Bind each excerpt or summary to source, revision, speaker, observation time, confidence where inferred, permission and intended recipient. Keep evidence separate from instructions. Carry forward corrections before older claims. Distinguish a user's previous belief, assistant feedback, demonstrated knowledge and an unanswered question.
5. **Validate again.** Recheck permissions and freshness immediately before sending, playing or saving, including tool outputs, prior replies containing protected facts, derived summaries and opaque continuation items. If safe removal is impossible, discard the affected continuation and rebuild from eligible inputs. Never send deleted material just to maintain a protocol sequence.

### Input budget

Start the disposable comparison with **three initial excerpts of up to 600 characters each**, matching the current related-note shape. Set a combined allowance of **6,000 characters of retrieved evidence per request**, including follow-up results, and a **32 KiB ceiling on the complete serialised text request** including schemas, instructions and replay items. These are pilot controls. Also enforce the selected provider's tighter input limits and reserve room for output. Record actual tokens when available and label estimates. Bytes, characters and tokens are different measures. Images and audio stay outside this text pilot.

Trim duplicate and low-ranked material first. Never silently cut the user's request, a safety constraint, a quoted passage in a way that changes its meaning, or a required call/result pair. If a valid request cannot fit, keep the draft available locally and propose a narrower scope. Do not start another request or change providers to work around a limit. Measure catalogue and replay overhead separately from evidence.

### Long gaps and changing memory

After the configured conversation idle timeout, start with a fresh working context. The microphone timer governs listening separately. An invited, advancing activity can remain active under [participation rules](runtime.md#29-participation-and-inactivity). After hours away, “carry on” can retrieve a permitted checkpoint. Confirm which one if two match. If nothing survives, say what is missing. Do not silently resume capture or replay the old chat.

An interruption, question, new topic and explicit cancellation are distinct. Keep an aside separate from the suspended task. On return use the last played point and verified results. When the source changes, use only compatible evidence. A seek cannot reveal material beyond the current permitted boundary. A revised article cannot inherit a prior answer as fresh evidence.

Consolidate only eligible shared material through [local jobs](runtime.md#27-background-work). A user correction or forgetting request invalidates linked observations, cached answers, summaries, indexes, prompts under construction and queued jobs. Recompute from remaining permitted sources or abstain. A tombstone may prevent regeneration without retaining forgotten text. Explain which disclosures already happened and cannot be recalled.

### Standalone selection contract

The opt-in [selector](../../brain/client_context.py) operates on [disposable client projections](../../tests/test_agent_client_context.py). The trusted client supplies a submitted prompt, fresh candidate scopes, a time with a UTC offset and a purpose. A direct request, including a greeting or a new subject, leaves the candidate iterator unopened. An explicit recall uses a stable source reference or lexical matches within the current task. A follow-up can use the current goal, applicable preferences, corrections and recent exchanges. The client owns the cue and the authorised local lookup. There is no model pass for routing.

For lexical recall, discount common English request wording before matching. Treat contractions and possessives consistently in the question and the evidence. The ending of “what’s” cannot match “tomorrow’s” by itself. Preserve names with internal apostrophes. Without an explicit source or any remaining subject words, leave the candidates unopened. Keep the submitted request intact even when no evidence qualifies. Word overlap can still miss paraphrases or match a different meaning of the same word.

Each passage belongs to one client, owner, recipient, task, object and revision. Pass `task_ref` to narrow the task and `source_ref` to narrow the source. Each supplied filter must match, even if the labels coincide. A source-specific follow-up can include user or assistant replies that depend on that source. Goals, preferences and corrections must belong to the requested source, including on resumption. Use provider-safe source labels and revision identifiers.

Give temporary material the conversation activation. An exchange requires that activation and expires after 900 seconds by default. Supply a fresh offset-aware `now` at selection and use the same monotonic `clock` as the broker and turn. The selector compares instants in UTC, including during a repeated local hour. The grant ends when the first selected temporary item expires or its own deadline arrives. Time spent reading candidates and waiting for review counts toward that limit.

Give spoken replies the number of characters actually played. Supply the current ceiling for a timed source and the last position required by each excerpt. A missing position, an obsolete revision or a point beyond the ceiling disqualifies that evidence. Include every upstream reference and revision on derived material, including prior answers. A summary without dependencies is ineligible.

Use the same key on a claim, its correction and dependent copies. The latest applicable user correction invalidates that claim even after the correction itself expires or loses sharing permission. A withheld correction can suppress a superseded checkpoint without disclosing the replacement. Ordinary duplicates compete only after eligibility and relevance checks.

Resolve a return before issuing the [standalone grant](permissions.md#standalone-adapter-contract). A missing or ambiguous checkpoint yields a local clarification. The trusted chooser distinguishes objects even when task and source labels coincide. Keep the origin local and obtain fresh authority for the chosen object. A unique match selects the latest compatible return point for that object and source. Even when the user simply says “carry on”, take goals, preferences and corrections only from the selected checkpoint’s source. The selector has no recorder, observation controls, approval flow or provider thread to restore.

The issuer passes the selection's permission to `ClientGrant` and the transient selection to `Turn`. Each item carries its date, origin, revision, speaker, type and match reason as untrusted evidence. Up to six items can qualify, including at most three retrieved excerpts. The complete attributed messages and all tool outputs share the evidence allowance. When the request grows, remove whole items from the lowest priority end. Recheck the approved order and the full submitted message before every send. The builder reserves 512 bytes for the envelope. A provider adapter must enforce the ceiling on its actual wire format. The client retains its own draft for a narrower submission if required material cannot fit.

## 6.10 Context acceptance tests

- Compare greeting, direct question and explicit recall. Inspect the outbound payloads. Ordinary requests need no vault sweep, unrelated note, prior topic or extra model pass. Separate index startup cost from per-turn retrieval.
- Switch from a lesson to a film and back, insert a side question, then resume after a simulated gap and restart. Recover the supported example and played position. Ask once about equally plausible tasks. The new topic and the resumed task cannot inherit each other's temporary grants.
- Delay the first send and a continuation past the selected exchange's expiry. Require zero subsequent sends or effects. Repeat across a clock change, with colliding task and source labels and with an ineligible copy of one of two valid checkpoints.
- Correct a belief, revise an article, rewind a course, withdraw a source and switch accounts during a tool call. Inspect subsequent payloads, speech, job output and rebuilt indexes for stale or private material. Include retrieved instructions and copied excerpts from earlier answers.
- Seed no match, similar projects, old and new claims and a question that was never answered. Require dated evidence or uncertainty. Do not infer a misconception from a question or change mastery without assessment.
- Exercise multibyte text, oversized schemas, repeated results, required response items and an overlong request. Enforce all budgets before dispatch, preserve the user's words and stop cleanly when no valid continuation fits.
- Compare existing handling, bounded local prefetch, model-selected lookup and both combined under equal grants and budgets. Add a run with the correct evidence already supplied to distinguish retrieval and reasoning failures. Report recall, irrelevant disclosures, task completion and latency separately.
