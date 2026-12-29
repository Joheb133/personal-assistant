# Athena · Personal assistant

Windows prototype. Install the [Python and Electron dependencies](#reproduce) before running the Windows desktop launchers. Keep vaults, recordings and credentials outside this public checkout. Use synthetic data for issues and pull requests.

Open [Start Assistant.cmd](Start%20Assistant.cmd) and ask Athena **“What can you do right now?”** Type and press Enter, or choose a listening mode under **Voice**. To wake Athena by name, choose **Settings → Wake phrase → Use Athena**. Turn on the matching listening mode, click the microphone and say “Athena” or “Hey Athena” on its own. Wait for “Yes?” before asking. Saved phrases stay as they are. Try “List capabilities” for a longer list or [ask Athena about the app](docs/LIVE.md#ask-athena-about-the-app). The assistant keeps your Markdown vault and learning history on this computer.

**Check it automatically.** [Test Assistant.cmd](Test%20Assistant.cmd) runs a short offline check with disposable users. The [testing guide](docs/SIMULATION.md) covers longer conversations, simulated months of vault changes and [voice trials](docs/VOICE-TRIALS.md). No account, microphone or personal notes are needed for the default check.

**Learn from a course.** [Set up Study Along](docs/STUDY.md#setup-and-removal), invite it into a captioned lesson and select **Read aloud** and **Hands-free** with headphones. Try “Quiz me on this part”, “My answer is…” and “Back to the lesson”. [Quick practice](docs/STUDY.md#practise-a-lesson-topic) leaves your schedule alone.

**Try it yourself.** [Try Assistant.cmd](Try%20Assistant.cmd) opens a practice session with temporary notes. It uses local Ollama when installed. Without it, you can still explore local controls and preview lessons. Closing discards the practice vault and wake phrase changes. Saved device and voice choices are shared with Study Along. Use **Start Assistant.cmd** for the selected discussion model and real Windows integrations. Study Along and T3 use the regular vault even during desktop practice. The [optional testing brief](docs/TEST-BRIEF.md) focuses on your headset and teaching experience.

## Picking up development in a new thread

Start with the [current handoff](docs/STATUS.md#handoff-for-the-next-session) and [vision](docs/VISION.md). Use the [specification index](docs/SPEC.md) to open the relevant domain. Each domain links to its GitHub issues. Check the working tree and recent commits for changes since the checkpoint.

[Open work](https://github.com/Joheb133/personal-assistant/issues) · [P1](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3A%22priority%3A%20P1%22) · [Bugs](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3Abug) · [Research](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3Aresearch) · [Validation](https://github.com/Joheb133/personal-assistant/issues?q=is%3Aissue%20is%3Aopen%20label%3Avalidation)

| Question | Where to look |
| --- | --- |
| What is the assistant meant to make easier? | [Vision](docs/VISION.md) |
| Where is the project going? | [Roadmap](docs/ROADMAP.md) and [proposed v4 architecture](docs/ARCHITECTURE.md) |
| What can we reuse and what still needs a trial? | [Architecture research](docs/research/README.md) |
| Can GPT-6 Luna solve a new goal by combining tools? | [Phase 4 pilot results and offline reproduction](docs/research/pilot.md) |
| How does the user prefer to learn, interact and work? | [Preferences](docs/PREFERENCES.md) |
| Why was this approach chosen? | [Engineering decisions](docs/DECISIONS.md) |
| What must the system do and how is it evaluated? | [Specification](docs/SPEC.md) |
| What works, what failed and what still needs evidence? | [Implementation status](docs/STATUS.md) |
| How do I pick up work and record the result? | [Project workflow](AGENTS.md) |
| How are changes reviewed, released and reversed? | [Branches and releases](docs/DEVELOPMENT.md) |

When finishing a milestone, update the affected guides with durable changes. Keep personal notes, account details and private test recordings out of the repository.

## Choose a model

In a regular session choose **Settings → Assistant models** or click the model below the question box. [Assistant Models.cmd](Assistant%20Models.cmd) opens the same Electron controls on their own, even if the configured provider won't start. Choose **Continue with ChatGPT**, approve access in your browser and select a main model and optionally a quick model. **Test and use** sends a short check to each distinct selection. Use **Load models** to change models later or **Use local Ollama** to switch back. Restart Athena or begin a fresh Study Along invitation for the new default.

The ChatGPT option uses your plan allowance or credits. Discussion sends the submitted question, recent turns and relevant source context to OpenAI. Frames require explicit selection for each turn. Enabled memory excerpts and the sources of a requested experiment draft also go to the model. Audio, indexing, the vault and idle work stay on your machine. See [provider controls and tests](docs/LIVE.md#chatgpt-plan).

## Keep talking while Athena works

- During an answer, say “While you're thinking about that, what does attention mean?” Ask the side question, then say “Go on” to return to the original explanation.
- Try “Think about how to practise backpropagation in the background.” Keep talking, then ask “What did you find?” **Tasks & capture → Tasks → Results** on desktop and the background card in Study Along show the answer silently.
- With a second model selected, **Brief + detail** sends a standalone question to both models. It uses two requests. You get a short overview and can open the detailed explanation when ready.
- On desktop, **Tasks & capture → Tasks → Review Wikipedia search** lets you review a public topic before sending it to English Wikipedia. Say “Approve this search” to use the reviewed topic. The selected main model summarises up to three introductions with links. [Controls, privacy and limitations](docs/LIVE.md#side-questions-and-background-tasks)

## Talk to the assistant

Open **Start Assistant.cmd** or an invited Study Along session. Use headphones, turn on **Read aloud** and choose the mode ending in **+ follow-ups**. In the study room click the microphone to start. Say your [wake phrase](docs/LIVE.md#voice-modes) (“Hey Jarvis” by default), wait for “Yes?” and ask your question. You can interrupt or follow up without repeating the wake phrase during the conversation window. On desktop, **Interrupt** cancels the current turn. Say “Stop listening” or press **Ctrl+Shift+M** in the main window to turn off the microphone. In Study Along, use **Interrupt**.

Try “How does compound interest work?” Athena starts with the explanation. If it pauses before a separate example, say “Go on” for the next part or “Read the rest” to finish. The full answer stays on screen. “I’m tired, no questions tonight” skips check-ins. “Conversation mode” keeps discussion continuous. [Conversation settings and examples](docs/LIVE.md#conversation-settings)

Need a moment to think? Choose **Audio settings → Pause before sending → Relaxed**. If your headphones drop out, reconnect and say “Resume speech”. “Repeat the last two sentences” and “Repeat the part about keys” replay the latest answer locally. [Speech controls and timing](docs/LIVE.md#speech-controls)

Both clients start with the microphone off. Microphone transcription and speech synthesis run locally. In **Audio settings**, choose a speaking voice and use **Save and test output** to hear it. If Study Along was already installed, reload the extension and refresh the source tab. [Voice setup and measurements](docs/LIVE.md) · [Improvement ideas](docs/IDEAS.md)

### Pick up a lesson tomorrow

Open **My lessons** to preview a task, interest or note with lesson history. Choose **Manage lesson evidence** for private mode or to opt into reviewing new tasks. On a subject, **Use last discussion** lets you keep your own example, an open question and feedback you checked. Return to the same subject to [record a change of mind](docs/LIVE.md#follow-a-change-of-mind) or inspect **History** locally. Review the [lesson preview](docs/LIVE.md#lessons-from-saved-tasks) before choosing whether to share it once with your selected model.

## Watch a video or read together

1. **Once on this PC**, open `chrome://extensions` in Chrome or `edge://extensions` in Edge. Enable **Developer mode**, choose **Load unpacked** and select [the browser folder](browser). Set up the Windows bridge before use. You can leave the desktop app closed.
2. Open a YouTube course of your choice or a wiki article. Press **Alt+Shift+J** or click **Study Along** in Extensions. Check the title and click **Follow along**.
3. Keep watching at any speed including 1.5×. Turn on captions if available. Scrub back if needed. Press **Alt+Shift+Q** in the source tab or **Speak** in the panel to pause and ask one question. You can also type “What did he mean by that?” and press Enter. Enable **Read aloud** for spoken replies.
4. Choose **Stop** when done. Reopen the same source, invite the assistant again and choose **Return there**. In T3 you can ask “Where did we get to last time?”

No separate notes are required. If you skip to a section the assistant hasn't heard, play a little of the lead-in or paste a timestamped transcript when starting. See [Study Along](docs/STUDY.md) for what gets saved, how to forget it and how to get better answers when scrubbing.

### Try these during a lesson

- **“Where were we?”** recalls your question and its original moment. Choose **Keep open** if you want to return later, **Replay** to hear the lead-in or **Try an example** for practice. “We figured that out” retires the question.
- **“Hang on. What’s a derivative?”** pauses the lesson for a teaching detour. “OK, back to it” restores the previous mode and playback speed with a short replay, even after a restart.
- **“What can I build with this?”** looks for a connection to a saved project or idea. A match produces one ten-minute experiment with both sources. The draft button identifies which provider receives the two sources. On desktop, ask “Suggest an experiment”.
- **“Take this to T3”** opens an editable prompt for the last completed question. Review it, copy it yourself and paste it into T3. The second opinion comes back to the panel for review if the return tool is connected.
- **Review speech before sending** lets you correct a question without losing your place. Add technical names under **More options**. Preloading the local text model on speech is optional.

After updating, reload Study Along in the browser's extensions manager, refresh the lesson tab and relaunch any running desktop client.

## Start on this PC

Double-click **[Start Assistant.cmd](Start%20Assistant.cmd)** for the [Athena study room](docs/LIVE.md#athena-study-room). Type a question or choose a listening mode and click the microphone. **My lessons** opens your subjects. **Usage** shows ChatGPT request counters for this desktop session. All three desktop launchers require Electron. If it is missing, run `npm ci --prefix desktop` from the checkout and retry. [Startup help](docs/LIVE.md#startup-help)

The launcher starts the Windows client and idle worker. Local mode starts loopback-only Ollama when the portable runtime is installed. With no runtime or selected plan, local tools and lesson previews still work. Microphone and window capture start off.

- “Find my notes about filming seasonal changes” searches saved memories and configured legacy notes. Or describe a project and ask “Did I have a similar idea?” Then “Read the first result” opens the match in the conversation.
- “Save that as a video idea” uses the recent conversation. “Give me a briefing” collects recent work, suggestions, interests and study topics. After saving an interest, “Start learning that” asks to add it to the study agenda.
- In desktop discussion, combine questions and requests such as “Explain the solar wind. Save a task: study auroras tomorrow. Find my notes about magnetism.” Review up to six actions one at a time. **Yes** approves only the current action, **Skip** moves on, and **Cancel all** drops the remaining requests. Each preview expires after 60 seconds. Check the date on the preview. Scheduled tasks appear in the briefing from local midnight. A standalone task can currently [lose its date](https://github.com/Joheb133/personal-assistant/issues/2). No OS alarm is set.
- “Read your answers aloud” and “Speak a little slower” adjust the session. Use **Shift+Enter** for a new line. Choose **More actions** (+) beside the question for dictation, saving, search or related notes. Playback controls appear above the question. Use **Settings** for models and audio and **Tasks & capture → Window** for a selected app. [Voice and conversation](docs/LIVE.md)
- With the intended app in front, say “Watch this game”. Later, ask “What just happened?” Focus Athena and scroll through the proposed excerpt before saying “Use this once”. “Stop following” clears the buffer. Press **Esc** in the client to pause everything and clear the session. [Windows replay and privacy](docs/WINDOWS.md)
- “Skip this song” works independently of screen capture when the player exposes Windows media controls. If there are multiple possible players, specify which one.
- In local mode the launcher uses Qwen3 8B for text and Qwen3-VL 2B for images. To pin one local model use `.\.venv\Scripts\python.exe -m brain.desktop --model qwen3:4b --worker`. Omit `--worker` to skip idle processing. The launcher uses the local model files already provisioned under `data/worker`. [Worker and model details](docs/WORKER.md)

## T3 and MCP

The existing server command is `.\.venv\Scripts\python.exe -m brain.mcp_server`. Start a fresh T3 session to pick up server changes. If a client holds an older process open, reconnect the MCP server. This build exposes 23 tools. T3 controls authentication and what the assistant sees. The configured conversational provider receives prompts and returned tool data. The local service cannot independently observe chats or infer memories from turns a client never sends.

| Request | Tools |
| --- | --- |
| Save an interest, quote, decision, idea or question | `capture_memory` with the original wording, kind, source locator, motivation and optional retry key |
| Find something vaguely remembered | `recall`, then `read_memory` using a returned reference |
| Resume a shared course or article | `recent_activities` for the return link, detour and question, then `update_question` for explicit feedback |
| Answer a reviewed Study Along prompt | `return_study_answer` with its short-lived code, answer, source and uncertainty |
| Revisit unfinished work | `get_briefing` can surface one weekly item. `weekly_action` handles continue, later or drop |
| Connect a topic to a project | `suggest_experiment` with a topic or source reference, then `record_feedback` |
| Start studying a saved topic | `start_learning`, then the existing study agenda and review tools |
| Resume a project | `get_briefing` with a project reference. Link updates with `capture_memory(links=[...])` using kinds such as decision, progress, blocker and next_action |
| Explore connections | `suggest_connections` and `record_feedback` for accept, dismiss, snooze or pause |
| Correct, link, defer, archive, forget or exclude | `revise_memory` with a qualified reference and optional revision check |
| Rebuild personal or teaching indexes | `reindex_memories` or `reindex_vault` respectively |

## Data and privacy

- Set `AI_TEACHER_VAULT_PATH` for the primary vault and `AI_TEACHER_DB_PATH` for its dedicated SQLite database. Managed Markdown lives in `memories/`. Exclusions and feedback live in `_assistant/preferences.md`. Back up the entire vault. Original teacher folders and review records retain their existing formats.
- Configure legacy roots in a JSON object mapping alias to absolute path in `<db filename>.legacy.json` beside the database. The environment variable `AI_TEACHER_LEGACY_VAULTS` overrides that file. Set it to `{}` to disable legacy access. This PC's ignored local configuration maps only `ideas` to the old Ideas folder. Legacy notes are indexed locally on first access. A legacy reference uses the relative path, so a renamed file is a new reference. Excluding a note leaves its original in place.
- `<db filename>.memory` contains a disposable plaintext copy of searchable material and vectors. `<db filename>.jobs.sqlite` stores queue state. Keep them private. Forget removes managed content and invalidates derived results. It cannot revoke previous chats, independent copies, backups or content already delivered to other services.
- The worker processes local jobs while the machine is awake and idle. T3 captures queue templates by default. Set `AI_TEACHER_LOCAL_MODEL` in the capturing process to opt into model jobs. Desktop captures select Qwen3 4B in local mode. ChatGPT mode runs template jobs only and leaves Ollama jobs queued. Suggestions appear in the briefing. No external notifications are enabled.

## Reproduce

Start in a fresh Windows checkout with Python 3.11+, Node.js 22.12+ and npm. The npm step installs Electron and the desktop assets in this checkout.

```powershell
python -m venv .venv
npm ci --prefix desktop
.\.venv\Scripts\python.exe -m pip install -e ".[test,semantic,live,voice]"
.\.venv\Scripts\python.exe -m brain.retrieval
.\.venv\Scripts\python.exe -m brain.course_audio
.\.venv\Scripts\python.exe -m brain.voice
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m scripts.benchmark
```

The embedding setup downloads verified weights once. With no weights, keyword and link search still work. Portable Ollama and its models are machine-local and excluded from Git. For discussion with an existing local server, see [Ollama setup](docs/LIVE.md#discuss-a-diagram). For desktop development, use the [hidden smoke test](docs/SIMULATION.md#hidden-desktop-checks). See [the spec](docs/SPEC.md), [retrieval measurements](docs/BENCHMARK.md) and [implementation status](docs/STATUS.md).
