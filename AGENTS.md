# Working on the personal assistant

Keep project direction in the conversation, durable requirements in the repository and work status in [GitHub Issues](https://github.com/Joheb133/personal-assistant/issues). A new thread should be able to pick up one issue without reading the whole project history.

## At the start

1. Check `git status -sb` and recent commits. Keep unrelated work intact. Check [the handoff](docs/STATUS.md#handoff-for-the-next-session) for context and verification limits.
2. Read [the vision](docs/VISION.md) and [preferences](docs/PREFERENCES.md) when product intent matters. Check the [roadmap](docs/ROADMAP.md) and [architecture](docs/ARCHITECTURE.md) for cross-cutting changes. Use [the spec index](docs/SPEC.md) to find the relevant domain, acceptance cases and [design decisions](docs/DECISIONS.md).
3. For tracked work, read the current issue and its blockers. Treat a specific user request as the priority. For a general request to work through the backlog, start with [open P1 work](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22priority%3A%20P1%22) and check GitHub's blocking relationships before choosing the next item.

## Keep the tracker useful

Follow the [branch and release workflow](docs/DEVELOPMENT.md). Use a topic branch for changes. Preserve milestone commits and open a PR for authorised publication. Merge only the reviewed head after the offline check passes. Do not commit or push directly to main.

- Search open and closed issues before filing a duplicate. During authorized planning, give each issue one observable outcome, a brief current failure or limitation, the relevant spec section and code paths, and checks for success and refusal or failure. Keep personal notes, account details and private transcripts out of issue bodies.
- Apply one primary area, a priority and a type. P1 covers correctness, privacy and the next core workflows. P2 extends coverage or reliability. P3 is optional or later. A low number alone does not determine readiness.
- Use `bug` for broken behaviour, `enhancement` for missing behaviour, `research` for a decision with an explicit alternative and `validation` for missing evidence. Research can conclude that no implementation is worthwhile.
- Use GitHub's **Blocked by** relationship only for a real prerequisite. Reference related issues without blocking otherwise independent work. Keep live task state on GitHub so the dated audit can stay a historical record.
- Discussing an idea, specifying it and implementing it are separate requests. An open issue does not authorize spending, publishing, accessing personal data or changing the user's settings.

## At a milestone

Use disposable data. Start with the narrow regression and use the [test launcher](docs/SIMULATION.md) or [verification commands](docs/STATUS.md#verification) for wider effects. Separate offline simulation, local inference, signed-in clients and physical trials. Mark untested cases explicitly.

Keep related changes together. Reference the issue number in the commit when appropriate. For authorized tracker updates, record the change, evidence, remaining gaps and next step. Close an issue only after verifying its acceptance checks or recording an explicit decision to supersede or defer it. Preserve incomplete work as open issues.

Update the affected domain specification when the target changes. Record significant tradeoffs in the decision log and verified milestones in the handoff. Keep the system overview short. Do not copy the whole backlog into the specification.
