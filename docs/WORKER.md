# Local suggestion worker

Capturing a new idea, problem or project queues an experiment to try. The default worker uses a short template for the type of note. A local Ollama model can instead propose an experiment and a way to evaluate it. Both paths save a separate assistant suggestion with a reference to the source revision. Retrieve results with `recall(kind="suggestion")`.

When a [Study Along video](STUDY.md#resume-a-lesson) ends with saved topics, a `topics` job can combine related summaries in the same played interval. It uses no model and edits only the completed activity's topic section and metadata. Opening the lesson again invalidates the old job. Forgetting the lesson withdraws pending and running jobs. The summaries are available even if the worker never starts.

A [reviewed lesson](LIVE.md#follow-a-change-of-mind) queues one local `lesson` job per subject revision. It reads at most 12 approved discussions from that task, interest or note. It labels up to eight passages per explanation, plus any selected question and completed tutor feedback. For a long explanation the first and last four passages are analysed and the timeline indicates omissions. English wording rules recognise changes of view, confidence statements, examples and some directly opposed claims. The worker stores source ranges and labels in the note header. It leaves the original prose, grades, preferences and study schedule alone.

No model runs for this job. The worker releases the writer lock during analysis, checks for preemption between discussions and verifies the lease, permission and source revision again before publication. A discussion memory pause leaves these jobs queued. Editing the evidence replaces outdated work. While preparation is pending or unavailable, a lesson can open immediately from the latest approved selection. A different prepared preview requires a fresh review.

The worker runs separately from T3. It has no automatic startup, paid provider or outbound delivery. It processes suggestions while the machine is awake. It does not record audio or inspect screen content.

## Running and controlling jobs

Run these commands from the repository with the project virtual environment active. Use the same `AI_TEACHER_VAULT_PATH`, `AI_TEACHER_DB_PATH` and `AI_TEACHER_LEGACY_VAULTS` settings as the MCP server. Each writable vault needs a dedicated database path.

```powershell
python -m brain.worker status
python -m brain.worker run --idle-seconds 600 --daily-limit 30
```

In another terminal, use `pause`, `resume`, `status` or `cancel JOB_ID` in place of `run`. Status lists counts and the last 50 jobs. Ctrl+C stops the process. Use `once --idle-seconds 0` for one deliberate foreground attempt. Zero bypasses idle and resource checks. A zero daily limit prevents new attempts.

On Windows, automatic processing checks time since keyboard or mouse input, physical memory load below 85% and Windows notification state. This last signal helps avoid exclusive games, presentations and full-screen apps, but cannot detect every windowed game or GPU workload. On other platforms automatic idle checks return unavailable. Use pause when competing for GPU memory. Running model jobs yield during streamed output or before publication. A blocking model load can delay the next check. Requests use `keep_alive: 0` to unload after completion.

The sibling `<db filename>.jobs.sqlite` stores references, revisions and operational state separately from disposable indexes. Repeated submission of the same operation, model name and source revision is idempotent. Daily limits count starts in UTC, including interruptions. After a process crash the next worker can reclaim the job after a five-minute lease. Errors stop after three attempts. Jobs made obsolete by edits or forgetting cannot publish the stale suggestion. The memory service checks the revision again at publication. The queue retains job IDs, references and error class names but no source text or generated replies. [Withdrawing evidence](LIVE.md#inspect-correct-or-forget-a-memory) retires the affected work, including any running lease. A worker that had already claimed the job can report `lost`. New preparation can run only against a surviving revision. Rebuilding the catalogue also checks outstanding jobs against current source revisions. The daily start limit still counts work already attempted.

The worker uses its own daily counter. A lower [launch limit](LIVE.md#request-limits) on model requests keeps only templates and lesson topic jobs eligible once that many daily starts have occurred, including template starts. Model jobs stay queued. An oversized model request fails with `context_limit` before dispatch. The worker skips retries of that unchanged input and leaves the original note intact.

## Optional model

Use an installed local GGUF model on a trusted Ollama server bound to 127.0.0.1. The worker does not download models. The default port is 11434. Set `AI_TEACHER_OLLAMA_PORT` in the worker shell to change it. Configure Ollama with `OLLAMA_NO_CLOUD=1`. The client checks local model metadata, skips proxies and does not follow redirects.

The benchmark machine has a portable copy in the ignored `data/worker` directory. From a separate PowerShell session in the project root, run the following to reuse it. Closing the server with Ctrl+C ends the session.

```powershell
$env:OLLAMA_NO_CLOUD = '1'
$env:OLLAMA_HOST = '127.0.0.1:21434'
$env:OLLAMA_MODELS = "$PWD\data\worker\models"
$env:USERPROFILE = "$PWD\data\worker\profile"
& .\data\worker\ollama.exe serve
```

From the worker shell, test a synthetic prompt and optionally submit one real source.

```powershell
$env:AI_TEACHER_OLLAMA_PORT = '21434'
python -m brain.worker probe qwen3:4b
python -m brain.worker enqueue 'personal:REPLACE_WITH_REFERENCE_ID' --model qwen3:4b
python -m brain.worker once --idle-seconds 0
```

Set `AI_TEACHER_LOCAL_MODEL=qwen3:4b` in the **capturing process** to queue model jobs automatically. Leaving this unset keeps the template default. Previously queued jobs retain their selected operation. Each model call receives only the title and up to 3,000 characters of the specified note. Generated experiments remain proposals.

## Synthetic benchmark, 26 December 2026

Windows, Ryzen 7 9700X, 32 GB RAM, RX 9070 XT, driver 32.0.32015.7029. Portable Ollama 0.40.26 with ROCm, 37 of 37 layers on the GPU. Q4_K_M weights, 4,096 context, seed 7. The portable runtime and both text models together used about 10.9 GiB. Model buffer measurements exclude cache and other runtime allocations.

| Model | Digest prefix | GPU model buffer | Load | End to end | Output tokens | Tokens/s |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| qwen3:4b | 359d7dd4bcdab3d8 | 2,376 MiB | 6.511 s | 7.188 s | 51 | 105.8 |
| qwen3:8b | 500a1f067a9f7826 | 4,644 MiB | 9.133 s | 10.265 s | 68 | 80.7 |

These are individual unloaded-model trials on the same cooperative puzzle prompt. Both returned a usable experiment. The 8B response suggested a control condition. This sample measures feasibility only. The runtime logged GPU discovery watchdog warnings between runs but successfully offloaded both models.

A separate temporary-vault test captured a paper weather-card game, automatically queued a 4B job, generated a suggestion in 9.984 s and found it through hybrid recall. Forgetting the source removed the generated file. Run `python -m pytest -q tests/test_worker.py` for repeatable offline checks of interruption, deduplication, deletion, budgets, cancellation, retries and simulated model output.
