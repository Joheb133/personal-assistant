# Architectural review of the original backlog

**28 December 2026 · planning record.** The review covers the 41 issues present before the [v4 design](../ARCHITECTURE.md). All 41 have distinct observable outcomes. Keep their history and acceptance checks. A future implementation could retire a mechanism while leaving its user-facing failure unresolved. Close a superseded issue only when its remaining callers and checks have a documented home.

[Current tracker](https://github.com/Joheb133/personal-assistant/issues) · [Pilot work](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20label%3A%22v4%3A%20pilot%22) · [Roadmap](../ROADMAP.md)

| Original issues | Disposition and reason |
| --- | --- |
| [#1](https://github.com/Joheb133/personal-assistant/issues/1), [#2](https://github.com/Joheb133/personal-assistant/issues/2), [#14](https://github.com/Joheb133/personal-assistant/issues/14) | Keep as current correctness fixes. Preserve mixed requests, the right deadline and spoken text. Limit marker repairs to compatibility. Never run text and native dispatch on one turn. |
| [#3](https://github.com/Joheb133/personal-assistant/issues/3), [#20](https://github.com/Joheb133/personal-assistant/issues/20) | Keep source revision and question-onset fixes. The agent must not gain access to stale material by retrieving it a different way. |
| [#4](https://github.com/Joheb133/personal-assistant/issues/4), [#38](https://github.com/Joheb133/personal-assistant/issues/38) | Keep readable names independent of agent adoption. Optional bulk migration still requires a real need. Stable IDs protect both tools and existing references. |
| [#5](https://github.com/Joheb133/personal-assistant/issues/5), [#6](https://github.com/Joheb133/personal-assistant/issues/6), [#7](https://github.com/Joheb133/personal-assistant/issues/7), [#8](https://github.com/Joheb133/personal-assistant/issues/8), [#9](https://github.com/Joheb133/personal-assistant/issues/9) | Keep the evidence, control, interest, consolidation and lesson sequence. The agent can use a synthetic record before these features ship. Full personal continuity still needs evidence and forgetting. |
| [#10](https://github.com/Joheb133/personal-assistant/issues/10) | Keep extraction research separate from the choice of foreground model. Compare a local model only against the rules baseline. |
| [#11](https://github.com/Joheb133/personal-assistant/issues/11), [#12](https://github.com/Joheb133/personal-assistant/issues/12), [#13](https://github.com/Joheb133/personal-assistant/issues/13) | Keep speech hold, client delivery and endpoint comparison. They determine which turn exists before a model can investigate it. |
| [#15](https://github.com/Joheb133/personal-assistant/issues/15) | Test the same mixed outcome across clients and modes. A growing list of parsing exceptions is an implementation risk. |
| [#16](https://github.com/Joheb133/personal-assistant/issues/16), [#17](https://github.com/Joheb133/personal-assistant/issues/17) | Use the shared execution path for dependencies and attribution. A correct reference and an approved draft remain distinct checks. A pilot in disposable storage cannot close production coverage. |
| [#18](https://github.com/Joheb133/personal-assistant/issues/18) | Keep broader dates as a separate ambiguity decision. A model's guess cannot resolve user intent or local time. |
| [#19](https://github.com/Joheb133/personal-assistant/issues/19) | Promote to P1. Use one capability inventory for available tools and accurate help. This is the first source of tool metadata for the pilot. |
| [#21](https://github.com/Joheb133/personal-assistant/issues/21), [#22](https://github.com/Joheb133/personal-assistant/issues/22) | Keep scoped acquisition and real resource measurements. A model cannot recover a missing frame or prove performance during a game. |
| [#23](https://github.com/Joheb133/personal-assistant/issues/23) | Retain as optional research. First evaluate reusable catalogue search and target resolution. Add a provider-specific adapter only if that is the missing capability. |
| [#24](https://github.com/Joheb133/personal-assistant/issues/24), [#25](https://github.com/Joheb133/personal-assistant/issues/25), [#26](https://github.com/Joheb133/personal-assistant/issues/26), [#27](https://github.com/Joheb133/personal-assistant/issues/27), [#41](https://github.com/Joheb133/personal-assistant/issues/41) | Keep explicit practice, topic continuity, slide recovery, inactivity controls and optional check-ins. They supply evidence and teaching constraints across clients. |
| [#28](https://github.com/Joheb133/personal-assistant/issues/28), [#29](https://github.com/Joheb133/personal-assistant/issues/29) | Keep goal-level reporting and real adapter coverage distinct. Use the reporting contract to grade agent trials. Stdio tests establish compatibility separately from independent tool choice. |
| [#30](https://github.com/Joheb133/personal-assistant/issues/30), [#31](https://github.com/Joheb133/personal-assistant/issues/31) | Keep physical audio and sustained course validation. Offline trials cannot close these evidence gaps. |
| [#32](https://github.com/Joheb133/personal-assistant/issues/32) | Promote to P1. Every provider round, including retries and continuations, must fit a common request and context allowance. |
| [#33](https://github.com/Joheb133/personal-assistant/issues/33) | Expand provider comparisons to independent tool choice and grounded answers. Hold orchestration constant. Compare frameworks separately under a fixed provider. |
| [#34](https://github.com/Joheb133/personal-assistant/issues/34) | Keep foreground preemption under load. A longer tool workflow cannot monopolise resources needed for a spoken interruption. |
| [#35](https://github.com/Joheb133/personal-assistant/issues/35), [#36](https://github.com/Joheb133/personal-assistant/issues/36) | Keep rebuild availability and realistic retrieval measurements. Identify whether a miss arises from indexing, selection or reasoning. |
| [#37](https://github.com/Joheb133/personal-assistant/issues/37), [#40](https://github.com/Joheb133/personal-assistant/issues/40) | Keep resurfacing and project resumption. Use verified context and project references as inputs to creative work without inventing commitments. |
| [#39](https://github.com/Joheb133/personal-assistant/issues/39) | Keep the real T3 study distinct from standalone Luna. One client's tool choice or credentials cannot prove another client's behaviour. |

## Dependency choices

Preserve the existing correctness and evidence chains. Treat a shared design or related example as a cross-reference until one deliverable actually needs the other. In particular, synthetic goals can exercise permission checks without waiting for a real game, a populated personal vault, a new memory extractor or a live provider. A measured provider or runtime comparison needs the relevant limits and evidence recorder first.

The pilot label identifies the smallest workstream for an architecture decision. It does not activate a workflow or permit provider use. Check the live **Blocked by** relationships before selecting work.

## What the review added

The new work separates [transport feasibility](https://github.com/Joheb133/personal-assistant/issues/43), [a bounded turn](https://github.com/Joheb133/personal-assistant/issues/47), [runtime selection](https://github.com/Joheb133/personal-assistant/issues/52) and [observed usefulness](https://github.com/Joheb133/personal-assistant/issues/53). A pass on one question leaves the others open. The [handoff](../STATUS.md#handoff-for-the-next-session) records the first independent tasks.

Four follow-ups can wait for a demonstrated need. They compare [context selection](https://github.com/Joheb133/personal-assistant/issues/54), assess [external MCP servers](https://github.com/Joheb133/personal-assistant/issues/55) and [isolated computation](https://github.com/Joheb133/personal-assistant/issues/56), and distinguish [launching a game](https://github.com/Joheb133/personal-assistant/issues/57) from recommending one.
