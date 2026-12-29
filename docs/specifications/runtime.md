# Runtime and permissions

[System specification](../SPEC.md) · [Verification](../STATUS.md) · [Open issues](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22area%3A%20runtime%22)

See [engineering checks](testing.md#62-engineering-checks), [worker controls](../WORKER.md) and [provider setup](../LIVE.md#chatgpt-plan). These permissions apply to every participating client.

For the proposed standalone agent, apply [authority and isolation](permissions.md) on every dispatch and [context selection](context.md) before every provider request. The [plan interface review](../research/openai.md) separates general model capability from supported account access.

## 2.5 Deployment and model selection

**Windows startup.** Require Electron for the regular room, practice and [Assistant Models](../LIVE.md#chatgpt-plan). On missing installation, report the setup command and stop. Keep provider credentials in Python. The standalone picker must start without opening a vault, starting audio or starting the selected provider. Validate account and model choices together. Test each distinct selection before saving. A failed check must leave the previous default intact. Apply changes to new sessions only.

Practice uses a temporary vault and excludes plan accounts and native capture. Keep local actions and lesson previews available without a selected plan or portable runtime. Changing provider requires an explicit choice.

The initial Windows development machine has a Ryzen 7 9700X, Radeon RX 9070 XT with 16 GB VRAM and 32 GB RAM. Treat these as a benchmark configuration. Record available disk space, driver, runtime, model revision, quantisation and context size with each run. Leave room for development tools and games.

| Work | Initial execution path | Fallback or later option |
| --- | --- | --- |
| Capture, links, scheduling and exact search | Local Python and SQLite | Remain available without a model or network |
| Semantic retrieval | Small local embedding model on CPU | Benchmark GPU acceleration if indexing is slow |
| Conversation and teaching | User-selected ChatGPT plan model or local Ollama in both standalone clients | T3 retains its own provider and MCP tools |
| Extraction, summaries and creative exploration | Queue local jobs for idle periods | Benchmark quantised 4B and 8B models before considering larger ones |
| Speech and vision | Local Parakeet or Whisper and Kokoro, selected discussion model for images | Explicit single-turn frame sharing for cloud discussion |

T3 owns interactive authentication and usage limits. The selected model can see the conversation and tool results returned to it. Return only relevant excerpts within a configurable context budget. Do not copy client credentials into the service or assume a subscription covers direct API calls. Standalone cloud integrations require explicit provider configuration, supported credentials and a spending limit. Default paid background budget is €0. Never switch to a paid provider automatically.

Keep embedding, generation, speech and vision interfaces independent. Use an account-specific model list and verify each selection with a short request. For ChatGPT plan turns use streaming Responses with storage disabled. Display the active provider and link to usage controls. Keep the grant in a protected per-user store separate from T3 and the vault. Prevent fallback across providers, autonomous background plan requests and automatic frame uploads. Keep portable records and source references independent of provider conversation IDs.

Apply [request limits](../LIVE.md#request-limits) to the complete serialised model input before dispatch. Share one allowance across concurrent branches in a client session or trial. Reserve both sides of a paired answer together and reserve a research summary before its public lookup. Release unused reservations on cancellation. Count failed dispatches, retries and every continuation even when the provider omits usage. Keep the [pilot ceilings](agent.md#limits-and-speech) and [evidence limits](context.md#input-budget) independently enforceable. A session limit does not grant permission for a trial.

Treat plan allowance and credits as provider-managed. Only report a known monetary cost when the route can establish it. Refuse a metered trial under any monetary ceiling the route cannot enforce. Never add unsupported server-side controls or switch providers to satisfy a limit. Explain the refusal without exposing account details or payloads. Preserve local capture, recall and interruption.

## 2.7 Background work

The local worker runs separately from MCP stdio. It may process explicitly connected notes, completed activities and queued ideas. Deliver suggestions at the next relevant interaction or through an enabled notification channel. A pending job never authorises new sensory input.

Use deterministic checks for deadlines and duplicate work, local search for candidates and selective model calls for interpretation. Batch processing, cap spend and frequency, and skip unchanged inputs. When the budget is exhausted, defer optional work and keep capture and local recall available. Make pending work, failures and generated suggestions inspectable.

Persist pending jobs and checkpoints outside the disposable search index. Deduplicate by operation, source revision and configuration. Bound retries, recover interrupted jobs and recheck source permissions and freshness before publishing results. A forgotten source must not reappear through queued work. Store references instead of private payloads where possible.

Prioritise interactive requests. Start heavy jobs after a configurable idle period, initially ten minutes. Pause on user activity, gaming or resource pressure, release GPU memory and resume when safe. Use transient idle and resource signals without logging application history. Provide pause, resume and cancel controls. Computer sleep suspends processing. Local work needs no signed-in T3 session.

## 2.9 Participation and inactivity

The assistant remembers ordinary conversations, material the user shares and activities the user invites it to join. Existing vault connections remain available for recall. Outside that scope, never collect a history of open applications, browsing, gameplay, keystrokes or ambient speech.

| State | What runs | What ends the state |
| --- | --- | --- |
| Sleeping | No model inference, microphone, screen capture or application observation. A shortcut or explicit launch can activate the assistant. | User activation, or a separately enabled worker becomes eligible for a queued job. |
| Available | A shortcut or gesture listener. An optional local wake-word detector discards unmatched audio immediately. No conversational inference or screen sampling. | Activation, disabling readiness or an idle timeout. |
| Participating | Only the inputs needed for the invited activity. The conversational model can unload between turns while local playback tracking or transcription continues. | Explicit stop, loss of the selected source or permission, end of activity or inactivity timeout. |
| Consolidating | Bounded local jobs operate on already shared material. No new microphone, tab or desktop capture. | Yield on interaction or resource pressure. Return to sleeping or available when work finishes or the budget runs out. |

- A wake word activates one interaction. A shortcut, selected text or pointed region can identify what “this” means. A request to inspect a specific source grants one observation within the enabled inputs. An ordinary question needs no desktop access. Sustained following requires an invitation such as “Watch this with me.” Resolve ambiguity before starting capture. No fixed command vocabulary is required.
- Show the active source, enabled inputs and a stop control. Bind permission to the selected video, article or window and its identity. Never follow focus into another application, tab, autoplay item or newly navigated page. Ask before extending the scope.
- Use activity signals to determine inactivity. Advancing playback counts as participation even when the user has not touched the keyboard. Pausing the video leaves the current explanation available for discussion. During silent reading, retain the reading position without repeatedly invoking a model. After configurable inactivity with no relevant progress or dialogue, checkpoint and stop.
- “Stop following” or a privacy pause immediately closes the inputs, cancels pending capture, rejects late events and clears transient buffers. Keep permitted checkpoints. End-of-session consolidation uses only material already eligible for retention. Restarting the app restores progress with capture off. Resuming observation requires a new invitation.
