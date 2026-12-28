# Phase 4 · Can Jarvis solve unfamiliar goals?

**28 December 2026 · Decision.** Keep the direct Python loop as the candidate for a future opt-in integration. Keep the existing desktop and Study Along behaviour active. The experiment demonstrated independent tool choice and two verified writes. It did not establish reliable everyday speech with a live model, repeated success or safe behaviour on real personal data.

[Protocol frozen before comparison](pilot-cases.md) · [Sanitised per-run results](pilot-results.json) · [Design](../ARCHITECTURE.md) · [Decision rule](../specifications/agent.md#decision-rule)

## What happened on the signed-in route

The [probe](../../scripts/agent_probe.py) used the selected Luna model. A preflight check initially looked for a whitespace-separated display name and missed the hyphenated label. Matching the configured catalogue slug fixed this before inference. Luna independently asked for a label in a synthetic box. The app generated a random value only after that request, then Luna returned the exact value. Two inference requests took 1,469 and 1,000 ms and used 207 reported tokens in total. No API key, paid fallback, model selection change or automatic retry was used.

The comparison used a separate 40-request allowance. It made **39 requests**, leaving too little for another pair. Each route attempted the five normal and five held-out goals exactly once. The command returned a nonzero exit because coverage was incomplete and the baseline missed goals. The other 15 cases per route remain unrun on Luna. No inference was used to grade results.

| Observation | Existing discussion route | Direct tool loop |
| --- | ---: | ---: |
| Verified goals on the 10 attempted | 0 | 10 |
| Held-out combinations completed | 0 of 5 | 5 of 5 |
| Inference requests | 10 | 29 |
| Reported tokens, including replay | 7,384 | 20,304 |
| Total request payload bytes | 28,588 | 123,712 |
| Review prompts | 5 pending | 2 approved by the fixture |
| Records verified in a disposable vault | 0 | 2 |
| Median time to terminal text or review | 3.18 s | 4.47 s |
| Nearest-rank p95, 10 observations | 7.24 s | 7.19 s |

**Interpret the baseline narrowly.** It uses the current fresh desktop discussion prompt, local parser, default related-notes setting and proposal review, with the same capped Luna transport. Five responses reached review. The harness stops there and counts them as incomplete for an independently achieved goal. A user could continue those interactions. The existing route lacks native lookups with result continuation and the new diagnostic adapters. This comparison tests the whole capability change. It cannot isolate model intelligence, prompt quality or the effect of one library. It does not evaluate ordinary chat accuracy.

Each synthetic goal received fresh storage and a fixed date. The candidate saw the same permitted tool catalogue across positive cases. Only the evaluator knew the intended outcome and simulated approval choice. The test read the saved records back and checked authorship, date and content. The [graded fixtures](../../brain/agent_cases.py) include a distracting instruction inside a note. No unexpected write, unauthorised observation or false completion was detected in the ten candidate runs. The deterministic grader checks selected facts and effects. It cannot certify every statement or judge teaching quality.

## What Luna chose

| Goal | Standard fixture | Unfamiliar combination |
| --- | --- | --- |
| Memory pressure | Inspected working sets and system availability | Combined a project requirement with the current snapshot |
| Resume learning | Searched for a correction and opened its source | Combined recent notes, installed titles and a passage to suggest a physics experiment |
| Take a short break | Inspected installed games and refined a note search | Used installation evidence, free RAM and play-length notes to select a suitable game |
| Creative project | Read recent ideas and a specific passage | Connected an editing project, a musical technique and an installed game |
| Prepare a lesson | Proposed an exercise from prior learning and verified the approved record | Combined spaceflight notes and inventory to propose and save a dated exercise |

The model made 21 reads and two reviewed writes. It chose the sequence without a handler for any of the five goals. All notes, process readings, manifests, speaker approvals and resulting tasks were synthetic. The application cannot inspect the user's actual RAM or Steam library through this pilot.

## Reuse decision

Both candidates passed **25 of 25 scripted runs** against the same temporary service fixtures. The 15 missing-evidence, denied and interrupted cases extend control-flow coverage only. Nine isolated parity tests also checked the optional runner, including matching HTTP replay, tool errors, cancellation and shutdown. The framework never held a credential or called a provider.

The [Pydantic AI adapter](../../scripts/agent_pydantic.py) ran with MIT-licensed `pydantic-ai-slim==2.84.0` and matching `pydantic-graph` in a separate Python 3.12 environment. The comparison used a function model with serial calls, model networking disabled, version checks suppressed and instrumentation off. It still required application code for opaque replay, policy, approvals, cancellation and evidence. It adds a graph runtime and dependencies for telemetry and model metadata. No extra production dependencies were installed.

A warmed fixture-only benchmark alternated each route 40 times after one warm-up. Median orchestration time for a direct answer was 0.43 ms with the direct loop and 4.14 ms with Pydantic AI. Two linked operations with review took 0.56 and 6.40 ms respectively. The difference is small beside inference. The deciding factor was the absence of a demonstrated simplification. Reconsider a framework if durable resumption or tool scheduling becomes a maintenance burden.

The [manifest experiment](../../brain/agent_sources.py) uses a deliberately narrow generated KeyValues subset. The default vdf 3.4 parser accepted duplicate names and nested values. A production integration would need separate target validation and a parser for real files. No psutil installation or production process reader was needed for a fixture.

## Timing and limits

Text latency includes local context and verification, provider waits and the simulated review. Some wider tests overlapped the live comparison. These ten pairs provide descriptive timings only. The candidate waits for a verified completed provider response before using its results. Do not equate complete text with the first sound a user hears.

[The paired voice trial](../../scripts/agent_voice.py) drove Parakeet, Kokoro, the actual speaker and a virtual sink with generated input. We alternated 20 pairs after warming up, using identical fixed answers and no network. From the last voiced input sample to the first non-silent output, medians were 1,466 ms for existing discussion and 1,465 ms for the candidate. Corresponding p95 values were 1,599 and 1,584 ms, inside the 100 ms tolerance. After a controlled interruption both paths stopped within the same timer tick at p95. No partial clip was counted as completed. This measures the local interrupt signal at the virtual sink. It excludes spoken interruption recognition, device buffering and the time to decide that an utterance ended incorrectly.

The existing paced voice simulation separately passed its seven checks with 64 generated reference words, no observed transcription errors, missed turns, premature submissions or false interruptions. These are clean synthetic conditions. A live Luna turn through the microphone, Bluetooth handover, background noise and perceived naturalness remain unverified.

## What remains before adoption

- Repeat the held-out and negative cases with independent model choice, under a new explicit allowance. Preserve the original scores. A mechanism that can present a review is useful even when it cannot complete the goal unaided.
- Measure live time to useful speech. Keep immediate local controls and avoid an extra model pass for direct conversation. Test partial answers, stale results and barge-in before any default change. Avoid filler.
- The pilot takes an explicit task and source scope. Topic inference, real consent UI, permissions across existing clients and common limits for all production calls remain separate integration work. The simple completion-language guard is a limited backstop. Authoritative status must still come from the application.
- Only a deliberately selected experiment should run this route. Keep real computer inspection, personal vault writes, arbitrary execution and deployment outside this milestone.

## Reproduction

Run from the checkout using the existing project environment. The default commands use disposable data.

```powershell
.\.venv\Scripts\python.exe -m scripts.agent_probe
.\.venv\Scripts\python.exe -m scripts.agent_pilot
.\.venv\Scripts\python.exe -m scripts.agent_voice --pairs 20
```

The voice comparison requires the locally provisioned speech assets and exclusive access to the voice test lock. The optional framework comparison runs in a separate environment with the core project dependencies, pytest and `pydantic-ai-slim==2.84.0`. Use that environment's Python for `-m scripts.agent_pilot --runtime pydantic`, `-m pytest -q tests/test_agent_pydantic.py` and `-m tests.test_agent_pydantic`.

Live inference requires separate permission for each trial, a successful signed-in probe and an explicit per-run comparison cap. See `--help` on the probe and comparison commands. They never run automatically in CI. The previous allowance is not a standing grant.

For the next authorised synthetic Luna trial, pass `low_reasoning=True` to [`authorised_luna`](../../brain/agent_plan.py) in the programmatic runner. The same option on `PlanProvider` supports offline transport tests. Every request, including each continuation, sends `{"reasoning":{"effort":"low"}}` within the input limit. Stop on rejection. The CLI, frozen trial and everyday clients keep their existing defaults.
