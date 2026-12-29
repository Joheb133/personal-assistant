# How Athena should work

**v4 design · 28 December 2026.** [Current behaviour](STATUS.md) · [Roadmap](ROADMAP.md) · [Requirements](SPEC.md) · [Research](research/README.md)

Keep one assistant. The model decides what information would help and which available operation to request. Local code decides what it can access, performs the work and verifies the result. A new combination of operations belongs in reasoning. A new power over the computer belongs in a reviewed adapter.

**Pilot implemented separately.** The [turn loop](../brain/agent_loop.py), [context builder](../brain/agent_context.py), [broker](../brain/agent_policy.py), [plan adapter](../brain/agent_plan.py) and [fixture sources](../brain/agent_sources.py) run through the [disposable comparison](../scripts/agent_pilot.py). See [the measured results and remaining gaps](research/pilot.md) before treating this design as available in the everyday clients.

## Where the change fits

The [Windows launcher](../brain/desktop.py) opens one [Electron study room](../desktop/main.cjs). Its sandboxed renderer can load only bundled assets. A narrow [preload interface](../desktop/preload.cjs) sends commands through the main process to the [headless Python controller](../brain/workspace.py) over private pipes. [Python](../brain/live.py) owns the session, vault, speech, capture, credentials and approvals. Closing the connection ends the controller. The standalone [model picker](../brain/model_settings.py) uses the same Electron controls with a settings-only Python process.

Electron checks the sending frame and native window state before acknowledging a preview. Python checks the current review and its scope again before acting. A hidden window or a stale selection cannot grant consent. See [desktop requirements](specifications/desktop.md#217-desktop-context-and-actions) and [the decision to use one view](DECISIONS.md#18-use-electron-for-the-windows-interface).

[Study Along](../brain/course_host.py) has its own invited session. [PlanChat](../brain/plan_chat.py) sends selected text and evidence to the model. The [proposal parser](../brain/client_actions.py) can receive a limited action batch alongside an answer. T3 has its own model connection and can use the [23 MCP operations](../brain/mcp_server.py). A standalone request does not inherit T3's tools, thread, credentials or permissions.

The proposed change sits between a submitted turn and the existing services.

```text
 Voice, text or an invited study session               T3
                 |                                     |
       Local turn coordinator                   Existing MCP server
         |               |                             |
 Stop, mute, replay      |                             |
 and direct controls     v                             |
                  Context builder                      |
                         |                             |
                  Bounded turn loop <--> Model adapter |
                         |                             |
                  Local policy and tool broker         |
                         |                             |
          +--------------+--------------+--------------+
          |                             |
   Domain services              Approved device and app adapters
          |
   Markdown, activity checkpoints, indexes and local jobs
```

The MCP server is a separate entry point into domain services. The diagram does not grant T3 any new device operations. Desktop policy cannot constrain another client's independent tools. Share service invariants and test equivalent operations at both boundaries. The reviewed Study Along answer handoff remains an isolated return channel.

## What a tool exchange looks like

Suppose the user asks which project could help them practise yesterday's lesson. The model receives the question and descriptions of eligible search and read operations. It can ask for yesterday's learning evidence. The broker resolves the date and source scope locally, checks the request and returns an approved excerpt with an expiring reference. The model can use the concept in that result to search for projects. After inspecting one candidate it can propose an experiment and cite both sources. A user who declines sharing can still see the permitted local matches.

The model chooses the sequence for each goal. The same operations can recover an old film idea or a decision about an app. The local service remains responsible for stable identities, relevance filters, permissions and verification. The model never needs a database connection, a copy of the whole vault or a host command prompt for these requests.

## Division of work

| Owner | Keep or introduce | Responsibility |
| --- | --- | --- |
| Client and [coordinator](../brain/coordinator.py) | Keep | Collect a complete request, stop playback, honour interruptions, order progress and distinguish heard speech from generated text. |
| [Context builder](specifications/context.md) | Introduce | Resolve the active goal, select permitted evidence, track its origin and drop irrelevant or withdrawn material before each send. |
| [Turn loop](specifications/agent.md) | Compare direct Python with Pydantic AI | Let the model answer, ask for clarification or request typed operations. Track dependencies, call limits, cancellation and pending outcomes. |
| [Provider boundary](specifications/runtime.md) | Extend | Translate typed events and results, including tool-only turns. Keep provider history, authorisation and accounting separate. No silent fallback. |
| [Registry and broker](specifications/permissions.md) | Extend [capabilities](../brain/capabilities.py) | Publish only available operations, enforce access, request decisions, dispatch once and collect evidence. Use the same metadata for help. |
| Services and adapters | Keep and extend selectively | [Memory](../brain/memory.py), [teaching](../brain/service.py), [retrieval](../brain/retrieval.py), activity checkpoints, player control and approved computer observations each preserve their own invariants. |
| [Simulation](SIMULATION.md) | Extend | Record authorised observations, outbound data, costs, state changes and actual speech. Check success against fixture facts, including denied and interrupted paths. |

## Three requests through the same assistant

**“Where does that word come from?”** If the referent is clear in the current exchange, the selected model can answer immediately. No general search or planning call is required. If two words fit, ask which one. Replay and stop work locally even if the network disappears.

**“Find a project idea that would help me practise what I got wrong yesterday.”** With the right grants, the model can request recent learning evidence, inspect a specific correction, search projects, compare candidate notes and propose a small experiment. The user sees the supporting sources. Weak evidence calls for uncertainty. Nothing gets graded, scheduled or saved simply because a plan sounds helpful.

**"What is using memory right now?"** A scoped snapshot can show available memory and the largest observed working sets. If only local viewing is permitted, keep the figures on the device. Explain missing rows and shared pages. A single sample cannot establish a leak or authorise closing an application.

## Reuse and replacement

- **First candidate.** Add native function events to the existing stateless model boundary. Desktop tools call narrow Python interfaces directly. A local MCP client can wrap a separately approved server when it adds capability. The [plan review](research/openai.md) explains why passing the server URL to GPT-6 Luna will not work on this route.
- **Comparator.** Run Pydantic AI through the same transport, policy and fixtures in a clean environment. Prefer it if it reduces custom state, approval and streaming code while preserving wire compatibility and interruption. [Other runtime options](research/runtimes.md) include a resumable graph and established personal assistants.
- **If project work needs sustained execution.** Evaluate Codex app-server in isolation with a separate profile. Audit credential inheritance, retained threads and cancellation before giving it a job. A general host shell is outside the current pilot. See [computer access](research/computer-access.md).
- **If replacement wins.** Require the same behaviour for private data, deletion, Windows speech, interrupted turns, learning evidence and existing MCP callers. Preserve portable records and provide a tested rollback. No rewrite or new dependency is assumed.

## Evolution without a flag day

Start with a disposable, opt-in adapter. Keep the existing route selectable until the new one passes the [acceptance tests](specifications/agent.md#69-agent-acceptance-tests). Choose one route per turn before execution. Never replay a failed agent turn through the old parser. Unknown outcomes require reconciliation. A rollback disables new dispatch, invalidates pending grants and leaves verified notes and activity records usable. Share domain services across both paths so experiments never need a second personal vault.
