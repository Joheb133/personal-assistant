# Architecture research · 28 December 2026

**Follow-up evidence.** The [phase 4 report](pilot.md) covers the signed-in comparison, disposable runtime trials and speech measurements. The [reset trials](reset-trials.md) test repeatability, missing evidence, refusal and interruption. The original source reviews below describe the assumptions and open questions before those trials.

| Question | Finding and open test |
| --- | --- |
| [Can Luna call our tools?](openai.md) | The plan interface documents a route to local functions. Prove one namespaced call, continuation and grounded reply on the selected account before depending on it. |
| [Which runtime should we use?](runtimes.md) | Compare a short Python loop with Pydantic AI. Revisit Codex app-server for isolated project work, LangGraph for durable workflows or a full assistant replacement if it can preserve the same controls with less integration. |
| [How much access to the computer?](computer-access.md) | Begin with scoped reads. Compare existing Windows interfaces and libraries on fixtures. Keep arbitrary code, unrestricted files and personal browser profiles outside the pilot. |
| [What should the model remember?](context-and-evaluation.md) | Compare the existing client, bounded retrieval, model-selected retrieval and their combination. Test whether a correct answer survives corrections, long gaps, source changes and interruption. |
| [How will we know it helped?](context-and-evaluation.md) | Freeze unfamiliar goals and expected effects before tuning. Score observed behaviour, including what was read or sent. Separate replay, independent tool choice and real-time voice evidence. |
| [What happens to earlier work?](backlog.md) | Keep the 41 observable outcomes. Change how the assistant selects tools, how it budgets work and how we measure success. |

The [engineering decisions](../DECISIONS.md) record how these findings affect direction. Use dated follow-up notes for empirical results. Include the commit, candidate versions, fixture set, authorisation boundary, failed cases and what changed the recommendation. Keep private data and account material out of these files.
