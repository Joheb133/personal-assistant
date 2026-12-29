# Local voice and window discussion

The Windows client uses the same vault, SQLite configuration and legacy aliases as the MCP server. T3 remains a separate client. Neither client supplies credentials to the other.

<a id="luna-study-room"></a>

## Athena study room

Install the [Windows dependencies](../README.md#reproduce) once per checkout. The desktop requires Python and Electron. [Start Assistant.cmd](../Start%20Assistant.cmd) starts the room and idle worker with your regular vault. [Try Assistant.cmd](../Try%20Assistant.cmd) opens a **Temporary vault** with sample notes. Practice excludes signed-in models, internet lookups and native window access. Saved device and voice settings still apply to Study Along. Wake phrase changes in practice are temporary. Study Along and T3 keep their own sessions and regular data.

- **Study room** shows the model below the question box. Select a topic to fill in a question, then edit it or press Enter. Without a selected provider or portable Ollama, the room offers local tools. Topic cards then prepare a task for you to save. Model discussion requires a configured model. Open **Settings → Assistant models** in a regular session and restart after changing providers.
- **My lessons** or **Ctrl+K** searches saved subjects. Choose a task or interest, or a note with a reviewed discussion. Check the preview and explicitly opt into model use for that opening if desired. **Start lesson** adds the subject to the study agenda. **History** and **Use last discussion** appear on eligible subjects. Choose **Manage lesson evidence** or **Settings → Learning history** for review and privacy options.
- **Voice** starts off. Choose a mode and click the microphone. The active input appears below the listening status. Hover to read a long device name. **Review speech** lets you edit, continue or discard a spoken draft before sending it. On a narrow window, the top-right panel button reveals voice and usage. **Ctrl+Shift+M** stops listening in the focused window. **Pause all** or **Esc** also clears the current conversation and drafts. These desktop controls do not stop a separately invited browser session.
- **Session usage** counts reported input and output once. Cached input is part of input, and reasoning is part of output. A dash means unavailable. A plus sign marks a partial sum. **Usage** lists model calls and the latest reported plan windows, if provided. The desktop request cap is separate from plan quota. Counters survive **New session** and clear when the desktop process exits.
- **Tasks & capture** opens [Tasks](#side-questions-and-background-tasks) for side questions, background work and results, or [Window](#discuss-a-diagram) for invited capture. Closing the panel or minimising Athena stops capture and releases its shortcuts.

### Startup help

- **Electron missing or unable to load.** From the project folder run `npm ci --prefix desktop` with Node.js 22.12+ and npm, then retry the launcher. This also applies to [Assistant Models.cmd](../Assistant%20Models.cmd). Check the [Python environment](../README.md#reproduce) if the controller cannot start. There is no second desktop interface.
- **Disconnected.** Check the launcher for errors, close the room and reopen it. If the standalone picker disconnects, reopen **Assistant Models.cmd**.
- **No tutor model.** Without a selected plan or portable Ollama, you can still save, search, preview lessons and use [local help](#ask-athena-about-the-app). For model discussion, configure a provider in a regular session. If the selected account prevents startup, use the standalone model picker to reconnect or switch to local mode. If an account has changed, choose **Refresh accounts**, select the account and **Load models** again.
- **Settings didn't take effect.** Check the model below the question box. Changing the default applies to a new desktop process or Study Along invitation. **New session** clears the discussion within the existing process.

For development, use the [headless and offscreen checks](SIMULATION.md#hidden-desktop-checks).

<a id="ask-luna-about-the-app"></a>

## Ask Athena about the app

Athena is the assistant. The model name below the question box, such as **GPT-6 Luna** (`gpt-6-luna`), identifies the discussion model. In Discuss, type or say “How do you work?”, “How do I start a lesson?” or “How do you decide what to remember?” Try “Which model are you using?” to check the session selection. “What tools can you use?” checks availability again in the current client.

For a question like “Does Athena start speaking before the reply is finished?”, Athena can use **up to two model requests**. First the configured discussion model sees the question and a short index. It selects up to three sections of the [bundled guide](../brain/guide.md). Then it answers from the question, selected passages and relevant model or voice settings. Only the answer is read aloud. In a plan session these requests go to ChatGPT and appear under `guide` in usage. The lookup excludes previous turns, personal notes, frames and course material.

If an app question goes to ordinary chat, start it with “About Athena,”. For a local lookup, try “Search your docs for TTS”. This and direct readouts like “What are your settings?” use no model calls. The local reader also works when there is no configured model or fewer than two requests remain. It matches words and can miss the intended topic. The guide covers selected topics and can't inspect source code or confirm a configured model is online.

## ChatGPT plan

In a regular session click the model below the question box or choose **Settings → Assistant models**. [Assistant Models.cmd](../Assistant%20Models.cmd) opens the same Electron picker without starting a discussion, opening the vault or using the microphone. Choose **Continue with ChatGPT**, approve the plan grant in your default browser and select your model. **Test and use** sends one short prompt per distinct model and saves the selection only after successful checks. This consumes plan usage. Restart Athena or begin a fresh Study Along invitation. [Manage usage](https://chatgpt.com/settings/usage) lets you check limits and control access. See [OpenAI's sign-in guide](https://developers.openai.com/siwc/token-sharing-open-source) for eligibility and registration.

**Live usage.** The desktop session summary and Study Along's expandable counter show dispatched requests against the app's local cap. The separate quota line shows the latest primary and secondary percentages only if the response carries Codex usage headers. These windows may include other activity. Use **Manage usage** for the authoritative account view. No polling, sign-in or extra inference is triggered by opening the counters.

On desktop, **Usage** lists model, branch, tokens and timing for each call. **Copy counters** copies session data as JSON. A cancelled request may consume quota without returning counts. Tracking is in memory for this client session and excludes prompts, replies, credentials and vault data. It does not collect usage from independent T3 threads.


- Use **Load models** for an existing account or **Continue with ChatGPT** to reconnect. Select **Add a ChatGPT account** before signing in to a different account. **Sign out** removes its tokens and attempts remote revocation. Check ChatGPT settings if remote revocation fails. The encrypted registration and stable host ID remain for reconnection. Credentials use Windows DPAPI under `%LOCALAPPDATA%\Jarvis Study Along`, outside the vault.
- **Use local Ollama** restores local discussion. Changing the selection requires new sessions. The app checks the selected account and model again before sending. Interrupt to stop an in-flight turn. There is no automatic failover. Practice mode and the default browser smoke test disable internet lookups. Ollama users can explicitly approve a Wikipedia search unless `AI_TEACHER_LOCAL_ONLY=1`.
- Plan requests use streaming Responses with `store: false`. This disables server-side conversation storage for continuation. It does not imply zero provider retention. The app supplies recent turns, relevant context and selected images. It sends transcribed questions and lesson excerpts, never the audio stream. In Study Along, a question can include the source title, position, previous questions, a saved open question, local topic summaries and the relevant passage. Developing an experiment includes its two sources. Use **Review speech** before submission if nearby conversation might be captured.
- The plan model decides when a clarification would help. Explicit pacing and no-question choices still apply. Ollama retains the local opening heuristic. Preloading runs only for Ollama. In plan mode the idle worker handles local templates and leaves model jobs queued for a later local session.

To run live checks, use `python -m scripts.plan_benchmark --compare gpt-6-luna --rounds 3` with an available comparison model. This sends five synthetic discussion turns and three voice transcriptions per model, using a disposable vault, generated frame and in-memory audio. `python -m scripts.course_smoke --plan` sends two synthetic Study Along questions and one frame. These checks use your plan allowance. The ordinary automated suites use simulated cloud responses.

### Request limits

Each desktop session and each Study Along invitation has its own allowance of **100 model requests**. All discussion branches share it, including quick replies, side questions, explicitly requested background work, research summaries and optional local preloads. A preload on speech leaves at least one request for the answer. Each Assistant Models window has a separate allowance of 100 requests shared across model changes, tests and retries.

A paired answer or a test of two distinct models needs room for both requests before either starts. A reviewed Wikipedia lookup reserves one request and checks that a summary with at least one excerpt could fit before sending the topic. The full excerpts are checked again before inference. Cancelling before model dispatch returns the reservation. Interrupted or failed dispatches still count. Local save, recall and playback controls remain available at the limit.

The app checks up to **32 KiB of UTF-8 JSON** per request, including instructions, history and evidence. It drops older optional history first. A selected frame has a separate limit of 1,500,000 bytes before encoding. A refusal leaves the provider selection unchanged. Try a narrower question or less evidence.

Desktop help checks the example question against the selected model’s input limit locally. If the question fits but the optional list of actions does not, the assistant can still discuss it. The model receives no action list for that turn. Explicit local commands still work, including local reviews for recognised requests in a longer question. Each actual request is checked again with its own wording and context.

Help checks the prompts for side questions, both branches of a paired answer, background work and lesson questions separately. It can use current session context. It does not retrieve notes, read archived transcripts, capture frames or perform a lookup. Help can check only the minimum input for evidence that has yet to be collected. The actual evidence can still exceed the limit.

Ask “List capabilities” to check what the session can do. With one request left you can still ask a question. Paired answers and optional local preloading need room for two. Help checks the remaining allowance without sending a request. Image support for a plan model is confirmed only when the provider accepts the selected frame.

You can lower these limits in the launching environment with `AI_TEACHER_MAX_REQUESTS` and `AI_TEACHER_MAX_INPUT_BYTES`. Use whole numbers. Zero disables model requests. Invalid values stop generation. A fresh client process starts a new allowance. Separate clients, the [idle worker](WORKER.md) and T3 have independent limits.

ChatGPT manages plan allowance and credit use. A request count cannot guarantee a monetary ceiling. Setting `AI_TEACHER_MAX_SPEND_CENTS` to any value, including zero, blocks plan inference. Local models have no provider charge. No setting here enables paid API access or permits an autonomous plan job.

### Offline tool turn

The [Windows client](../brain/live.py) can exercise [one tool-using turn](specifications/agent.md#desktop-submission) with synthetic data. The ordinary launcher and Send button keep the existing discussion route. There is no stored switch, account connection or new vault access.

With the project test dependencies, run the [disposable client checks](../tests/test_desktop_turn.py) from the project root.

```powershell
$env:PYTHONUTF8 = "1"
$env:AI_TEACHER_EMBEDDINGS = "off"
.\.venv\Scripts\python.exe -m pytest -q -s tests/test_desktop_turn.py
```

The tests drive the headless Python controller with a recording fake provider and in-memory tools. Speech tests run the real queue workers with fake synthesis and an in-memory output, including withdrawal during playback, replay and return from an aside. They use no audio device. The timing check measures progress and delivery to the local speech queue. It excludes Electron rendering, synthesis and hardware.

To try a different synthetic exchange, adapt `Fixture.prepare` and the linked-read test. The trusted caller passes `client.send(native=fixture.prepare)` with a draft in the editor, or `client.send(spoken=words, native=fixture.prepare)` for a simulated transcription. Keep the frame detached and related notes off. Supply a session budget on the fake discussion client.

The trial task preview offers **Save once**, **Skip** or **Cancel all**. Only **Save once** on the current, visible preview in a focused room approves that task. Typing or saying “Save once” creates no task or ordinary note.

Use the application status to check a save. The trial filters known protocol fragments and English completion claims from provider text. The filter can miss paraphrases or hide a sentence that uses the same words.

**Interrupt** stops outstanding work, dismisses review and drops speech waiting for transcription or delivery. Start a fresh utterance to replace the question. Speaking over a pending trial cancels it and keeps the new utterance. “Pause all” and “Cancel background task” stay local even with **Review speech** on.

If you interrupt or replace a turn, **Earlier turns** keeps the count of verified saves and a warning about any unconfirmed save. Check the target before trying again. **Pause all** clears this notice with the rest of the session.

To switch off, omit `native` on the next new submission. The recovery tests check ordinary discussion and local controls in the same client. A failed trial never resubmits the draft, restores spent requests or replays an earlier answer.

### Choosing a second model

The main model handles every model request by default. In **Assistant Models**, choose **Load models**, keep your main choice and optionally pick a second model from the same account. **Test and use** sends a short check to each distinct selection. Restart the desktop or open a new Study Along session. Choose **Use main model** in the second list to turn this off.

Try “Quick answer, what does KV stand for?” The optional second model handles short conversational requests, simple facts, some clarifications and short side questions. Routing uses English phrases locally. Long, multipart and explicitly detailed questions normally stay on the main model. Main discussions with images or enabled desktop note retrieval, teaching detours, practice and experiment drafts use the main model. Both models use the same ChatGPT account. Selecting a quick model does not guarantee lower latency.

If you change or remove the quick model while a session is open, reopen the session to use the new selection. Help hides examples that would still request the old model. A session opened without a quick model uses its primary model for side questions.

Ordinary questions use at most one model. For a standalone question, **Brief + detail · 2 calls** or “Brief and detail, explain KV caching” sends the same question to both selected models concurrently. The quick model gives an intuitive overview. The main model prepares a more detailed answer separately. Only the overview can speak automatically. Ask “Read the results” for the details. This uses two plan requests. The two models can disagree and either can finish first.

“Can you hear me?”, “What time is it?” and “What day is it?” have built-in local replies for text-only questions. The clock comes from this PC. These replies skip both discussion models.

## Side questions and background tasks

The desktop and Study Along can each keep one main discussion, one side question and one explicitly requested background task in the current session. A provider may queue simultaneous requests, especially on local hardware. On desktop, open **Tasks & capture → Tasks**. Enter the question in the composer and choose an action instead of pressing Enter. These tasks omit attached window frames. **Suggest experiment** looks for a connection between saved subjects.

| What you want | What to do |
| --- | --- |
| A moment to think | Say “Hold on.” Speech pauses and the original answer can finish arriving. If recognition returns no words, previously playing speech can resume automatically. |
| A definition mid-explanation | Say “Side question, what's a key?” or “While you're thinking about that, what is attention?” You can also type a question and choose **Side question**. |
| The original answer | Say “Go on” or choose **Back to answer**. **Resume speech** reads from the first unfinished phrase. A regular new question replaces the main discussion turn and drops any outstanding side reply. |
| Time to consider a problem | Enter a standalone question and choose **Think in background**. Or say “Think about how to practise derivatives in the background.” No external search occurs. |
| A reference lookup | Choose **Review Wikipedia search** on desktop or say “Research backpropagation in the background.” Check the topic. Use **Edit topic** and **Review changes** if needed, then **Search Wikipedia** to send it. Cancelling the review sends nothing to Wikipedia. |
| Progress or results | Say “Are you still working?” or “What did you find?” Use **Results** or the active task’s **Details** on desktop or expand the background card in Study Along. **Read result aloud** explicitly switches speech to the result. |
| Stop work | Say “Cancel background task” or press **Cancel task**. Desktop **Pause all** and Study Along **Interrupt** also cancel in-flight work. Cancellation discards late results. Requests already submitted may have used plan allowance. |

Side questions can use recent discussion, the current question and progress through the last reply. The assistant distinguishes generated text from completed playback. It cannot know whether you heard a phrase. An aside uses no new frame, lesson passage or note search. The latest side exchange and a requested background result can inform a follow-up. Neither is filed as another course question. Study Along still records the original question and its completed answer.

For an ordinary chat proposal, focus Athena and scroll to the prompt. Reply with **Send**, Enter or voice. A decision, including a player choice, applies only to the prompt visible when you started speaking or typing. If you switch away or cover the preview, return to it and give a fresh reply. Clear the old draft or select all and type a replacement. Editing punctuation or adding dictation keeps the original draft. In a sequence, **No** or **Skip** moves to the next proposal. **Cancel all** ends the sequence.

For a Wikipedia search or window review, check the full preview and scroll to the end to enable approval. Losing focus, editing the topic or replacing the preview invalidates the earlier review. Check the current preview before giving a fresh decision.

The microphone keeps a short lead-in to catch soft speech. Background noise close to a preview can make the start of a reply uncertain. If audio drops out during a reply, the assistant discards that recording, including any early transcript. If a confirmation is refused, ask for a fresh preview and pause briefly before answering, or type the decision.

Starting a side question, background task or lookup retires the preview, even if the task cannot start. A standalone “Yes”, “No” or “Cancel” in a task or search field stays local.

**Think in background** and **Brief + detail** use the standalone text you submit. **Search Wikipedia** sends the reviewed topic to the English Wikipedia API, even when using Ollama. Only that topic and up to three public article introductions go to the main discussion model. This is a limited reference search. Check the linked articles for relevance and verify important claims independently. Neither the query nor the summary is automatically saved to the vault. Clearing the session or seeking in Study Along drops the tasks and results. The idle worker remains separate and never starts these requests.

## Try it

On the provisioned PC, double-click **Start Assistant.cmd** in the project root for discussion, local speech and the session worker. Ask “Give me a briefing” to review work, interests and suggestions. “What can you do right now?” gives contextual examples. “List capabilities” lists available actions and limitations. For a manual session without a provider or worker, start with the [desktop setup](../README.md#reproduce). These commands install speech support and open the Electron room.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[live,voice]"
.\.venv\Scripts\python.exe -m brain.course_audio
.\.venv\Scripts\python.exe -m brain.voice
.\.venv\Scripts\python.exe -m brain.speech_models
.\.venv\Scripts\python.exe -m brain.live --exclude KeePass.exe --exclude 1Password.exe
```

The optional `brain.speech_models` installer adds about 986 MB of weights, including [NVIDIA Parakeet TDT 0.6B v3 in ONNX format](https://huggingface.co/istupakov/parakeet-tdt-0.6b-v3-onnx) ([CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)) and [full-precision Kokoro](https://github.com/thewh1teagle/kokoro-onnx/releases/tag/model-files-v1.0). Downloads run only during explicit installation. The app can also run with Whisper and the smaller Kokoro model.

1. Type a request and press **Enter** to send. **Shift+Enter** adds a line. **More actions (+) → Dictate into draft** listens for one utterance and lets you edit the draft. You can also pick a continuous microphone mode.
2. Try “Save an idea about a puzzle game using two clocks” and “Find my ideas about clocks”. An explicit save writes to your vault. Interests stay off the study agenda until you choose to start. Ideas, projects and problems queue exploration. Interrupting cannot undo a write already in progress.
3. Try “Read your answers aloud” or “Speak a little slower”. Choose **Save a note** or **Find in vault** in the sidebar. Use the × beside the mode to return to discussion. Enable **Include related notes** under **Settings** or **More actions** to include up to three relevant excerpts with a discussion. The **Notes** badge lets you switch it off.
4. **Interrupt** cancels the turn and discards pending action proposals, search and sharing reviews. It ignores speech still being recognised or waiting to be processed. The microphone mode stays the same for your next utterance. **Ctrl+Shift+M** in the focused room does the same and also disarms the microphone and cancels background work. In continuous microphone modes, saying “stop listening” or “microphone off” has the same effect as **Ctrl+Shift+M**. **Pause all** or **Esc** also clears the draft, visible conversation, session controls, selected window and replay. Capture and the wake detector start off.

## Lessons from saved tasks

1. Discuss an example in the desktop app. You might finish with “I want to learn about KV cache tomorrow, can you add that to my vault as a task?” Check the task and date on the preview before approving. You can also use an existing task.
2. Open **My lessons**. Choose **Tasks**, **Interests** or **Notes** and search by title or text. Due reminders appear first. Check the short ID when titles match. A task or interest alone is enough to start. Attach an explanation to a note first. Opening a review interrupts any reply in progress and clears pending approvals. Only the title and approved lesson fields appear in that preview.
3. Before the next discussion, choose **Use last discussion** to attach context. Highlight your explanation and choose **My explanation**. You can also select your question separately and choose **My open question**. If the tutor finished answering, highlight the relevant part and choose **Tutor feedback**. Check that the quote makes sense in context. The app verifies the words against the reply. You decide whether the advice is sound.
4. Review the chosen text. Choose **Save selection** to keep the highlighted text with this subject. This leaves your study agenda unchanged. **Pause all** clears the current exchange from the app. A new session can still use the excerpts you saved.
5. When you return, open **My lessons**, select the subject and check the preview. For a model explanation, enable **Send only this preview once**. With sharing off, **Start lesson** opens the local preview. Either choice adds the subject to your study agenda, preserves any reminder and leaves mastery and review dates alone.

The one-use choice resets when you switch subjects or open the history. It is separate from **Include related notes**. The opening uses only the displayed subject and lesson fields. It omits previous chat, frames, other notes, local IDs and the rest of the original exchange. When you select ChatGPT the preview goes to OpenAI. The opening stays out of later ordinary chat history. Turn off **Allow a follow-up question** to request a short explanation without a quiz. Your existing no-question setting takes precedence.

The note holds the selected text locally, with source and time information. The limits are 500 characters for the task or subject title, 1,600 for the explanation, 400 for a separate question and 600 for tutor feedback. The preview can focus on a shorter passage from a long explanation. Review it before sharing. [Idle preparation](WORKER.md) is optional. A separate T3 session can read the checkpoint through `read_memory`. Its provider can receive that result under T3's own permissions.

### Follow a change of mind

Choose the same subject after another discussion, then **Use last discussion**. Highlight the new passages and choose how to save them.

| Choice | What stays |
| --- | --- |
| **Add to history** | The earlier discussions and this update. An open question and a useful comparison can carry forward. |
| **I changed my mind** | The dated history. Your new view takes precedence and previous questions and feedback become historical. |
| **Replace all context** | Only the new selection. Check the confirmation before removing earlier selections and their analysis. |

Each subject can hold 12 reviewed discussions. At the limit the app leaves the history intact. Choose replacement only if you want to discard it. An older selection without speaker records can be read or replaced.

Choose **History** to inspect the local timeline. A prepared entry shows a date, speaker, excerpt and the reason for its label. An earlier tutor reply stays with its own attempt. Possible conflicts stay unsettled. These labels come from simple English wording rules and can miss a change or group statements incorrectly. **Back to preview** shows the smaller selection eligible for sharing. While preparation is pending or unavailable, **History** shows the approved words in order without inferred labels. You can start from the latest selection. For a local account of the saved evidence, select the subject and ask “Why do you think that?”

Open **Resolve or remove evidence** to change saved context. **Mark resolved** removes all saved questions and feedback and records that you resolved the question. **Remove feedback** keeps the questions. **Remove questions** also removes associated feedback. **Remove context** clears the full lesson history. Check the confirmation before applying a change. Correcting the underlying note clears its lesson context. Forgetting the note deletes its local record. Previously shared messages, backups and independent teaching records remain separate.

### Review a new task with your explanation

The desktop starts in **Saved subjects only**. To try the local pilot, open **My lessons → Manage lesson evidence**, choose **Review new tasks** and close the dialog. This applies to future discussions in this session. Nothing is saved automatically. To submit locally without a discussion provider, launch `.\.venv\Scripts\python.exe -m brain.live` with no model flags.

1. Submit your explanation followed by one request for tomorrow. For example, “I picture a phone directory. Can I rule out half the names if they are shuffled? I want to study binary search tomorrow, can you add that to my vault?”
2. When **Review task** appears beside **My lessons**, open **Manage lesson evidence → Review tomorrow’s task**. Opening the review interrupts any reply still in progress and clears the ordinary approval prompt. You can proceed even if the answer failed. Only a finished reply offers tutor feedback. Saying “yes” at the ordinary prompt saves the reminder alone.
3. Check the date and wording. Highlight your own explanation, optionally select an open question and any useful tutor feedback, then choose **Save task and excerpts**. This writes one local reminder. It makes no model request and leaves your study agenda alone. The original discussion still uses your selected discussion provider. Starting a lesson later has its own sharing choice.

Both excerpt paths accept submitted keyboard text, deliberately submitted dictation or speech confirmed through **Review speech**. Hands-free submissions without review, frames and discussions with related notes are ineligible. A quotation or recognised source attribution can disqualify the whole passage, even if you highlight just a few words. Restate your own reasoning in a fresh discussion. The app cannot detect every paraphrase or identify the speaker of recorded audio.

**Private · no excerpts** blocks both paths for new discussions. Switching into or out of private mode in **Manage lesson evidence** asks before clearing the session, including drafts and microphone activity. **Pause all** clears the current exchange, turns off new task reviews and keeps an active private setting until you leave it or close the client. Private mode still permits deliberate note saves, opening existing lessons and ordinary provider requests. It does not change settings in T3 or Study Along.

### Inspect, correct or forget a memory

Type **Memory status** in the desktop chat to see the current session mode and the vault’s discussion setting. These commands run locally. Automatic capture stays off.

| Say or type | What happens |
| --- | --- |
| “Pause memory” | Blocks new discussion excerpts for this vault across restarts. It also disables **Include related notes**. |
| “Resume memory” | Allows deliberate selection again. New task reviews stay off until you choose them. |
| “Start a private session” | Blocks new discussion excerpts and related note lookup in this desktop session only. |
| “End private session” | Starts a fresh standard session. A vault pause still applies. |
| “What have I been interested in lately?” or “What did we leave unresolved?” | Shows recent saved interests or questions, including open questions on saved subjects. The first result is selected. |
| “What do you remember about caching?” or “What changed in my understanding of caching?” | Looks for that wording in saved material. Shows up to five dated matches. A corrected explanation alone cannot prove progress. |
| “Why do you think that?” | Shows the selected record, the approved passages and their speakers, or the sources behind an assistant interpretation. |

Changing either setting clears the current chat, drafts, pending actions and microphone session. Type or review speech to resume memory, end a private session or submit a correction to an explanation. You can still deliberately save a note, open an earlier lesson and send a request to the configured model. Private mode does not turn off that model or change other apps’ permissions.

Choose the subject under **My lessons** or find a note in chat. Check the title and short identifier in the confirmation. Say **yes** within one minute to approve that exact change or **cancel** to keep the record. A different selection or an edit invalidates the approval.

| Request | Scope |
| --- | --- |
| “Forget tutor feedback” | Removes every saved tutor reply from this subject. Keeps your explanations and questions. |
| “Forget my open question” | Removes every saved question and tutor reply from this subject. It makes no claim that you resolved it. |
| “Correct my explanation to Only fresh pages can be reused.” | Replaces the full lesson history with this correction. Use **I changed my mind** to keep earlier views. |
| “Forget lesson context” | Removes the full lesson history. The note and any reminder remain. |
| “Forget that note” | Deletes the selected managed note and its attached evidence. For an imported read-only note, excludes it locally and leaves the original in place. |

Corrections and withdrawals remove dependent local summaries and invalidate pending work. The app clears old chat context and playback before another discussion. Independent notes and formal reviews remain. These controls cannot retract messages already sent, erase backups or change another app’s copy of an earlier answer.

## Conversation settings

Type a question, ask in Study Along or speak when the mic is active. **Read aloud** also speaks clarification questions and acknowledgements. In a new desktop discussion, an open-ended concept question may get one quick choice between an overview and a lesson. Reply in your own words, for example “I already know about attention.” The assistant keeps your original question for the follow-up. An attached frame, a course or an explicit request for depth skips this opening choice.

| Try saying | What changes |
|---|---|
| “Just curious” | The opening answer stays short and the session stays conversational. |
| “We're learning” | The assistant can build on what you know and ask a useful check. |
| “I'm tired. Don't ask me questions tonight.” | It aims for three short sentences and filters unsolicited questions before speech and display. |
| “Go deeper” or “Quiz me” | Requests more detail or one quiz for this turn. Your earlier settings still apply afterwards. |
| “Ask me questions again” | Lifts the question filter. Say “I'm feeling better” to lift the lighter pace too. |
| “What are my conversation settings?” | Reports the current preferences. |
| “Reset conversation settings” | Returns to saved defaults and clears the session goal. |
| “Remember that I prefer intuitive explanations before technical detail” | Saves a default for future sessions. “Always keep it short” and “Remember that I prefer detailed explanations” also work. |
| “Forget my conversation preferences” | Clears saved conversation defaults and temporary choices. Other vault settings stay intact. |

Temporary choices last until **Pause all** or Escape on desktop, or the end of the Study Along session. “Tonight” means this session. Interrupting a reply leaves the choices intact. Explicit defaults for questions and depth live in the vault's `_assistant/preferences.md`. A separate settings request doesn't become a course question. Study Along still saves ordinary discussions.

Two short rewinds near the same point can prompt a different example on the next nearby question. Rewinding by itself starts no model call. The assistant uses English phrase matching for settings and the selected model for the explanation. If it misses a preference, try it as a separate sentence and check the settings. With questions off, it waits for sentence boundaries, which can add a little latency. Check technical claims against the source.

## Voice modes

Open **Settings → Wake phrase** in the study room. Choose **Use Athena**, or type one to four words and select **Save**. Use English letters and spaces, at least three letters and up to 32 characters. **Restore Hey Jarvis** returns to the original detector. The phrase is also available in **Audio settings** on desktop and in Study Along. Saving switches off this microphone. Reopen any other running client to pick up the shared setting. A practice session keeps its phrase only until you close it.

Your saved phrase stays the same, including any previous choice of “Luna”. With the Athena preset, select **Athena** under **Voice** and click the microphone. Say “Athena” or “Hey Athena” by itself. Wait for “Yes?” and ask your question. The optional “Hey” works for any single name. Say a multiword phrase exactly as saved. To check the active setting, ask “What's my wake phrase?”

For a conversation, select the mode ending in **+ follow-ups**. You can interrupt a spoken answer and ask follow-ups without repeating the wake phrase. The microphone listens for nearby speech during this window. It returns to wake-only listening after 30 seconds of quiet following the question or spoken reply. Resuming a video also ends the window. **Review speech** still disarms the microphone for each edit.

Use **Ctrl+Shift+M** in the focused desktop client or Study Along panel to stop speech and turn off the microphone. From the selected lesson tab use **Alt+Shift+M**. Check browser shortcut assignments if it is taken. These shortcuts act on one client. They leave the lesson itself attached.

Open listening uses a local Silero speech check after initial voice detection. This reduces false interruptions from short impacts or breath noise. It cannot identify the speaker or reliably tell whether someone is addressing the assistant. Use headphones and switch off the mic for private conversations.

Spoken discussion favours a short first explanation for unfamiliar concepts. Ask for detail directly to skip the introduction. Ordinary discussion stays conversational. These are instructions to the model, so results vary. Emoji and common sound cues are stripped before synthesis. When asked to pick up where it left off, the assistant can reference up to two recently completed speech segments in memory. Device buffering and partially spoken sentences make the position approximate.

**Troubleshooting.** Stop the assistant microphone, then run [Check Microphone.cmd](../Check%20Microphone.cmd). It checks the selected device for 12 seconds without transcribing or saving audio. Speak after the prompt. Look for a rising peak on your connected socket and 600 blocks in roughly 12 seconds. For “Hey Jarvis”, a wake score of 0.5 or higher triggers detection. If your voice registers but the phrase does not, test **Dictate into draft** to separate speech recognition from wake detection. A flat meter or zero samples calls for checking routing, input mute and hardware gain first.

Open **Settings → Audio settings → Devices & voice** or the sliders beside **Voice**. In Study Along, open **Audio settings** after **Follow along**. Select the microphone and speech output. Choose **1** or **2** for a particular interface socket. **Auto** uses the louder channel in each 20 ms block. Choose a **Speaking voice**. On desktop choose **Save audio** or **Save and test output** to hear a sample. **Automatic** transcription prefers Parakeet and falls back to local Whisper if unavailable. Choose **Whisper** to always use the CPU model. Both choices use Whisper while session spellings are active. Saving on desktop stops the mic, cancels current work and discards any speech draft. Choose a listening mode and click the microphone again. If device discovery fails, reconnect the device and choose **Retry devices**.

**Whisper Large v3 Turbo** is an optional local English microphone recogniser for Windows x64 with Vulkan. On the regular desktop, select it under **Transcription**. Choose **Download & set up** to fetch about 1.67 GB from Hugging Face and NuGet. Keep the dialog open until the Vulkan check finishes, then choose **Save audio**. Selecting the name alone leaves downloads and preferences untouched. **Cancel setup** or closing Audio settings stops setup. A pending network read can take a few seconds to end. Practice and local-only sessions can reuse installed files offline.

Turbo checks the model and runtime in `data/whisper-turbo` each time you start the mic. Wait for the listening indicator before speaking. The first Vulkan adapter must be available. The [synthetic trial](VOICE-TRIALS.md#whisper-large-v3-turbo) used about 2 GB of GPU memory. If startup fails, check the driver and free GPU memory, choose **Check & repair** for damaged files, or save **Automatic**. Stopping the mic releases Turbo. Study Along uses the same saved microphone choice. Player audio stays on its separate CPU transcriber.

Both clients share `data/voice/audio.json` on this PC. Existing microphone preferences carry over until the first save. A running microphone in another client keeps its device until restarted. Reopen the app or session after connecting new hardware. A missing pinned device produces an error. Choose **System default** to follow Windows again. These settings affect the assistant's speech and microphone, leaving video playback, Windows and T3 device settings unchanged.

The microphone starts off. **Dictate into draft** produces an editable desktop draft. Speak in the browser pauses the player and asks one question. Switching to either one-shot action disarms any open microphone mode.

**Compare your speech on desktop.** Finish any draft, work or approval and stop other microphones first. Open **Audio settings → Compare speech**. Check the saved input and channel, choose a prompt and select **Record**. Wait for **Recording**, say the line once and choose **Stop & compare**. Both Athena prompts stop after at most three seconds. Other prompts allow eight seconds. **Cancel**, switching tabs, closing the dialog or leaving Athena clears the test. Choose **Try again** for a fresh recording.

Parakeet, Whisper Base and optional Whisper Large v3 Turbo each get the same local clip. The Whisper models receive applied session spellings. Compare the transcripts and the number of word insertions, deletions or replacements, ignoring case and punctuation. Elapsed times include loading the models. An unavailable model stays marked unavailable. No audio or transcript is saved, sent to chat or used to approve anything.

**Test the name.** Choose **Athena** or **Hey Athena** even if you normally say “Hey Jarvis”. Say the name by itself. Word edits compare what you said with the line you chose. The offline wake check uses the configured recogniser’s transcript. The **Athena** preset accepts either form. **Hey Athena** requires “Hey”.

For a second check, tick **Try experimental recovery** before recording. After an exact miss, eligible transcripts get an acoustic check on the same clip if the local models are available. [Similar names can give false matches](research/athena-wake.md). This option starts off and never affects live listening. The test leaves your settings unchanged and cannot activate Athena or test live timing.

**Hey Jarvis** uses a local detector trained for that phrase. Custom phrases use local speech recognition on short clips of nearby speech while waiting. The app discards those transcripts after comparison. They never enter chat or the vault. This takes more processing and can add a short delay. Choose a distinctive phrase that the recogniser spells reliably. Anyone nearby can trigger it.

Both clients play “Yes?” through the selected output even when **Read aloud** is off. Use headphones to avoid echo. The detector re-arms after each turn in wake-only mode. The first ten seconds after activation allow time to start speaking. Say the phrase again during playback to interrupt. The browser still requires an initial invitation.

**Hands-free** submits every detected utterance as a request. Speaking interrupts the previous answer. This mode is intended for a quiet room with headphones. There is no speaker identification or acoustic echo cancellation. Nearby voices, music and the assistant itself can interrupt or be mistaken for you. The desktop preserves the typed draft. Browser answers and question excerpts follow the [activity retention settings](STUDY.md).

Say “stop listening” during a recognised turn or use the visible controls. In the desktop main window, **Ctrl+Shift+M** disarms the microphone and cancels speech. **Interrupt** ends one-shot dictation and discards any unfinished transcript. A continuous desktop mic mode stays active for your next utterance. In Study Along, **Interrupt** disarms the microphone. The desktop microphone times out after 15 minutes without detected interaction. In Study Along the activity timeout applies, so continuous playback keeps an explicitly selected mic mode active.

**Review speech** pauses the desktop microphone after a spoken question and offers an editable draft. Choose **Send**, **Continue speaking** or **Discard**. The regular editor is separate.

In **Settings → Audio settings → Conversation**, enter up to eight comma-separated **Session spellings** of 32 characters each. Select **Apply conversation settings** for these hints, **Feedback** and **Preload on speech**. Applying clears pending approvals. To remove the hints, clear the field and apply again. **Esc** clears the whole session, including spellings and drafts. Feedback and preloading reset when Athena closes. Turbo uses the same spellings as a local vocabulary prompt on each decode. It does not collect terms from the vault. Check the transcript before relying on a name or a command.

### Thinking aloud

In an open microphone mode on desktop or in Study Along, say **“Let me think out loud”** by itself. Wait for **Still listening**. You can now speak several complete sentences and pause to find a word. Say **“I'm done, go ahead”** to submit the whole thought once, or **“Discard that draft”** to abandon it. **“Stop listening”** disarms the microphone. **“Privacy pause”** clears the desktop session or ends the Study Along invitation. Previously saved records remain.

“Give me a moment” also starts a hold. With speech and questions enabled, the assistant can acknowledge a hold or presence check once. Speaking again interrupts that acknowledgement. The assistant stays quiet during ordinary thinking pauses. It can recognise some incomplete clauses automatically. If your opening sentence sounds like a complete request, use the explicit hold first.

After 30 seconds of quiet, unfinished text moves to review and the microphone switches off. **Continue speaking** adds one more dictation and returns to review. Edit the wording, choose **Send**, or discard it. Review also opens if a draft exceeds 12,000 characters or the provider cannot fit an ordinary question with its evidence. Shorten it before retrying. If a single recognition result takes the draft past 24,000 characters, the client reports the failure and sends nothing. A recording gap can also require a fresh start.

Speech stays with the original screen selection or sampled lesson position. Changing the source can clear a draft. An expired frame or approval needs a fresh selection or review. Study Along pauses the video on the first onset. If the player advances briefly before pausing, a later frame cannot stand in for the one you asked about. See the [spoken draft rules](specifications/voice.md#local-baseline).

## Speech controls

- With **Read aloud**, short answers play continuously. For a lesson the player can pause before a separate example or paragraph. A length limit also breaks up long explanations. Say “Go on” or choose **Resume speech** for one more step. Choose **Read the rest** to finish without pausing. These actions use the current answer without a model request. The complete response stays on screen.
- The player never inserts a spoken check-in. The model can ask a question when it needs clarification. Use “No questions” to suppress follow-ups, “Conversation mode” for continuous discussion or “Learning mode” to switch back. Side answers and most media discussions play continuously.
- **Pause speech** stops playback while the answer can keep arriving. **Resume speech** starts at the first unfinished phrase. **Restart answer** starts the current answer again. **Repeat last phrase** replays one sentence and leaves your position intact.
- Say “Resume speech”, “Restart the answer”, “Repeat the last two sentences” or “Repeat the part about caching”. The last example finds a sentence using matching words. Use the buttons to avoid microphone recognition entirely. In Study Along, plain “resume” controls the video.
- Replay uses only the current answer. While you listen, Kokoro can prepare the first clip of the next step in memory. It synthesises other clips on demand, even if **Read aloud** was off. Starting to speak suspends the main reply. Pressing **Interrupt** or asking a replacement question cancels generation. **Pause all**, seeking in Study Along and ending a session clear the replay buffer.
- If an output stream fails, Athena retries the incomplete phrase three times over about three seconds. If it stays offline, reconnect the device and say “Resume speech” or use the matching playback button. **Read aloud** stays enabled. Windows buffering can repeat a few words. If Bluetooth silently routes audio elsewhere, the app cannot tell what you actually heard. Use **Restart answer** or **Repeat last phrase**. Pick a named output in **Audio settings** if you want to avoid following the system default.
- **Feedback** defaults to **Off**. **Tone** plays two soft notes if no phrase is ready after 1.2 seconds. It resets when the app or panel closes. The wake acknowledgement still plays after the selected phrase.
- In **Audio settings → Pause before sending**, **Natural** normally waits for 0.9 seconds of detected quiet. When a tentative transcript is ready, it can shorten that to 0.52 seconds for a recognised control or presence check, or 0.7 seconds for some complete questions. **Relaxed** waits for 1.6 seconds and **Quick** uses a fixed 0.42 seconds. Natural and Relaxed allow another 0.7 seconds for unfinished phrases ending with words like “because” or “and”. Save, then re-enable your mic. For unlimited editing time, use **Review speech**.

### Measuring a local reply

Run `python -m scripts.turn_benchmark --local qwen3:8b` to try seven fixed questions across different topics. `python -m scripts.turn_benchmark --plan` explicitly sends the same synthetic questions to your selected ChatGPT model and uses your allowance. Each question starts a fresh conversation. The script prints separate times from submission to first text and first audible answer sample. The first local request includes model loading. It uses no microphone, physical output, screen or vault.

Run `python -m scripts.speech_compare` to compare Whisper and Parakeet on identical local audio. It generates 14 phrases in four voices, each clean and at lower volume with added noise. The script ignores punctuation and case and treats “cancelling” and “canceling” as equivalent. It times decoding separately from speech detection. A synthetic match rate cannot predict how well either model will handle your voice or room.

Run `python -m scripts.voice_smoke` with the portable voice and discussion models installed. The presence check uses a paced synthetic “Can you hear me?” with warm Whisper and Kokoro. Three Natural-mode trials on the development PC produced a median of 454 ms from the end of generated input to the first non-silent reply sample in memory. An earlier run before adaptive timing and caching measured 1,087 ms. The generated clip includes a short trailing silence. This measurement excludes wake detection, UI scheduling, real microphone and headphone buffering, and cloud generation. The app caches the fixed presence reply only in memory.

### Onset preloading

Preloading now waits for the listener to finish the spoken request. An unfinished draft uses no discussion request. The earlier timing measurements below used preloading at the start of speech.

On desktop, enable **Preload on speech** under **Audio settings → Conversation** and choose **Apply conversation settings**. In Study Along, use **More options**. It is off by default. Set `AI_TEACHER_VOICE_WARMUP=1` in the launching environment to start with it checked. The desktop prepares the selected discussion model. Study Along prepares the 8B text model, so a visual question can still incur a model switch. Passive following never triggers the preload. A speculative load lasts about 30 seconds. A completed answer normally keeps the model resident for 60 seconds.

The RX 9070 XT trial used Qwen3 8B, warm local Whisper and Kokoro, and ten pairs of questions per policy. These are seconds from the end of synthetic speech to the first non-silent audio sample available for playback. The physical output device, wake phrase recognition and a real competing workload were outside the measurement.

| Loading policy | First median | First slowest | Follow-up median | Follow-up slowest |
| --- | ---: | ---: | ---: | ---: |
| Unload after each turn | 6.50 | 8.51 | 6.52 | 8.80 |
| Normal 60 s hold | 6.73 | 7.24 | 0.95 | 0.99 |
| Preload on speech and hold | 4.63 | 6.28 | 0.95 | 1.01 |

Preloading cut the median first delay by about 2.1 seconds. Follow-ups were effectively unchanged. Ollama reported 5,320 MiB of resident model memory between warm turns. The resident model estimate returned to zero after 60.4 seconds idle. Check real headset timing and foreground responsiveness with the [testing brief](TEST-BRIEF.md) before leaving this enabled. Reproduce with `python -m scripts.voice_benchmark` using the provisioned environment.

### Implementation

WebRTC voice activity detection works on 20 ms blocks of 16 kHz audio. A 480 ms rolling buffer helps preserve initial consonants. The local microphone recognizer starts a provisional decode after 180 ms of detected quiet. If voice resumes, that result is discarded. Only the final question is submitted after the selected pause or a 60-second turn limit. The input stream pauses while outstanding recognition finishes. Player audio uses a separate Whisper transcriber. No raw microphone or reply audio is written to the vault.

Kokoro uses up to eight CPU threads and 24 kHz output. The default voice is Heart. The full-precision model loads when installed. Bounded queues decouple speech synthesis from playback. The player keeps short lead-ins with the sentence that follows and avoids splitting at ordinary commas. Cancellation discards queued sentences, rejects stale synthesis and checks for interruption every 20 ms of submitted audio. Device buffering can add delay. Switching on Read aloud warms the speech model. The first conversational model request may still take several seconds.

The [openWakeWord project](https://github.com/dscripka/openWakeWord#license) lists its pretrained models under CC BY-NC-SA 4.0. This pilot uses its Hey Jarvis model for personal use. Model files live in the ignored data directory. Setup checks pinned file hashes.

## Discuss a diagram

Local discussion requires a trusted Ollama server on loopback port 11434 or the port specified by `AI_TEACHER_OLLAMA_PORT`. Configure the server for local-only processing. The client checks the model metadata, rejects remote models and requires vision capability for attached images. It does not install models or automatically fall back to external providers.

```powershell
.\.venv\Scripts\python.exe -m brain.live --model qwen3-vl:2b
```

- Say “What's on my screen?” for a one-off inspection or “Watch this window” for short local replay. Keep the intended app in the foreground while asking. Repeat the `--exclude` flag to block executable names. A window changing identity or title can end capture.
- Ask “What just happened?” to see the relevant evidence. Check the question, selected samples and destination before saying “Use this once”. A remote review expires with the evidence. Earlier images are never automatically reattached.
- Open **Tasks & capture → Window → List windows** and choose a target. **Snapshot** takes a single image. **Watch** uses the chosen inputs. The short frame picker under **Discuss with** shows up to eight changed frames for at most 45 seconds. The separate replay buffer defaults to 60 seconds. [Window and audio limits, shortcuts and player controls](WINDOWS.md)
- “Stop following” or **Stop & clear** drops captured evidence. **Pause all** also interrupts speech and drops subsequent output from pending requests. An image already delivered to a model cannot be recalled. The client writes no raw audio or frames to disk.

## Verification

Use the [hidden desktop checks](SIMULATION.md#hidden-desktop-checks) for routine changes. The following speech and vision trials use separately installed local models.

Run `.\.venv\Scripts\python.exe -m scripts.voice_smoke` from the checkout with the portable models installed. This test generates English speech in RAM, runs the wake detector, endpoint and selected local speech model, then uses local Ollama and Kokoro. It never opens a microphone or speaker. One test asks the same question before and after the wake phrase and checks that only the second is submitted.

On 27 December 2026, a paced recording of “What is the capital of Ireland?” produced the following single-run timings. Each model answered Dublin. Time starts at the end of the generated input and ends when the first reply audio reaches an in-memory sink. Cold means the conversational model was unloaded. Whisper, Kokoro and the Ollama server were already running.

| Model | Cold | Immediate follow-up |
| --- | ---: | ---: |
| Qwen3 8B | 7.07 s | 0.86 s |
| Qwen3 4B | 4.29 s | 1.00 s |
| Qwen3-VL 2B without image | 5.27 s | 1.85 s |

These earlier timings used the Quick pause, measured at about 436 ms. A separate short Kokoro sentence took 249 ms to synthesise. A previous 4B trial overflowed the speech queue. The current version holds up to 2,048 text fragments for a discussion reply and queues only three rendered clips. With Natural, the same paced test measured about 917 ms of end pause and 1.49 seconds to first audio for a warm Qwen3 8B follow-up. These are local results. Real player context, image analysis, long sentences, background load and device buffering can all increase delay. See [next experiments](IDEAS.md).

```powershell
.\.venv\Scripts\python.exe -m pytest -q tests/test_live.py
```

The replay suite covers final versus partial transcripts, retry safety with the real library, invalidated windows, expiry, stale responses, local model checks, optional note context and interruption of queued speech. Controller tests use simulated speech without a desktop window.

On the development PC, an in-memory Windows speech synthesis and recognition round trip reproduced “Find my notes about learning languages” exactly. No microphone or physical output was used.

The local adapter also ran two synthetic 640 × 360 JPEG diagrams through Qwen3-VL 2B Q4_K_M (digest prefix `0635d9d857d4`, 1.89 GB). Portable Ollama 0.40.26 offloaded all 29 layers to the RX 9070 XT using ROCm with a 4,096-token context. The first image showed a red circle pointing to a blue square. The model identified both shapes, colours and the connecting arrow in 7.38 seconds (first text at 7.29 seconds). Changing the target to a green triangle produced a correct description including the arrow direction in 8.12 seconds (first text at 8.01 seconds). These were individual cold requests with unload after completion. They test simple diagram recognition and do not establish performance on complex screenshots.

The separate local vision trial (`python -m scripts.desktop_smoke`) creates its own off-screen Windows fixture, validates its process and title, captures its client area and asks the portable vision model about the shapes. The model identified the red circle and blue square twice. First text arrived at 7.56 seconds cold and 0.44 seconds warm. The client now keeps the model warm for 60 seconds. The capture adapter rejects blank frames and never retries against the whole desktop.

Actual microphone accuracy, time to first audible response, interruption delay, compatibility with everyday applications and the T3 dictation and read-aloud trial still need interactive verification. The current voice path supports spoken interruption. Headset echo cancellation remains future work.
