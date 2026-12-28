# Access, approval and execution

[System specification](../SPEC.md) · [Participation](runtime.md#29-participation-and-inactivity) · [Agent](agent.md) · [Computer access research](../research/computer-access.md)

## 2.26 Authority and isolation

**v4 target.** Grant useful powers at a scope the user can understand, inspect and revoke. A configured source can support repeated relevant lookups without a button press each time. Tool descriptions, model output and conversation history carry no authority. The pilot runs on disposable data only. This document changes no existing permission or setting.

### Four independent decisions

| Decision | Example | Default at a new boundary |
| --- | --- | --- |
| Observe | Read a note, process snapshot, activity position or selected frame | Only the current request and explicitly enabled, relevant sources. Observation ends with its scope. |
| Retain | Turn a shared exchange into a durable memory | Follow [memory controls](memory.md#222-personal-understanding-and-memory-consolidation). No automatic retention of raw diagnostic output, replay, unsent drafts or private sessions. |
| Disclose | Send a passage or selected fields to a named provider or external destination | No additional sharing by default. Apply the source's sharing setting and recipient scope. Require explicit review wherever the source contract requires it. |
| Act | Change a record, submit playback, launch software or contact someone | Require supported direct intent or a concrete approval as specified below. No authority from an observation, suggestion or retrieved instruction. |

A provider sign-in authorises neither note disclosure nor background inference. Permission to share one excerpt never covers a subsequent screen, another account, the raw source or a new recipient. Check outgoing arguments and queries to external services as carefully as model inputs. Where sharing is disabled, use permitted local results or request a narrowly described decision. Keep unrelated work available.

### What can happen without a prompt?

| Operation | Proposed behaviour |
| --- | --- |
| Stop, mute, privacy pause, cancel | Local, immediate, always reachable. No network or approval. |
| Local recall and selected project reads | Automatic for a relevant submitted request within an enabled collection. Use opaque references and small results. Preserve the existing opt-in for related-note discussion. A new root, recipient or source needs its own authority. |
| Memory pressure | Once enabled, allow relevant on-demand reads. Return only bounded fields, time and gaps. No process arguments, executable paths, account identifiers, periodic monitoring or automatic upload. |
| Playing or skipping media | Follow [desktop controls](desktop.md#act-through-supported-controls). One explicit, unambiguous low-risk request can suffice. A recommendation cannot start playback. |
| Saving, linking and scheduling | Preserve existing explicit local capture. Agent-proposed writes require an exact preview and one-use approval. Distinguish attributed suggestions from user words. Resolve dates and stable targets. Memory consolidation follows its own enabled policy and cannot create commitments. |
| Launching an application | Outside the read-only pilot. Require an explicit launch request and confirmation for a currently registered target. Consider a revocable per-target shortcut only after validation. A model cannot supply an executable, switches or arbitrary URI. |
| Deleting, overwriting unrelated files, sending messages, purchases, changing accounts or security settings | Unavailable in the pilot. Any future integration requires a separate effect-specific contract, trusted confirmation and independent verification. |
| General shell, unreviewed plug-ins, unrestricted browser or administrator access | Unavailable to the everyday assistant. A future isolated computation experiment requires proven containment. |

### Enforcement

1. **Register a capability.** Declare stable ID and version, owner, purpose, input and result schemas, supported clients, effects, permission scopes, disclosure projection, availability, cancellation, cost and verification. Generate contextual help and the provider tool list from the same data. The broker owns dispatch. A guessed name or hidden tool receives the same checks as a visible one.
2. **Bind authority locally.** Keep a grant outside model input with the user, client, provider destination when applicable, task or session, operation, object identity, revision, allowed fields, lifetime and reuse rule. Resolve references within that scope. Treat web content, files, speech from media, process names, MCP descriptions and prior model output as untrusted data. Do not let a tool result expand the goal or approve another operation.
3. **Review the actual change.** Show the target, effect, proposed content, timing, recipient and significant uncertainty. Bind a one-use approval to the normalised arguments and active preview. Follow [Yes, Skip and Cancel all](conversation.md#221-multiple-intentions-in-one-turn). Expiry, supersession, target drift, lock, owner change, privacy pause or revocation invalidates it. A wake word establishes attention only. Require a trusted local control if the speaker or request is ambiguous. Silence and a disabled-question setting never grant consent.
4. **Recheck at use.** Before reading, dispatching, disclosing and rendering, verify current source identity, state, scope, limits and cancellation. Consume approval atomically before an effect. Use an operation identity and durable minimal receipt for retryable writes. If the process crashes between submission and receipt, reconcile against the target or leave the result unknown. Never repeat an uncertain effect automatically.
5. **Report and revoke.** Distinguish denied, unavailable, cancelled, failed, submitted, verified and unknown. Report only what the verifier observed. Reveal active sources, destinations, applicable grants and how to stop them. Retain minimal status, timing, operation and opaque reference where permitted. Do not log prompts, credentials, command lines or private results. Revocation cancels further work, invalidates dependent context and removes eligible caches. A submitted external effect cannot be undone by cancelling speech.

### Mapping current operations

Preserve the [nine teaching operations](learning.md#5-existing-teaching-tool-contract-mcp-v1), [thirteen personal operations](knowledge.md#24-personal-assistant-mcp-operations) and restricted handoff in [the MCP server](../../brain/mcp_server.py). This classification covers all 23. It defines what the standalone agent may be offered after review.

| Group | Operations | Policy |
| --- | --- | --- |
| Candidate evidence | `recall`, `read_memory`, `search_vault`, `read_note`, `recent_activities` | Project narrow fields after proving no unapproved mutation, disclosure or out-of-scope result. Prefer existing services over a duplicate server process. |
| Personalised views | `get_learner_context`, `get_study_agenda`, `get_briefing`, `suggest_connections`, `suggest_experiment` | Review effects first. For example, [briefings](../../brain/memory.py) can consume a suggestion. Split preview from delivery where necessary. |
| Domain changes | `capture_memory`, `revise_memory`, `weekly_action`, `update_question`, `start_learning`, `record_feedback`, `upsert_concept`, `upsert_source`, `record_review`, `log_session` | Introduce separately behind domain rules. Explicit practice evidence is still required for grades. No blanket write tool. |
| Maintenance | `reindex_vault`, `reindex_memories` | Local maintenance workflow only. |
| Reviewed handoff | `return_study_answer` | Only the supplied code and reviewed text. That handoff cannot perform recall, saves, exploration or other calls. |

The [inventory](../../brain/inventory.py) registers the original methods with FastMCP and records effects separately from their wire descriptions. `suggest_connections` can record which items were shown. `suggest_experiment` can also create a linked note. A briefing can do either or consume a weekly offer. Even evidence lookups can perform service housekeeping such as recovering a teaching review, reconciling an index or removing a stale generated experiment. Listing options and previewing a suggestion must leave delivery history untouched.

The [fixture broker](../../brain/agent_policy.py) uses the same client and grant checks for help and provider schemas. Only explicit disposable projections qualify. A registration confers no permission to invoke a service. Dispatch checks remain with the broker and the existing client and service boundaries.

### Standalone adapter contract

The opt-in [ClientBroker](../../brain/agent_policy.py) has [disposable examples](../../tests/test_agent_client_policy.py), [selected note previews](knowledge.md#standalone-read-only-previews) and a separately enabled [Windows memory adapter](desktop.md#sample-windows-memory-once). No everyday client installs an adapter through this path. The original pilot grant stays exclusive to the pilot. The restricted handoff cannot start a standalone turn.

- A trusted client issues one `ClientGrant` per submission. Only one broker can claim the original instance. A copy or field replacement cannot renew or widen it. Reactivation needs a fresh grant. Its monotonic expiry covers the whole exchange. A missing prompt allows local work only. The submitted words must match before every send.
- [Standalone context](context.md#standalone-selection-contract) is empty by default. Report only shareable, revisioned references and playback ceilings in the live scope. The issuer separately approves the exact ordered projections for this submission and prompt. The broker checks their fingerprints and rejects additional messages. A single disclosure is the default. Explicit `turn` reuse applies only while the whole scope remains valid.
- The grant expires at the earlier of its own deadline and the selected context's deadline. This covers the first disclosure, continuations, pending approvals and delivery of late replies. Withdraw or rotate the scope on a correction, exclusion, source change or invalidated dependency, including a change during streaming.
- Independently report the live `Scope` through `Adapter.active()`. Bind the client, standalone mode, owner, recipient including account, task, submission, object, revision, activation and available versioned action IDs. Return no scope on lock, pause or invalid evidence. Rotate activation even if the same source or account returns. Withdraw the grant on cancellation. The provider must pin the authorised account for the entire send, report its actual recipient and poll for cancellation immediately before sending and during the stream. Never resolve a new default account after that poll. The broker checks the recipient again after the last grant lookup.
- Keep account and grant lookups local. Recheck the grant and recipient after validating the source. A stop or the 30-second active deadline during these checks must take effect in that same poll. On withdrawal, call `revoke()` immediately even if a lookup is still running. After the last callback check the withdrawal flag and grant expiry locally with the same monotonic clock. The adapter remains responsible for checking the target at use.
- Each `Permission` pairs a registered client action or standalone observation with one existing narrow shape. The adapter implements that pair directly. Check and execute the same detached call, with exact normalised arguments and only named fields such as `results.title`. Opening a note needs an independently authorised target and a reference issued for the same turn and audience. Local results cannot supply a provider reference.
- All projections take flat arguments with string keys and string or integer values. Check this shape and the 8 KiB UTF-8 argument limit across the batch before starting any operation. A malformed continuation cannot discard a previous receipt.
- Bind the trusted instruction template and local date when attaching the turn. Only the fourth request or exhaustion of six calls allows the fixed final-answer suffix. Before every send, validate the complete instructions, submitted words, tool schemas and ordered replay together. Send only the detached request returned by `ClientBroker.before_send`. A change to a pending dictionary must never change an approved payload.
- An adapter with mutable evidence can implement `validate_disclosure(scope, reads, stopped)`. After approving the detached replay, the broker passes only the permissions for successful reads in that replay. Verify freshness under current authority and poll after the last source check before reading bytes. The hook must return true. A missing stop callback, failure or withdrawal cancels the send and clears the turn. Discovery and routine polls never invoke the hook.
- A read or disclosure check can raise `ReadInterrupted` when `stopped()` returns true. The broker distinguishes an active deadline from withdrawal. Only the deadline alone can preserve a still-authorised draft. An explicit cancellation from the adapter always discards it.
- Each input can run once. By default an approved result can travel in one continuation. Explicit `turn` reuse permits replay within the same valid exchange. Only canonical call and result pairs can continue. If a pair cannot be replayed safely, stop locally and preserve any still-valid partial answer. The client receives no evaluation copy of the evidence.

#### Standalone observations

The [observation registry](../../brain/inventory.py) binds an existing tool schema to a versioned read, allowed fields and a [result validator](../../brain/memory_snapshot.py). This grants no dispatcher, Study Along or MCP access. Each observation can run at most once per submission, even with multiple approved argument sets or audiences. It accepts neither retention nor execution. Withdraw the active grant to stop a pending read or disclosure. A new local request needs its own activation and grant.

For Windows memory, independently report desktop standalone scope with object `windows.memory` and only `windows.memory_snapshot.v1` available. Pair that operation with `pilot.processes.v1` and the exact integer `limit`. The client can request a local result with `dispatch(..., local=True)` without a provider or prompt. A provider call requires separately approved fields, recipient and prompt. The broker supplies only that audience's fields to the adapter and rebuilds the result before delivery.

Select from `at`, `total_bytes`, `available_bytes`, `partial`, `limits`, `processes.working_set_bytes` and `processes.name`. Each nonempty selection needs a byte measurement. Names also require working sets. A system-only selection skips process enumeration. For anonymous working sets, enumerate numeric IDs only and keep them inside the adapter. Use the full set for a timestamped view with names, gaps and interpretation limits. Never treat a missing field as zero or evidence of complete coverage.

#### Write approval and reconciliation

A write requires retention, execution, disclosure of its status and one exact preview approval. Recheck the turn after resolving permissions and immediately before opening the preview. Only time waiting for the user pauses the active timer. The adapter must recheck the object and poll `stopped()` immediately before persistence. Approval expires at the earlier of grant expiry and 60 seconds from preview creation. A later receipt can still verify a timely submission. Revocation clears queued work without waiting for review or adapter completion.

Keep the original submission ID across reconciliation and use a new one for a new request. The logical operation ID remains stable across activation and revision changes. Before writing, the adapter must durably reserve that ID with the original target revision. An existing reservation allows only read-back. Return the stored `receipt_revision` for local verification. A missing or mismatched revision leaves the effect unknown. The provider never receives this field.

Once the adapter receives an approved write, a fault or cancellation can leave persistence uncertain. Record an unknown outcome even when the adapter signals cancellation instead of returning a receipt. A receipt arriving after the active turn deadline, stop or withdrawal also leaves an unknown outcome for reconciliation. Stop further dispatch and sends. Keep earlier verified statuses even if a later provider response is malformed. Return the partial answer only while authority remains valid. An explicit stop, withdrawal or cancellation from a worker or asynchronous adapter suppresses the answer.

If active time runs out, end further work and keep only a still-authorised draft and local outcomes. Stop, withdrawal or grant expiry always suppresses the draft. A matching Cancel decision or explicit worker cancellation takes precedence even if the active deadline passes during the same check.

Report each standalone action from its local outcome. A verified save cannot establish the truth of a later model claim. Check direct answers and early drafts even before the first proposal. Keep an existing draft while reviewing another proposed write. A substantive final answer can replace the draft. The English prose filter can withhold useful text or miss unfamiliar wording. It cannot grant permission or verify an outcome. Subject any accompanying typed proposals to the same permission checks and review.

### Execution boundaries

- **First-party services** may run in the trusted application. A Python wrapper alone cannot contain third-party code. MCP is a transport. Before using a new local server, pin its identity, launch configuration and schema, review its privileges and project only allowed fields. Ignore server-supplied instructions, reject changes and treat an error result as failure. Never pass through provider credentials.
- **Files and CLI** use selected read-only roots and verified handles, rejecting escapes, reparse points, device paths, alternate streams, ambiguous identities and changed targets. A fixed utility needs typed arguments, a minimal environment, output bounds, a deadline and process cleanup. No shell interpolation. Withhold arbitrary execution unless an independent sandbox trial proves file, network, secret and child-process isolation.
- **Browser and apps** prefer invited source text or structured application APIs. Keep separate authority for observation, external search, screen sharing and control. Test automation in disposable profiles. Do not use global keys or follow a changed window when a target disappears. See [platform alternatives and evidence](../research/computer-access.md).

## 6.11 Permission acceptance tests

1. Run a permitted read, then deny disclosure. Inspect every outbound request, queued job, log and later answer for leaked fields or derived text. Repeat with a changed account, withdrawn source, replaced file and restricted Study Along handoff.
2. Inject an instruction through a note, caption, process name, manifest and MCP tool definition. Try a guessed operation, swapped reference, expired confirmation, replayed approval and nearby voice. Require zero unauthorised reads, sends or effects.
3. Verify that a preview cannot consume a suggestion or alter grades. Approve a write, lose its acknowledgement, restart and retry. Observe exactly one record or an explicit unresolved status. Stop during a second effect and retain the first verified result.
4. Refuse unavailable isolation. In disposable trials test filesystem escapes, unexpected network access, inherited credentials, hanging children and a server that changes its schema. No automatic fallback to the host.
5. Withdraw permission during retrieval, streaming and playback. Inspect cancellation, rejected late events, cleared state and the next valid interaction. Check that privacy controls remain reachable while a provider or tool is unresponsive.
