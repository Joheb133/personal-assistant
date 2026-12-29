# Testing the assistant without a personal vault

For authorised signed-in trials, the plan and turn benchmarks print a final `plan_usage` JSON record. The Luna pilot includes `usage_by_request` for each case and route. Compare input and cached input per call, output, reasoning, duration and missing reports before changing caching or retrieval. Keep unreported cache counts unknown. Use start offsets and durations to identify overlapping calls in session exports. Offline fixtures do not measure real plan consumption.

Double-click **Test Assistant.cmd** for the short offline check. The launcher prints a pass/fail summary and the path to a fresh JSON report under `data/simulation-reports`. A run never replaces an existing report. A failed, skipped or unverified requested trial produces a nonzero exit code.

## Hidden desktop checks

Use the project environment on Windows. After [installing desktop dependencies](../README.md#reproduce), run these from the checkout. The Python and Node checks need no visible app. The final command runs the Electron [smoke test](../desktop/smoke.cjs) offscreen.

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_live.py tests/test_workspace.py tests/test_desktop_turn.py
node --test tests/desktop-window.test.cjs
npm test --prefix desktop
```

The Python checks drive the controller directly. The Node test simulates native visibility and focus. The Electron test uses a temporary profile, vault and database, muted audio and simulated usage. It checks startup, local saving, lesson preview, clearing and layout. Its window stays hidden, off the taskbar and unable to take focus. Showing or focusing it fails the test. DOM focus alone cannot acknowledge a review.

Keep the interactive launchers out of routine checks. An offscreen run does not verify physical microphone input, signed-in accounts, live capture or the experience of approving a visible prompt.

## Selecting a run

Use the repository's virtual environment. From PowerShell in the checkout, the following commands exercise progressively different paths.

| Command | Scope |
| --- | --- |
| `& '.\Test Assistant.cmd' quick` | Check isolation, invalid arguments for every registered action, hands-free text controls, denied writes, cancellations and stale proposals. |
| `& '.\Test Assistant.cmd' conversation` | Run independent user scripts through the live session, dispatcher and discussion pipeline. Scenarios include vague recall, creative work, learning, changed permissions and competing player fixtures. |
| `& '.\Test Assistant.cmd' regression` | Run the combined conversation and contract checks. The report maps successful and negative examples to each registered operation. |
| `& '.\Test Assistant.cmd' voice` | Replay scripted speech events and a simulated audio sink. |
| `& '.\Test Assistant.cmd' voice --real-voice --realtime` | Use installed speech models and timed in-memory audio. Leave out `--realtime` for accelerated input. See [voice trials](VOICE-TRIALS.md). |
| `& '.\Test Assistant.cmd' lifetime --notes 1000` | Simulate six months of activity, reviews and reminders, restart, rebuild indexes and forget a corrected preference. Independently replay five hours of captions at 1.5× on an accelerated clock. |
| `& '.\Test Assistant.cmd' overnight --rounds 12 --seconds 3600 --real-voice` | Repeat the combined checks with successive seeds for up to an hour. Adjust rounds and total wall time to suit the machine. |

The default is one pass, two parallel text workers, 1,000 distractors, seed 41 and a ten-minute limit for the entire run. Use `--workers 1` through `--workers 4`, `--rounds`, `--seed`, `--seconds` and `--output new-report.json`. Voice work runs after other workers finish, with a lock against another launcher using speech at the same time. Allow additional time for cleanup, especially with 10,000 or 200,000 real temporary Markdown files. The lifetime mode uses lexical retrieval. Use the separate [benchmark](BENCHMARK.md) for semantic comparisons.

For authorised human recordings, supply `--real-voice --fixtures directory` with 1–12 WAV and matching TXT file pairs. The runner stages copies under temporary names, scores recognition only and removes them after the run. The report excludes human speech and transcripts.

## Optional model trials

Run `.\.venv\Scripts\python.exe -m scripts.lesson_replay` for the [next-day task lesson](LIVE.md#lessons-from-saved-tasks). It approves one reminder, crosses local midnight on a controlled clock, rebuilds the index and checks the actual model input for a task alone, a printing press and a library catalogue. It uses disposable vaults and a simulated answer. Add `--notes 1000` or `--notes 10000` to include conflicting notes. Add `--plan` only for a signed-in comparison. It sends three synthetic openings to the selected ChatGPT model, prints each answer and reports usage. Assess the teaching quality separately from the input checks.

Run `.\.venv\Scripts\python.exe -m scripts.evidence_replay --notes 10000 --rounds 2` for the [new task pilot](LIVE.md#review-a-new-task-with-your-explanation). The default is one round with 30 tasks. Each of six subjects has a task alone, an interrupted answer, accurate feedback, deliberately false feedback and a resolved question. The replay retries each evidence save, runs local preparation, rebuilds and opens the lessons with three concurrent clients. Only the optional `--plan` flag sends synthetic openings to the selected ChatGPT model, 30 requests per round. Each call has a separate history and a named usage record. Check the answers for adopted errors, invented history and unnecessary recaps. The automatic checks cover what reached the model and whether questions were suppressed.

Add `--history` to the evidence replay to test [changes of mind](LIVE.md#follow-a-change-of-mind). Each subject now has five versions with the same title. Compare a task alone, another attempt without fresh feedback, a reply to the latest attempt, a change of mind followed by a demonstration, and conflicting statements with a self-assessment. The run verifies the exact reviewed evidence at the provider boundary. Each row includes the warm lookup time, JSON evidence size and the time for the **whole** batch of 24 background jobs. Repeated rounds reuse that preparation. The optional `--plan` flag still sends 30 synthetic openings per round. Read the answers separately for unsupported agreement, invented critique and continued remediation of an earlier belief.

The [five-hour lesson replay](STUDY.md#reproduce-the-checks) runs offline by default. Its separate `--plan` option measures two signed-in answers after a restart and rewind with the transcript archive off.

The [v4 agent pilot](research/pilot.md#reproduction) has its own disposable runner. Run `.\.venv\Scripts\python.exe -m scripts.agent_pilot` for all 25 offline cases. It uses no account or personal vault. The signed-in comparison and virtual speech timing are separate trials. The modes below describe the original simulation launcher.

The default assistant follows its real action paths with deterministic recorded-style replies at the provider boundary. Private actor scripts and expected facts stay outside the assistant's prompts. Automated checks examine actual notes, tool results, permissions, playback, preferences and indexes. A scripted success does not establish a model's factual accuracy.

For an explicitly requested local dialogue, run `& '.\Test Assistant.cmd' local --portable --model NAME --max-requests 5 --seconds 180` with an installed GGUF model. This starts bundled Ollama on a temporary loopback port with a disposable profile and cloud access disabled. The controller closes the Windows job containing that server and its inference processes on exit, including timeouts. Omit `--portable` to use an existing trusted local Ollama instance at `127.0.0.1:11434`. That instance keeps its normal lifecycle and may retain the model until the keep-alive interval ends.

Local mode is the only mode that enables a network endpoint. It never downloads weights, accesses a subscription or uses a paid provider. The budget counts up to five generations across two actor turns, two assistant turns and an independent reviewer prompt. The launcher honours lower [request and input limits](LIVE.md#request-limits) in the disposable process. The count starts at generation dispatch. A failed model metadata check consumes no request. The roles have separate histories. Use `--actor-model` and `--review-model` to assign different installed models. If the limit is reached, the check is incomplete.

Choose `--topic recursion` (default), `rain`, `rain-notes`, `philosophy`, `interest`, `mythology` or `memory`. The memory trial asks a model to improvise a game idea and recall it in a fresh session. The assistant uses local actions for both requests. The runner verifies the actual record after reindexing. Teaching trials check length, unwanted questions and unexpected writes before requesting a review.

The `rain` trial starts with an empty vault. The separate `rain-notes` trial seeds a single resource about rain and explicitly enables retrieval. It uses the same excerpt path as **Discuss with related notes** on desktop. Compare the assistant's factual claims to the note as well as the verdict.

Treat a model verdict as a signal. In one trial the reviewer accepted an unsupported account of the smell of rain. The runner now checks that specific failure independently and flags missing evidence for review. The private rubric draws on [MIT's research on raindrop impact and aerosols](https://news.mit.edu/2015/rainfall-can-release-aerosols-0114). These checks cannot establish general factual accuracy.

Replay a complete synthetic local dialogue offline with `& '.\Test Assistant.cmd' recorded --recording prior-report.json`. Only use synthetic test reports. The recording contains actor, assistant and reviewer text. It never contains executable instructions for the runner. Replaying a failed turn can stop at that failure.

## Reading the evidence

- A failed local trial reports `provider_requests` as `null` when the worker exits before returning its count. A timeout can occur after dispatch. Only a measured zero or a path that skips inference establishes that no request was sent.
- Review `summary.scenario_status`, `complete`, `not_run`, coverage gaps and per-trial events before comparing runs. The report distinguishes successful conversational actions from direct negative tool checks. A small mode intentionally leaves gaps outside its scope.
- Each text scenario represents one user goal. The runner counts explicit requests to press controls, look up commands or file notes with text patterns. It records consent, clarification and OS steps separately. This estimate can miss indirect wording. No human operates a GUI for a conversational pass.
- A trial records its seed, user turns and expected outcomes, tool responses, event timings, CPU time and peak process memory. To reproduce a failure, use the same revision, mode and settings with the failed seed and one round. The code defines each synthetic starting state. Timing and random internal record IDs can differ.
- In-memory voice, simulated desktop adapters and synthetic playback cannot validate a physical headset, game performance, specific player integrations, live T3 and extension behaviour or teaching quality. The [manual brief](TEST-BRIEF.md) applies to these residual checks.

## Isolation

The controller creates a disposable working directory per worker. It supplies a private vault, legacy source, SQLite paths, queue, preferences, activity history and synthetic browser and desktop directories. It strips account variables and blocks Python file writes outside the workspace, subprocess launches and network operations by default. Local engine weights and installed dependencies are read-only. Only fixed scenarios can run. Voice tests use a virtual sink and injected input.

The Python audit hook catches accidents in trusted application code. It does not confine hostile code or native libraries. No real browser, desktop automation, microphone, system audio or signed-in client is launched. The practice launcher and the everyday T3 and Study Along clients remain separate. The controller cleans up worker directories after normal exits, errors, timeouts and handled cancellation. A machine crash or abrupt termination of the controller can leave temporary files under the system temp directory.
