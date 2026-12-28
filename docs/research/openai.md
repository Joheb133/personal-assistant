# Can Luna use tools through the existing ChatGPT connection?

**28 December 2026 · Interface review at `2decaa9`.** The documented path is plausible. A successful two-request exchange on the selected account is still an open question. This investigation used published documentation and source inspection only.

## Where the current client stops

[Authentication](../../brain/plan_auth.py) already requests plan access. [PlanChat](../../brain/plan_chat.py) builds a streamed, stateless Responses request with instructions, recent messages and the current question. It reads text and refusals. A successful turn consisting entirely of function calls would currently be treated as missing text. [Client proposals](../../brain/client_actions.py) instead extract a small review queue from model text. The [stdio server](../../brain/mcp_server.py) serves a different client. Registering a Python method there does not put a callable tool into a Luna request.

The [plan documentation](https://developers.openai.com/siwc/token-sharing-open-source) describes this path for open-source and locally hosted tools. The user authorises eligible inference against their plan. This gives Jarvis no ChatGPT history or implicit personal context. [Account and session boundaries](https://developers.openai.com/siwc/token-sharing-open-source/profiles-and-sessions) and [usage disclosures](https://developers.openai.com/siwc/ui-ux-guidelines) still apply. Keep paid API use disabled by default. A plan request can consume allowance or credits.

## What we can rely on, subject to a probe

The [ChatGPT plan preview limits](https://developers.openai.com/siwc/token-sharing-open-source/preview-limitations) take precedence over general API examples. Recheck them before live trials.

| Concern | Consequence for the Windows client |
| --- | --- |
| Local function calls | Offer a small namespace containing typed functions. Another documented option is an `additional_tools` input item. Avoid assuming flat tool definitions work. Jarvis validates each request, runs local code and sends only a permitted result. |
| MCP and desktop access | Hosted MCP, native computer use, file search, Code Interpreter and Responses `tool_search` are unavailable here. A trusted local MCP client can still translate selected capabilities to functions. Keep device capture and speech local. |
| HTTP continuity | Use `store: false`, `stream: true`, an input array and instructions or developer messages. Supply the necessary history explicitly. Omit `previous_response_id`, `conversation` and `background`. Resume from local state. |
| Limits | Fields including `max_tool_calls`, `max_output_tokens`, `temperature`, `metadata` and `truncation` are unsupported here. Bound input, requests, local effects, elapsed time and buffered output in the application. Cancelling a stream cannot guarantee a server-side charge or token ceiling. |

[Luna's model card](https://developers.openai.com/api/docs/models/gpt-6-luna) documents function calling. The [account-specific catalogue](https://developers.openai.com/siwc/token-sharing-open-source/models-and-inference) supplies selectable slugs. Neither establishes that this exact client, workspace, model and request shape will complete the exchange.

## First experiment, after authorisation

1. **Offline first.** Replay a synthetic function-only completion, mixed text and calls, duplicate events, refusal, malformed JSON, unknown namespace, cancellation, timeout, missing final event and a second unexpected call. Require zero execution before a validated completion and no duplicate effect. Compare the exact outgoing field names against the plan restrictions. Use no account material.
2. **With explicit permission**, check the selected signed-in catalogue and scope. Use a disposable fixture, one namespaced read, two inference requests at most, no automatic retries and no paid fallback. Ask a question whose answer depends on a randomly generated fixture value kept out of the first input. Do not force tool choice. Record a skipped trial if permission or a suitable model is unavailable.
3. **Request one.** Collect streamed items by output index and identity. Wait for `response.completed` and reconcile the final items. A complete `function_call` with a known namespace, name, arguments and fresh `call_id` may proceed through local policy. Text, deltas and argument-complete events alone never trigger execution. No call is a useful negative result. Distinguish model choice from transport rejection.
4. **Request two.** Retain the required first-turn input and typed output sequence, pair `function_call_output` with the original `call_id` and supply the permitted fixture result. Preserve required reasoning items in memory only, using the documented encrypted form where required and supported. Stop if that replay is unsupported or conflicts with revocation. Never reconstruct private reasoning. See [function calling](https://developers.openai.com/api/docs/guides/function-calling) and [stateless reasoning](https://developers.openai.com/api/docs/guides/reasoning).
5. **Pass condition.** Exactly one admitted local lookup, an answer containing the correct unseen value, a completed response and no other invocation or disclosure. Keep sanitised event kinds, counts, timings, usage when returned and failure category. Exclude credentials, item bodies, opaque replay data and raw responses. A single pass proves transport feasibility only.

Treat missing permission, unsupported fields, model unavailability, service failure and plan exhaustion separately using [documented recovery behaviour](https://developers.openai.com/siwc/token-sharing-open-source/errors-and-recovery). Preserve existing conversation when available and local stop, replay and cancellation throughout. Never silently change account, model, route or spending. Do not use prompt-encoded commands to bypass a rejection.

## What would we gain by adopting a runtime?

- **Direct Responses first.** Keeping the current transport isolates one change and leaves speech, approval and revocation under the same owner. We pay for the stream parser, continuation, tool loop and compatibility tests ourselves.
- **OpenAI Agents SDK for Python.** The [MIT SDK](https://github.com/openai/openai-agents-python) supplies a [runner](https://openai.github.io/openai-agents-python/running_agents/) and [tools](https://openai.github.io/openai-agents-python/tools/). A turn limit alone cannot bound the number of dispatched functions. Inspect the wire format, authentication and cancellation on the same fixtures. Disable [tracing and export](https://openai.github.io/openai-agents-python/tracing/) before feeding even test data to a candidate. Do not assume plan compatibility from general Responses support.
- **Codex app-server.** [OpenAI documents a plan configuration](https://developers.openai.com/siwc/token-sharing-open-source/codex-app-server) using a local stdio process and HTTP streaming. The [Apache-2.0 implementation](https://github.com/openai/codex) provides [local threads, resumption, turn events and interrupt](https://developers.openai.com/codex/app-server/). This is attractive for an isolated project worker. Shell, MCP servers, persisted sessions, credentials and child agents introduce separate authority and deletion paths. Check the effective tool list for unsupported search. With the documented environment-key setup the host renews credentials and restarts the server before resuming. Require an isolated profile, no credential inheritance by tools, policy parity and a tested purge path before any use.

Compare the smallest viable implementation with the [open-source shortlist](runtimes.md) on identical inputs. If the direct exchange fails, diagnose that boundary first. Changing orchestration libraries cannot grant account access.
