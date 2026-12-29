# Conversation and actions

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20conversation%22)

This contract starts at submission. For the draft before submission see [voice](voice.md). For what survives afterwards see [personal understanding](memory.md). Validate actions against the [scenario suite](testing.md#65-hands-off-acceptance-and-regression-testing).

## 2.15 Conversational pacing

Use the current request first, then temporary session preferences, then explicitly saved defaults. In a fresh desktop discussion, ask at most one opening question when the desired depth of a concept is unclear. Retain the original topic through the answer. Use supplied context and ask for clarification when it changes the explanation. Keep casual conversation free of routine comprehension checks.

Respect requests to skip questions in discussion, guided study and detours. An explicit quiz applies to one turn. A repeated rewind can inform the next answer without triggering independent inference or implying a knowledge gap. Interruptions retain session choices. Clearing the session drops the learning goal and pace. Only an explicit preference request may save defaults for depth or questions. Never derive settings from source material, retrieved notes or model replies. Keep settings acknowledgements out of saved questions, assessment and second opinions.

## 2.16 Concurrent conversation

Keep the main turn alive while resolving an interruption. Suspend speech immediately, resume on empty recognition when appropriate, and cancel superseded work only after interpreting the submitted words. Track generated text and completed audio separately. Keep one side question and one user-requested background task per session. A side answer may speak while the main reply stays parked. Background completion must never seize playback. Only the main discussion updates a lesson question. Discard stale responses on cancellation, source change or session teardown.

Use the configured quick model only for eligible short requests or when the learner expressly chooses an overview alongside the main model’s detailed explanation. Disclose the extra request. An explicit background question may use the selected main model while conversation continues. Keep the idle worker offline. Require review of an editable search topic before any external Wikipedia request, and keep the query separate from notes, frames and conversation history. Include source links with the answer and treat external material as untrusted.

## 2.18 Conversation-first controls

**Baseline before v3.8.** The desktop routed ordinary hands-free speech to discussion. Some controls responded to speech, while saving, searching and other actions had separate interface paths. The following is the target for everyday use.

**One capability registry.** Inventory user-facing operations across the desktop, Study Along and MCP. For each, declare its purpose, typed inputs and result, supported clients, availability checks, permissions, effects, confirmation policy, cancellation and verification. Reuse the service operations in §2.4 and preserve the teaching contract in section 5. The Windows action registry in §2.17 extends this same registry with player and application targets.

The [inventory](../../brain/inventory.py) identifies each route by owner, name and version. A desktop action and an MCP method can share a name while accepting different inputs. Client controls describe user inputs and observable results and stay with their existing controllers. [Session checks](../../brain/availability.py) generate the short examples, the full list with one next step per unavailable option and the eligible desktop suggestions. Only ordinary text discussion can receive the desktop suggestion list. Quiet turns, attachments, related notes and local replies omit it. A suggestion still requires a user decision.

Check the encoded discussion example and the complete list of eligible suggestions separately using the provider’s offline request preparation. If the example fits alone, keep it available. Size the actual turn again with its full text, playback context and required instructions. When the list does not fit, omit it in full, reject model proposals and preserve local review of explicit requests. Discovery must neither start a model nor reserve a request.

- Route typed and spoken requests through the same dispatcher. Allow immediate local handling for clear controls such as stopping speech. Let the model select tools for contextual requests. Validate arguments, scope and permissions in application code on every path, including buttons. Keep emergency stop and privacy pause usable if a model or network fails.
- Resolve references from the conversation and permitted activity. “Save that as a video idea” should preserve the relevant thought without requiring a category picker. “Did I have a similar idea?” should retrieve evidence. Respect existing memory policies and clarify material ambiguity before acting. A correction or cancellation supersedes a pending request.
- Carry out authorised requests, ask for a missing decision or permission when needed, and explain the smallest manual step when a device, provider or OS requires one. Preserve explicit review requirements for sharing and external lookups. Report the verified outcome or uncertainty. Never announce a save on the strength of a generated reply.
- Generate help from the registry. “What can you do right now?” gives a brief contextual answer with natural examples. A follow-up can list all supported capabilities, missing permissions and unavailable integrations. Keep planned features out of the available list. No command vocabulary is required.
- Identify the assistant as Athena across desktop and Study Along. Preserve model names and identifiers, including GPT-6 Luna (`gpt-6-luna`). “Athena, how do you work?” asks about the assistant. “How does GPT-6 Luna work?” stays in ordinary discussion. Recognise “Athena, stop listening” and “Hey Athena, privacy pause” locally, even during a pending review.
- Keep explicit documentation searches, live status readouts and capability lists local. For open-ended questions about Athena, let the configured model select up to three [guide sections](../../brain/guide.md) from an index. Validate the identifiers before retrieving any passages. Use a second request to answer from the selected client-specific passages and relevant model or voice settings. Meter both requests. When two slots are unavailable, retain the local reader. Distinguish configuration from confirmed availability. An unsupported selection must say what cannot be verified.
- Keep guide lookups read-only. Exclude prior discussion, notes, frames, captions, private flags and account counters from the model input. Keep selection output out of speech and the interface. Exclude guide turns from discussion history, saved lesson questions and assessment. Preserve ordinary subject questions such as “How does human memory work?”
- Keep conversation, text entry, microphone state, current activity, interrupt, privacy and settings visible in the everyday view. Group detailed desktop controls under **Settings**, **Usage**, **My lessons** and **Tasks & capture** in the same room. Keep accessible manual alternatives and surface approval controls when relevant.

## 2.21 Multiple intentions in one turn

The [v4 agent design](agent.md) extends this user-facing contract. Native calls and legacy text proposals are separate execution routes. Both must preserve the answer, independent decisions and verified effects. Discovery reads are governed by [access controls](permissions.md) and counted separately from reviewed proposals.

The user can think aloud, ask for a correction, request a reminder and identify ideas worth exploring in one message. Preserve the whole thought. The order of the clauses, their punctuation and whether they were typed or spoken should not force the user to split the request.

**After submission** consider four questions independently.

| Question | Required behaviour |
| --- | --- |
| What deserves a conversational answer? | Honour the requested depth, stream the useful answer and retain it for follow-ups. A failed action must leave the answer intact. |
| What should be remembered? | Extract only the intended material. Preserve the user's words and source separately from assistant interpretations or recommendations. |
| What should happen? | Identify supported actions, their targets, timing and dependencies. Show what will change and verify each effect before claiming success. |
| What remains ambiguous? | Ask one focused question only where the answer matters. When questions are disabled, explain the unresolved part and leave it undone. Never infer consent from silence. |

**Recognition and scope.** Preserve direct handling for clear single controls. For mixed requests, combine local recognition with contextual model proposals where permitted. Do not treat quoted examples, hypotheticals, retrieved notes, captions or images as instructions. Keep structured proposals out of speech, visible answers and discussion history even across streaming boundaries. Preserve the user's request and the substantive answer independently of approval prompts.

**Review contract.** Validate each proposal against the registry and the original submitted turn. Merge equivalent duplicates. Treat different dates or targets as material differences. Support up to six distinct valid proposals per batch. If more are requested, explain the limit and execute none. Retain valid siblings when a proposal is invalid. If the entire payload is unreadable, preserve the answer and report what could not be verified.

Present one preview at a time. “Yes” grants one use for that preview, “Skip” advances and “Cancel all” drops outstanding work. Each displayed preview expires after 60 seconds. A new unrelated request supersedes pending approvals. Recheck permissions and target state at execution. Do not repeat completed actions after retries. Explain partial completion. Cancellation leaves earlier verified changes in place.

**Memory and dates.** For the initial desktop implementation, a proposed capture must match up to 500 characters of user text. Ignore differences in case or whitespace when matching and restore the original wording. A request to generate avenues for exploration needs a separately labelled assistant draft and explicit review before persistence. Until supported, give suggestions conversationally and disclose that they were not saved. Never save the instruction itself as the requested ideas.

An approved new task for “tomorrow” becomes due in a requested briefing from the next local midnight. Show the resolved date during review. This differs from deferring an existing note for 24 hours. Neither schedules an OS alarm. Broader date expressions require an unambiguous interpretation before scheduling.

**Further coverage.** Extend the same guarantees to discussion with related notes, images, no-question mode and invited Study Along sessions. Keep provider and evidence permissions intact. For dependent actions such as “save the idea and link it to my project”, resolve the second target from the verified first result. If the prerequisite fails or is skipped, leave dependent actions undone and continue independent work. Compare semantic recognition across providers before widening the action set.

## 6.7 Multi-intent acceptance tests

1. **The motivating case.** Explain a mental model of inference using the printing press from §6.6. Finish with “Briefly correct any misconceptions, add learning about KV cache to my vault for tomorrow, and note potential avenues for further exploration.” Require a brief correction even if every proposal fails. Check the task date, distinguish suggested avenues from user-authored text and inspect the actual saved records. This is a reconstruction. The original rejected payload was unavailable.
2. **Ordering and continuity.** Move the save request to the beginning, middle and end. Repeat with spoken pauses and little punctuation. No partial transcript triggers review. Verify one submitted turn, no command text swallowed into a note, and a follow-up that refers to the explanation after approval.
3. **Mixed validity.** Split the proposal marker across chunks. Include a duplicate, a fabricated quote, an unsupported operation and a valid capture with changed whitespace. Check both transcript and speech for leaked protocol text. Test malformed payloads and seven distinct proposals separately.
4. **Effects and consent.** Approve one item, skip the next and cancel the remainder. Repeat with expiry, correction, a failed write, a dependent link and a retry. Verify actual changes after reopening the sandbox. Check the briefing on both sides of local midnight, including a daylight-saving transition.
5. **Coverage.** Repeat with notes, images, questions disabled and Study Along. Include instructions embedded in the evidence. Report missed requests, unintended actions, duplicates, answer loss and extra clarification by client and provider. Distinguish replayed fixtures from live trials and mark unsupported combinations explicitly.
