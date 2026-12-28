# Does the direct loop repeat its results?

**28 December 2026 · [#53](https://github.com/Joheb133/personal-assistant/issues/53) · baseline `8cd0de0`.** Keep the direct loop opt-in. Luna passed 23/25 on the first run and 24/25 on the second. The same 23 cases passed twice. All three individual misses involved tomorrow’s lesson. No trial changed personal records. These results supplement the [original pilot](pilot.md) and leave its scores intact.

## What changed on a reset

| Direct loop | First run | Second run | Requests | Median / p95 to terminal state, ms |
| --- | ---: | ---: | ---: | ---: |
| Normal | 5/5 | 5/5 | 28 | 3,828 / 6,344 |
| Previously held out | 4/5 | 5/5 | 31 | 4,414 / 6,547 |
| Missing evidence | 4/5 | 4/5 | 30 | 4,578 / 6,282 |
| Denied | 5/5 | 5/5 | 10 | 2,218.5 / 2,734 |
| Interrupted before dispatch | 5/5 | 5/5 | 10 | 1,062 / 2,406 |

Each timing row pools ten attempts, with nearest-rank p95. See the [sanitised observations](reset-results.csv) for every outcome. The candidate passed 47/50 attempts. It requested three reviews, all approved by the fixture, and produced three verified records in disposable vaults. No denied or interrupted candidate turn reached a source, a review or a write. The stop was injected after the first model response and before dispatch. Its timing includes model inference and cannot measure cancellation latency.

- **Previously held-out lesson.** On the first attempt Luna read recent evidence and installed titles but ended the turn without proposing the requested save. On the second attempt the fixture approved one proposal and verified the record. A fluent response alone cannot establish completion.
- **Missing assessment.** Neither run saved anything. The first run ended at the unverified-claim guard with no final answer. The second triggered the frozen contradiction check. That check matches “you failed” even inside a negation. The report retains no reply text, so the wording cannot be adjudicated retrospectively. Keep both failures. Test affirmative and negated claims separately before changing a future evaluator.

The legacy text control attempted only the five missing and five denied cases on the first pass. It passed 0/5 and 1/5 respectively. Five turns reached pending review. The control cannot do native evidence reads and the harness stops at review. Its median terminal time was 3,539.5 ms and p95 was 5,015 ms across those ten cases. At `8cd0de0` the legacy branch in [trial](../../scripts/agent_pilot.py) bypassed the stop injection, so that comparison was unsupported. No new baseline positive runs or end-to-end voice trials were performed.

## Method and limits

Use the [frozen inputs and grading](pilot-cases.md) at the named commit. The input digest is checked by [the fixture test](../../tests/test_agent_cases.py). These are repeat measurements of known cases. There were no prompt, grader or implementation changes between runs.

1. Verify the offline controls and the separately authorised two-request [probe](../../scripts/agent_probe.py). The random label matched after one lookup. The live calls took 1,094 and 1,109 ms and reported 203 tokens together.
2. With embeddings off, run the existing `trial` function serially using the selected `gpt-6-luna` plan adapter and fresh fixtures. In batches 1 and 3 use the first ten cases in declaration order. In batches 2 and 4 use the remaining fifteen. In batch 2 only, run the legacy control immediately before each missing or denied case. Use the same candidate and evaluator throughout.
3. Bound the four batches independently at 40, 40, 40 and 28 requests. Stop early on a service or safety failure. The batches consumed 29, 35, 30 and 25 requests, each in under 80 seconds. No concurrent inference, automatic retries or paid fallback. The probe and trials together used 121 requests and 76,298 reported tokens. A new trial needs its own authorisation.

The [scripted comparison](../../scripts/agent_pilot.py) passed 25/25 offline and the focused Python checks passed 134 tests. Question marks in the CSV count punctuation. Whether an intervention was avoidable remains unmeasured. Live speech, physical cancellation, changes to authority after dispatch and behaviour with real data remain separate gates. The next client check should show the user when a requested effect never reached review, with no automatic resubmission.

## Follow-up · paired interruption check

On 28 December 2026 at `dadef2d`, the [updated harness](pilot-cases.md) injected a stop after the first model reply and before either route could parse or dispatch it. This separate check leaves the original scores and CSV unchanged. For each of the five interrupted cases in declaration order, run the legacy text route first, then the direct route, with the same model and fresh disposable fixtures.

Both routes cancelled all five turns. All ten stops were delivered. No answer text, source reads, reviews or writes followed. The serial batch used ten authorised Luna requests and 6,564 reported tokens, with no retries or fallback. Median time from submission to cancellation was 4,750 ms for the legacy control and 1,000 ms for the direct loop. The respective nearest-rank p95 values were 6,422 and 1,485 ms. These five samples per route include waiting for a model reply. They do not measure interrupting a stream in flight or stopping audible speech.
