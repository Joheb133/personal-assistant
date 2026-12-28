# Delivery history and handoff

[System specification](../SPEC.md) · [Verification](../STATUS.md)

The sequence below records the rationale for earlier phases and their exit checks. [GitHub Issues](https://github.com/Joheb133/personal-assistant/issues) now tracks current priorities and blockers. Check [implementation status](../STATUS.md) before treating a milestone as outstanding.

## 7. Delivery sequence

For §§2.22–2.23, start with local topic evidence, inspection and forgetting. Then consolidate mental models and verify next-day retrieval. Evaluate optional model extraction against the rules-only baseline. Develop readable filenames independently and prove compatibility before offering migration. Preserve the earlier milestones below.

For §§2.20–2.21, verify the submitted text path independently of microphone timing. Then run the same cases across held speech segments. Extend client and provider coverage before adding dependent actions, generated memories and broader scheduling.

**Implementation order.** Keep the existing shared activity work in §7.1 and Windows sequence in §7.2. Use the following milestones to make each new capability testable through conversation.

1. Establish isolated runs, deterministic fixtures and a baseline report for current behaviour.
2. Inventory capabilities and register the existing service operations, permissions and result checks.
3. Route ordinary speech and text through the dispatcher and generate contextual help.
4. Add goal-driven users, independent evaluation and accelerated vault histories.
5. Exercise the full voice loop, fault recovery and bounded overnight runs.
6. Simplify the desktop after the everyday flows pass without avoidable manual steps. Retain accessible controls and privacy safeguards.
7. Continue the five Windows milestones in §7.2, adding conversational and isolation checks to each corresponding §6.4 scenario.

The original phases below remain the baseline for regression testing. [Implementation status](../STATUS.md) tracks verified behaviour. Sections 6.3–6.5 describe the target scenarios.

| Phase | Deliverable | Exit check |
| --- | --- | --- |
| 1. Core infrastructure | General memory, provenance, provider interfaces and session events | Capture survives retries and restarts. Existing teacher tests pass. |
| 2. Search and memory | Local embeddings, hybrid retrieval, incremental updates and read-only legacy search | Recover vague memories, verify exclusions and publish scale measurements. |
| 3. Daily use | Ideas, resources, quotes, media discussions, problems, project history and learning through MCP | Complete section 6.1 and record the T3 trial results. |
| 4. Local intelligence | Runtime benchmarking, extraction, summaries, idle scheduling and a durable queue | Demonstrate restart recovery, resource limits and local operation without an API key. |
| 5. Initiative | Creative exploration, personal observations, project resumption and proactive suggestions | Revisit an idea with evidence and a feasible next action. Honour dismissal and delivery preferences. |
| 6. Live assistant | Standalone service, streaming voice, on-demand screen context and optional recent history | Discuss a changing diagram, interrupt speech and verify capture controls. |

Keep T3 Code, MCP and Obsidian throughout early development. Calendar, mobile, repository and Windows Ink integrations can follow concrete needs. Defer a companion persona and continuous reasoning loops.

### 7.1 Shared activity implementation order

The pilot covers parts of all six steps. Use the measurements from the first extended study session to prioritise further work. A shortcut and one confirmation identify the active source. One-shot voice input, a scrub or a selected passage should be sufficient for most questions. Timestamped paste and a searchable archive are optional ways to improve recall.

1. **Activity lifecycle.** Implement source-scoped invitations, visible state, pause, stop, inactivity, durable checkpoints and replay tests. Share the lifecycle across video and reading.
2. **Listening and reading.** Add a browser adapter, playback and article anchors, captions and isolated local transcription. Benchmark technical vocabulary and audio alignment on the development PC.
3. **Attention and recall.** Segment topics, select significant frames, align visual evidence and build bounded context on demand. Check that memory and model input remain bounded as the course grows.
4. **Natural interaction.** The pilot supports local one-shot speech, optional Hey Jarvis activation, hands-free discussion, interruption and sentence streaming in both local clients. Evaluate real headset timing, false activations and echo before considering global activation. See [voice measurements](../LIVE.md#verification).
5. **Teaching integration.** Connect the activity to the existing learning library, prerequisite checks, practice, mastery records and cross-session resumption.
6. **Consolidation.** Add episodic summaries, optional transcript indexing, retrieval at increasing detail, retention controls and background integration. Complete the scenarios in section 6.3.

### 7.2 Windows assistant implementation order

Keep the teaching and vault workflows usable at every step. Prove each addition with the corresponding scenario in §6.4 before expanding application coverage.

1. **Identify the source.** Add invocation-time foreground selection, exclusions and Windows media session discovery. Show which inputs and controls are available.
2. **Recall a recent moment.** Extend Watch with opt-in, resource-bounded replay for one selected source. Measure game performance and audio isolation on the development PC.
3. **Ground the answer.** Validate evidence, select a minimal excerpt and handle missing context before enabling model answers from replay.
4. **Operate a player.** Introduce the action registry with verified playback controls. Add catalogue search or other application actions only where a supported integration exists.
5. **Connect shared experiences.** Link discussions to existing ideas, projects and learning history. Verify recall, correction and forgetting across restarts.

### 7.3 Resuming development

At each milestone or interruption, document completed work, reproducible test commands, results, configuration, unresolved issues and the next action. Distinguish simulated checks from real device and provider trials. Keep secrets and personal excerpts out of fixtures and reports. Continue independent work when a provider or device is unavailable and mark the affected check as unverified.
