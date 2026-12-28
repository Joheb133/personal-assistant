# Branches, pull requests and releases

Keep `main` usable. Start from the latest merged commit and give each independently reviewable change a short-lived branch. The [issue tracker](https://github.com/Joheb133/personal-assistant/issues) describes work, the pull request records the decision and the release marks the resulting milestone.

## Starting work

1. Read [AGENTS.md](../AGENTS.md), check the working tree and fetch the latest remote state. Preserve unrelated work.
2. Use `git switch -c feature/47-agent-runtime origin/main` for a new feature, `fix/14-spoken-answer` for a repair or `experiment/agent-pilot` for an investigation. Replace the example names with the selected issue and purpose. No long-lived integration branch is needed.
3. Independent agents can work on separate branches in linked worktrees. Give each a distinct outcome and file ownership. Coordinate shared interfaces before parallel edits. The integrating agent reviews the combined diff and tests it again.
4. Commit related milestones with the issue number. Keep experiments isolated from everyday defaults. A failed experiment can be documented and its PR closed without merging the implementation.

## Reviewing and merging

Use the [PR template](../.github/pull_request_template.md). Include evidence for regressions and refusal paths. Reference partial work with “Related to #123”. Use automatic issue closure only when every acceptance condition is met. Keep personal notes, account identifiers and transcripts out of reviews.

The [verification workflow](../.github/workflows/checks.yml) runs a Windows job with Python 3.12 and Node 24. It checks dependency consistency, Ruff, local Markdown links, Python and JavaScript tests and the scripted pilot. It needs no personal data, provider secrets or model downloads. Check skip reasons and use the [local test guide](SIMULATION.md) for missing evidence. Record signed-in, physical and local model trials separately. CI consumes GitHub Actions runner time.

For an authorised merge, review the final diff and unresolved feedback. Verify **Offline verification** passed on the current head, confirm the base is current, then merge that exact head with a merge commit. If the branch changes, repeat review and checks. Never merge on a missing, skipped or failed job. Preserve the individual commits. Use `git switch main` followed by `git pull --ff-only origin main` in a clean checkout after merge.

Require a pull request and the current Offline verification check on main. Allow native auto-merge for reviewed changes. Keep the solo maintainer able to merge without a second account.

## Local guard

This checkout enables the versioned [hooks](../.githooks). In a fresh clone inspect `git config --get core.hooksPath` and any existing hooks before enabling `git config --local core.hooksPath .githooks`. Linked worktrees share the setting and read hooks from their own checkout. The hooks reject commits on main and pushes targeting main, including deletions. They allow fast-forward pulls and tag pushes. They are local safeguards. Other clones, older revisions without the hooks and GitHub's web interface can bypass them.

## Finding and recovering milestones

- Use `git log --first-parent --oneline main` to see merged milestones, then inspect the PR for the component commits. Use `git diff <older-tag>..<newer-tag>` to compare releases.
- Tag a verified merged commit with an annotated version tag. Publish a GitHub Release with the PR, changes, evidence, remaining risks and recovery steps. Mark alpha and beta releases as prereleases. Keep milestone tags independent of the Python package and specification versions. Never move a published tag.
- Inspect an earlier version in a detached worktree with disposable data. A code tag does not back up a vault or reverse a migration. For a regression, branch from current main and revert the relevant merge with `git revert -m 1 <merge-sha>` after checking its parents. Verify and merge that repair through the same review process. Never rewrite shared main history.
