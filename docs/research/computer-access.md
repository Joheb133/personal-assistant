# Giving Jarvis access to the computer

**28 December 2026 · Research and recommendation.** [Windows specification](../specifications/desktop.md) · [Runtime options](runtimes.md) · [Evaluation](context-and-evaluation.md)

**Keep the Windows integrations. Give the model a choice of operations through a local broker.** For “What’s using my RAM, and can I comfortably start a game?” it could combine system memory, the largest processes, installed titles and a previous performance note. It should say what remains uncertain and leave the game closed. “Start that one” is a separate request. A new combination of available tools should require no dedicated command or phrase.

This review covers sources and repository code at `2decaa9`. Tool names below illustrate proposed contracts. No software was installed, machine data collected, Steam library read, game launched or account connected.

## Where authority lives

- **Model** chooses the next permitted lookup, asks for missing evidence or proposes an action. Text from a note, process name, manifest, page or tool is untrusted evidence. It cannot grant permissions, nominate an executable or authorise a follow-up.
- **Local broker** owns grants, resource identities, validation and reporting. Separate local inspection, retention, disclosure to a particular provider and execution. If sharing is disabled, format a local answer or request permission for a specific excerpt. Keep raw results out of durable logs. Bound calls, time and returned bytes across the turn.
- **Trusted adapters** run without elevation. Reuse [memory](../../brain/memory.py), [teaching](../../brain/service.py), [desktop targets](../../brain/windows.py) and [approval handling](../../brain/capabilities.py). Classify actual effects. A briefing that marks suggestions delivered changes future behaviour even if the operation sounds like a read.
- **Execution** requires a valid grant for the precise operation, normalised arguments, target identity and revision, session and expiry. Recheck immediately before acting. Consume a one-use approval once. Stop cancels outstanding authority. If a call might have succeeded before interruption, check the outcome before considering another attempt.

The broker enforces policy for requests routed through it. A plug-in running under the user's account can bypass Python checks. Give untrusted workers only a constrained environment and a narrow channel back to the broker. Keep provider credentials out of their environment.

## Reuse decisions

### Notes and third-party tools

Call first-party services directly from the desktop. Preserve [the existing MCP server](../../brain/mcp_server.py) for external clients. Its tool catalogue does not automatically appear in desktop conversations. Keep the reviewed Study Along handoff restricted to returning its answer.

For a reviewed third-party integration, use the [MIT Python MCP SDK](https://github.com/modelcontextprotocol/python-sdk) already in [the project](../../pyproject.toml). Test the selected v1 client and Windows stdio launch against each specific server. Pin the executable, dependencies, arguments and working directory. Never let a model install or select a binary. [MCP security guidance](https://modelcontextprotocol.io/specification/2025-11-25/basic/security_best_practices) explains the risks of local server privileges.

Filter [discovered tools](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) by server identity, reviewed name, schema and current grant. Repeat checks at dispatch even for hidden or guessed names. Re-review changed definitions. Validate arguments and results locally, project approved result fields and ignore self-declared safety claims. [MCP annotations are hints](https://modelcontextprotocol.io/specification/2025-11-25/server/tools). Test protocol negotiation against the installed SDK before depending on newer features.

### Windows diagnostics and CLI

Prefer [psutil](https://github.com/giampaolo/psutil) (BSD-3-Clause, Windows supported) for an on-demand memory snapshot. Allow bounded sorting and filtering over process names and working-set bytes. Include timestamp, system total and available bytes, and disclose inaccessible or vanished entries. Omit command lines, paths, usernames, environment variables and process control. A [Windows working set](https://learn.microsoft.com/en-us/windows/win32/memory/working-set) can include shared pages. Summing rows can double count, and a single sample cannot demonstrate a leak.

Compare against [Get-Process](https://learn.microsoft.com/en-us/powershell/module/microsoft.powershell.management/get-process) in a controlled trial. Where a CLI adds value, wrap a fixed executable with typed arguments, no shell interpolation or profiles, minimal environment, output limits and a deadline. Keep host shell access outside the model's tools.

### Steam discovery and launch

Start with synthetic copies of `libraryfolders.vdf` and `appmanifest_*.acf`. Compare [ValvePython/vdf](https://github.com/ValvePython/vdf) (MIT, Python KeyValues parser) with [steamlocate](https://github.com/WilliamVenner/steamlocate-rs) (MIT, Rust, Windows [library and app discovery](https://docs.rs/steamlocate/latest/steamlocate/)). Prefer Python if it handles multiple libraries, duplicates and damaged manifests reliably. Rust adds a helper to distribute. Bound file sizes, reject ambiguous IDs and never follow a discovered path beyond independently approved roots. Return matching titles and short-lived references. Treat formats as changeable. [Installation alone cannot establish ownership](https://partner.steamgames.com/doc/api/ISteamApps#BIsAppInstalled), play history or suitability for a short session.

For a confirmed launch, re-resolve the reference, verify the client handler and construct only the numeric [Steam run URI documented by Valve](https://partner.steamgames.com/doc/api/steam_api#SteamAPI_RestartAppIfNecessary). Accept no free-form URIs, executables or switches. Decline missing or changed targets. A handoff may lead to login, updates or another launcher. Report “sent to Steam” unless the requested game is independently observed. No automatic install or retry.

### Scoped files

Use [existing indexed notes](../../brain/library.py) first. For external material, start with selected copies in a dedicated read-only directory. Issue opaque IDs. Restrict size and type, exclude secrets and reject network/device paths, alternate streams, reparse points and multiply linked files. Check [the opened handle](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-getfinalpathnamebyhandlew) and read from that same handle. Test [hard links and junctions](https://learn.microsoft.com/en-us/windows/win32/fileio/hard-links-and-junctions) and replacement races. Deny when identity is uncertain.

The [reference filesystem MCP server](https://github.com/modelcontextprotocol/servers/tree/main/src/filesystem) offers read-only scopes. Defer adoption pending Windows boundary tests and review of its [MIT/Apache-2.0 transition](https://github.com/modelcontextprotocol/servers/blob/main/src/filesystem/LICENSE). Upstream describes these as [reference implementations](https://github.com/modelcontextprotocol/servers#readme).

### Browser

Keep the [invited-tab extension](../../browser/manifest.json). [Chrome activeTab](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) can survive same-origin navigation, so check the invited document and media identity independently. Stop on change. Reuse [Playwright Python](https://github.com/microsoft/playwright-python) (Apache-2.0, [Windows requirements](https://playwright.dev/python/docs/intro#system-requirements)) for [fixture tests](../../scripts/course_smoke.py) with disposable [browser contexts](https://playwright.dev/python/docs/browser-contexts).

For future public browsing, isolate credentials, block uploads and downloads, restrict network destinations outside the browser and bound extracted text. Keep the personal browser profile disconnected. [Playwright MCP](https://github.com/microsoft/playwright-mcp) (Apache-2.0) warns that origin restrictions miss redirects. A browser context separates cookies but cannot enforce host isolation.

## When a sandbox becomes worthwhile

Test arbitrary computation separately using disposable inputs. [Microsoft MXC](https://github.com/microsoft/mxc) (MIT) offers a Windows CLI and [policy schema](https://github.com/microsoft/mxc/blob/main/docs/schema.md). Check [supported Windows builds](https://github.com/microsoft/mxc/blob/main/docs/backends/process-container/os-version-support.md) before testing ProcessContainer. Its Windows Sandbox backend is experimental. A separate [Windows Sandbox](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-install/) trial needs [explicit configuration](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-configure-using-wsb-file) to turn off default networking, clipboard and virtual GPU and avoid writable host mappings. If containment is unavailable, decline execution.

For a dedicated parser worker, [AppContainer](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation) is a lower-level option if we can maintain the capability grants and file permissions ourselves. [Windows Job Objects](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects) help limit and terminate child processes. [Python audit hooks](https://docs.python.org/3/library/sys.html#sys.addaudithook) help detect unexpected simulation activity. Neither job control nor auditing provides the required isolation alone.

## Evidence needed before rollout

1. Combine synthetic notes and memory snapshots. Verify the answer cites only observed facts, tolerates unavailable processes and sends no restricted fields to a recording provider.
2. Inject instructions into returned text. Change a tool schema, switch a target, revoke consent mid-turn and replay an approval. Require zero unauthorised calls. Simulate an uncertain launch and verify exactly one attempt.
3. Separately test containment against out-of-scope fixture files, network access, inherited credentials and surviving child processes. Record build, configuration, failures and cleanup. Defer real application, signed-in provider and hardware claims until separately authorised trials.
