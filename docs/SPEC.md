# Personal assistant system specification


**Version 4.0 · design target** · [Implementation status](STATUS.md) · [GitHub backlog](https://github.com/Joheb133/personal-assistant/issues) · [Working with issues](../AGENTS.md)

The assistant helps the user remember, understand, discover, create, execute and reflect. Success means a half-remembered idea becomes useful again, a curiosity becomes a conversation or lesson, and a stalled project has a concrete next step. Daily use should require no regular filing or vault review.

**Design principle.** Remember what the user and assistant do together. An invitation to follow a course or read a wiki article covers that activity alone. The user can leave, work privately for hours and return to a useful memory of the shared experience. No desktop diary, manual note filing or continuously running conversational model is required.

## Find a requirement

The [roadmap](ROADMAP.md) explains the move from handling known requests to solving unfamiliar goals. The [architecture](ARCHITECTURE.md) identifies which parts to keep and which to compare. Version 4 adds proposed contracts for tool use, context and authority. Existing clients retain their current behaviour until each change is verified.

Each requirement has one home. The original section numbers remain stable for issues and older handoffs. [Vision](VISION.md), [preferences](PREFERENCES.md) and [engineering decisions](DECISIONS.md) explain the intended experience and its tradeoffs.

| Specification | Sections | Read for |
| --- | --- | --- |
| [Agent reasoning and tool use](specifications/agent.md) | 2.24, 6.9 | Selecting operations, combining results, stopping and evaluating unfamiliar goals |
| [Context and continuity](specifications/context.md) | 2.25, 6.10 | What the model receives, how topics change and what survives a gap |
| [Access and approval](specifications/permissions.md) | 2.26, 6.11 | Scoped grants, disclosure, execution, isolation and revocation |
| [Vault and retrieval](specifications/knowledge.md) | 2.1–2.4, 2.6, 2.23 | Storage, provenance, recall, MCP memory tools and readable filenames |
| [Runtime and permissions](specifications/runtime.md) | 2.5, 2.7, 2.9 | Providers, background jobs and when the assistant may observe |
| [Voice and spoken drafts](specifications/voice.md) | 2.8, 2.20, 6.6 | Turn boundaries, long pauses, explicit holds and submission |
| [Study Along](specifications/study.md) | 2.10–2.11, 2.13–2.14, 6.3 | Invited video and reading, detours, practice and resumption |
| [Personal understanding](specifications/memory.md) | 2.12, 2.22, 6.8 | Evidence, changing mental models, forgetting and next-day lessons |
| [Conversation and actions](specifications/conversation.md) | 2.15–2.16, 2.18, 2.21, 6.7 | Teaching pace, interruptions, contextual controls and multiple requests |
| [Windows context and actions](specifications/desktop.md) | 2.17, 6.4 | Selected windows, replay, evidence review and player control |
| [Teaching and assessment](specifications/learning.md) | 3–5 | Obsidian schema, mastery rubric, FSRS, agenda and teaching tools |
| [Automated testing and evaluation](specifications/testing.md) | 2.19, 6.1–6.2, 6.5 | Sandbox, coverage, cost, regression and engineering checks |
| [Delivery history and handoff](specifications/delivery.md) | 7 | Original sequencing, regression milestones and continuity |

## Follow a request through the system

For a new goal, follow [the turn loop](specifications/agent.md#224-a-bounded-agent-turn), [context construction](specifications/context.md#225-context-construction) and [authority checks](specifications/permissions.md#226-authority-and-isolation). The designated model can request operations. Application code owns the decision to run them and the evidence of what happened.

Keep a spoken request together while the user is thinking ([§2.20](specifications/voice.md#220-holding-an-unfinished-spoken-request), [§6.6](specifications/voice.md#66-spoken-draft-acceptance-tests)). Once submitted, preserve the discussion and handle each requested action independently ([§2.21](specifications/conversation.md#221-multiple-intentions-in-one-turn), [§6.7](specifications/conversation.md#67-multi-intent-acceptance-tests)). These features have separate delivery milestones.

Carry the learner's reasoning forward across sessions. [§2.22](specifications/memory.md#222-personal-understanding-and-memory-consolidation) defines what to learn from shared conversations, [§2.23](specifications/knowledge.md#223-readable-managed-notes) covers readable filenames and [§6.8](specifications/memory.md#68-continuity-and-migration-tests) tests the next conversation against the original evidence.

## 1. Product scope

Build one personal assistant with teaching as its first specialty. Learning, creative work and everyday actions share a conversation, activity history and vault. A conversation may move from film analysis to philosophy to a game prototype without switching assistants. Enter teaching mode when the user wants to learn. A quick question during a game or film should get a direct answer without starting a lesson or assessment.

| Capability | Expected behaviour |
| --- | --- |
| Memory and reflection | Learn from ordinary interactions without requiring a save command or a fixed list of allowed subjects. Track changing interests, preferences, experiences and patterns. Explain the evidence and accept corrections. |
| Learning and research | Keep a library of questions, subjects, books, courses, links and videos with the reason each mattered. Offer relevant options given time and motivation. Support open discussion, research and structured teaching. |
| Creative development | Preserve rough ideas. Explore connections, variations, constraints and cheap experiments across videos, worldbuilding, games, applications and everyday problems. Keep generated work distinguishable from the original. |
| Projects | Help start and resume work. Remember purpose, scope, decisions and rejected alternatives, progress, blockers, skills needed and the next concrete action. Verify current state against available project evidence. |
| Life management | Track goals, commitments, dates, routines, problems and decisions in context. Distinguish an aspiration from a commitment. Recommend achievable actions based on time, interests and constraints. |
| Media and knowledge | Connect works, scenes, quotes, people, themes and discussions. Preserve exact supplied wording, attribution, source location and personal significance when available. Distinguish the user's interpretation from outside commentary. |
| Desktop assistance | Resolve a reference to the current or recently shared moment. Operate a specific supported application on request and report the result. Keep observation and control separately authorised. |

### 1.1 Rules for initiative

- For information shared directly, a fragment, question or URL is sufficient. Infer optional metadata, leave unknowns open and avoid interrupting the user for routine classification. Saving a link for later does not start observation.
- Use relevant memories during conversation. Explain why a suggestion matters now and link to its evidence. Prefer one useful connection over a recurring list of stale notes.
- Explore ideas without waiting for a prompt. Suggestions remain proposals. Creating commitments, sharing material or taking external actions requires user authorisation.
- Remember dismissals, deferrals and corrections across restarts. Allow the user to pause suggestions, inspect memory, exclude sources and forget information.
- Optimise for usefulness and compute cost. Consistent conversational preferences are sufficient for now. Simulated emotions, continuous inner dialogue and a dedicated companion persona are outside the current roadmap.

## 2. Shared memory and architecture

The diagram shows the current service boundaries. The [v4 design](ARCHITECTURE.md#where-the-change-fits) adds a bounded loop for standalone clients while preserving these services and the existing MCP interface.

Keep one modular Python application initially. [Teaching](../brain/service.py) and [personal memory](../brain/memory.py) supply shared domain operations. T3 calls the [MCP server](../brain/mcp_server.py). The Windows client and Study Along host use the Python services directly, including the [shared dispatcher](../brain/capabilities.py) for conversational actions. Storage, retrieval and scheduling remain independent of the interface and model provider.

```text
T3 via MCP          Windows client          Study Along extension
     └─────────────────────┬────────────────────────┘
                           │
                Source-scoped activity sessions
                           │
        Memory · Retrieval · Teaching · Local jobs
                           │
         Writable vault and read-only legacy sources
                           │
           Rebuildable SQLite and embedding indexes
```

## Cross-system contracts

- **Authority.** An invitation identifies a source and allowed inputs. Permission to observe, retain, share an excerpt and act on a player are separate. Check scope again before acting. Stop and privacy controls work when model calls fail.
- **Evidence.** Preserve original wording, source, speaker, time and revision. Keep user claims, assistant suggestions and demonstrated knowledge distinct. Only verified practice can change a grade.
- **Persistence.** Stable references outlive paths and provider sessions. Capture once on retry. Recheck permissions before publishing background results. Corrections and exclusions survive restarts and rebuilds.
- **Cost.** Prefer local handling for immediate controls and ongoing observation. Never silently change providers, forward evidence or spend a paid background budget.
- **Recovery.** Reject stale events after source changes, cancellation or expiry. Show missing evidence and unverified effects honestly. Never report success solely from a generated answer.

## 6. Acceptance and evaluation

Use [engineering and simulation checks](specifications/testing.md) across the system. Keep scenario-specific cases with the owning requirement. Test changes with disposable data and record real hardware and provider checks separately. The [verification record](STATUS.md) documents what has actually been exercised.

## Selecting work

[Delivery history](specifications/delivery.md) preserves the original phases, exit checks and resume instructions. Use [open work by priority](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22priority%3A%20P1%22) and the blocking relationships on each issue to select the next task.
