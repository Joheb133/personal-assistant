# Study Along

Watch or read normally. The assistant follows one invited source, keeps your place, and answers when asked. You can leave T3 and the desktop client closed.

## First use on this PC

If you moved to a different checkout, run [Set up Study Along.cmd](../Set%20up%20Study%20Along.cmd) there first. It tests a disposable lesson, shows the registered paths and waits for you to type **USE** before switching. Press Enter to leave the settings alone.

1. Open `chrome://extensions` in Chrome or `edge://extensions` in Edge. Enable **Developer mode**, click **Load unpacked** and select `<checkout>\browser`. Pin **Study Along** if you prefer a button. Repeat only for other profiles you want to use.
2. Open a YouTube course of your choice in a regular tab. Wait for the lesson itself. Turn on CC if available. Click the extension or press **Alt+Shift+J**, check the title and select **Follow along**.
3. Keep the tab visible. Watch at 1.5×, pause or rewind. With the source tab focused, **Alt+Shift+Q** pauses and listens for one question. The panel also has **Speak**, a text box and **Read aloud**. Try “Why would the speaker think that?” or “Explain the diagram in simpler terms.” **Interrupt** cancels the current turn. **Play** resumes.
4. Choose **Bookmark** to keep a particular explanation. Text in the question box becomes the label. Choose **Stop** or press Escape in the panel when finished. Returning to the page never starts capture by itself. Invite the assistant again and choose **Return there**.
5. For a wiki or article, use the same invitation. Highlight a sentence in the article to focus the question. With no selection the assistant uses visible paragraphs and the nearest section heading. **Return there** needs a section ID. A detected revision change prompts you to check the section again.

If the keys are taken, use the panel buttons or assign shortcuts at `chrome://extensions/shortcuts` or `edge://extensions/shortcuts`.

Use the extension and [local host](#setup-and-removal) from the same checkout. If the versions are incompatible, capture stays off. Update the host, reload the unpacked extension, refresh the source page and start a fresh invitation.

## Talking while watching

Ask “How do you work?” for the [built-in guide](LIVE.md#ask-athena-about-the-app). Open-ended questions can use up to two model requests. “What are your settings?” checks this invitation's model selection, voice and lesson mode locally. “Search your docs for TTS” also stays local. Both kinds of guide answer skip lesson excerpts and frames and stay out of saved questions and practice records.

Ask “What can you do right now?” for examples in the selected mode. “List capabilities” includes the controls available here and a first step for anything missing. Both work locally without requesting a frame or passage. “Bookmark this part” saves a label even on an article heading without a section ID. **Jump** lists video positions and headings with a section ID. A closed microphone still lets you type.

Answer a confirmation while its preview is visible. A new question, a separate task or a cancellation replaces that preview. If it has changed, ask again before confirming. A one-use frame choice ends with that submission, including a local answer, cancellation or error. Select a frame again if the next question needs one.

In **Audio settings**, choose **Athena** or type a [wake phrase](LIVE.md#voice-modes) and save. This setting is shared with desktop. Custom phrases use local recognition of short speech clips. Select the listening mode named for your phrase (“Hey Jarvis” by default). Say the phrase alone (“Athena” or “Hey Athena” for the preset), wait for the player to pause and the listening indicator to appear, then ask. **Hands-free** also lets you interrupt a reply by speaking. Use headphones. Nearby people, speakers or the video can trigger the open mic and create discussion excerpts. **Interrupt**, “Microphone off” and “Stop listening” disarm the mic and cancel pending action approvals while leaving the course attached. **Stop** ends the invitation. Voice mode never grants access to a new tab.

For a longer question or practice answer, say **“Let me think out loud”** by itself. Wait for **Still listening**, then explain your idea. Say **“I'm done, go ahead”** when you want feedback. **“Discard that draft”** clears it. **“Privacy pause”** ends the invitation. The assistant uses the lesson position where you started speaking, even when the player takes a moment to pause.

**Review speech before sending** pauses the microphone after recognition and shows an editable draft. **Continue speaking** adds a dictation. **Send** submits it once. **Discard** clears it. After 30 seconds of silence an unfinished thought with words moves to review. A draft above 12,000 characters also needs editing. [Thinking aloud](LIVE.md#thinking-aloud) covers the recovery limits. Moving to a different moment discards pending speech. Re-enable the mic when ready. With review off, complete questions go straight to discussion and the temporary “I heard” line clears after eight seconds.

Interrupting, switching the microphone or submitting another request discards any speech still being recognized, including buffered audio. For example, choosing **Bookmark** ends a single dictation and leaves hands-free mode ready for new speech. If the microphone stops delivering audio, the panel switches to **Microphone off**. You can still type or select a listening mode to try again. Restarting the microphone cannot bring back discarded speech.

In the **+ follow-ups** mode, choosing **Bookmark** discards the pending words but can leave the microphone listening for follow-ups. While the panel shows **Mic on · follow-ups (30s)** you can speak without a wake phrase. When the panel says **Waiting for** your phrase, say it again before your next question. Turn the microphone off to stop listening entirely.

Wait for the approval prompt to appear before you start speaking. Earlier speech cannot approve it, even if recognition finishes later or you edit the transcript. “Yes”, “No” and “Cancel” work without a frame and stay on this device. A different question or action, even a recap or a request that fails to find a frame, cancels the approval. Ask for the action again to get a new prompt.

The buttons below the answer control speech. Try **Pause speech**, **Resume**, **Restart** or **Repeat last**. Say “Resume speech” to continue the reply or “Resume” to play the video. Replaying a sentence uses the current session’s text and creates no new lesson question. **Audio settings** shares the pause length with the desktop. [Speech controls and timing](LIVE.md#speech-controls)

Use **More options → Pronunciation hints** to choose names from the current material or enter up to eight comma-separated spellings. Apply the hints before speaking. Only your approved spellings bias microphone recognition. These hints end with the session. **Preload the text model on speech** can reduce first-reply delay, with [a temporary GPU cost](LIVE.md#onset-preloading).

## Take this to T3

After an answer, say or choose **Take this to T3**. The box shows the full text that **Copy for T3** will place on the system clipboard. It includes a one-use return code, the question, position, up to 900 characters of relevant text and up to 900 characters of the earlier answer. After a seek or restart only saved excerpts are available. No screen image, audio, transcript file or other note is attached. Check the visible text for personal details.

Edit or remove anything before copying. Paste into a fresh T3 chat and send when ready. T3 controls the receiving model and its context. Keep Study Along open and the source visible alongside T3. On the same Windows PC, the `return_study_answer` MCP tool can deliver one reply through shared memory within ten minutes. You can paste the answer manually if the tool is unavailable or the code expires.

**Save with this question** keeps the second opinion, stated source and uncertainty in the original activity alongside the earlier answer. The source is reported by the model or the person pasting it. Check it before relying on it. Closing the card or stopping clears the local draft and return slot. Your clipboard, clipboard history and T3 conversation are independent.

## When an extra step helps

| Situation | Useful action | What changes |
| --- | --- | --- |
| Technical terms or fast speech | Turn on CC in the player. | The assistant prefers available captions. With gaps, it can transcribe the isolated player's audio locally in English. |
| Frequent jumps around a course | Before **Follow along**, expand **Optional** and paste timed lines from YouTube's **Show transcript**, if offered. Leave timestamps enabled. | It can look up the lead-in to the new time immediately. Only the matching passage goes to the selected model. The paste clears on stop. |
| You rewound to a sentence | Pause at the end of the sentence. If speech is missing, play the preceding 10–20 seconds. | Short rewinds can reuse earlier speech. After a large jump, unheard content is unknown. A jump never marks the intervening section as watched. |
| The diagram just changed | Choose **More options → Previous frame once**, or scrub back and choose **Current frame**. | A short in-memory history can supply an earlier frame. Protected or cross-origin media can prevent frame or audio access. |
| You want to search exact material later | Tick **Keep a searchable transcript** before following. | Saves captured text from that session separately. The archive can have gaps and transcription errors. Pasted transcripts are excluded. |
| A topic deserves practice | Type its name and choose **More options → Add topic to agenda**. | Links it to the teaching system. Watching, rewinding and chatting do not change mastery. |

**Follow quietly** answers questions directly. **Study together** adds a check for understanding. **Teach this part** asks about prerequisites and gives a small exercise. **Build together** suggests an implementation step. These modes steer answers on request. They do not generate unsolicited interruptions. Player controls understand a few direct phrases such as “go back 10 seconds”, “jump to 1:02:30” and “bookmark this”. Questions are free-form.

## Resume a lesson

Choose **Keep open** on a question, stop the session and invite Study Along back to the same source. **Last session · Topic summary** shows what was available at the saved position. Ask “Where were we?” for a local recap. Use **Return there** to resume or **Replay** to hear the lead-in to the question.

During playback, **Topic summary** follows the player. A rewind hides later material. A jump leaves a gap until you play that part. Each summary names its source and gives a time or section. Captions, local transcriptions and visible article text can supply short phrases, names and measurements. These are approximate. Replay the passage to check a number or exact wording.

If an article revision changes or cannot be verified, check the current section again. An old question can still appear under **Earlier version**. The earlier explanation stays in the activity history.

## Practise a lesson topic

For an exercise without a grade, turn on **Read aloud** and choose **Hands-free** with headphones. Try this while a captioned course is playing.

1. Say **“Quiz me on this part.”** The player pauses. The tutor uses a short summary of the part you just watched. If there is no summary yet, ask about the lesson first and say **“Quiz me on that.”** This uses the saved question shown in the panel. You can also use the matching buttons.
2. Wait for the problem. Say **“My answer is…”** and explain your reasoning. You can also type it. The tutor checks your reasoning once. **“Skip this exercise”** drops the draft.
3. Say **“Back to the lesson.”** Study Along asks the player to restore the saved position and speed and waits for confirmation before clearing the return point.

The exercise and feedback each use one request. The model gets the location, the saved question if selected and a relevant lesson summary when available. Feedback adds the exercise and your answer. With ChatGPT selected these go to OpenAI. Quick practice saves no attempt, review or agenda item. The ordinary lesson checkpoint and earlier discussion stay in place. If you have disabled questions, use **Try an example** for a worked explanation.

For practice that can update your study schedule, use **Guided practice**.

1. Open a saved question and choose **Guided practice**. If the lesson has no linked topic or matching course requirement, enter a topic and choose **Add topic to agenda**. Linking a topic saves it locally without grading it.
2. Check the preview. If a prerequisite needs work, you can practise that step first. **Start exercise** asks the selected model for one problem. Say **“My answer is…”** or type your reasoning and choose **Get feedback** for the second model request. The preview itself uses no model requests.
3. Check the feedback against the problem. Choose **Skip** to leave your schedule alone. To record a review, choose how hard recall was, rate your current understanding and describe one gap or strength. **I checked my answer · Save review** stores the exercise, your answer, your ratings and your observation in the learning vault. It shows when to review the topic again.
4. Choose **Back to lesson** to restore your position, playback speed and mode. An existing teaching detour keeps its original return point. **End here** closes the detour without jumping.

The selected model sees the relevant details in the preview. When you practise a prerequisite, the harder lesson question and its requirements wait until feedback. Feedback also sends the exercise and your answer. These requests omit frames, previous replies and unrelated notes. With ChatGPT selected, these details go to OpenAI. The draft clears when you interrupt, seek or close the session. A confirmed learning review survives forgetting the activity.

With questions turned off, **Try an example** still gives a worked example. Ordinary questions, examples, rewinds and skipped practice never change mastery.

## Pick up a question, take a detour or try an idea

**“Where were we?”** shows one question for this source. Its timestamp or section is independent of where you stopped watching. The assistant saves a candidate when you submit a question, even if the answer is interrupted. **Keep open** protects it through later questions. **Replay** starts five seconds before the question. **Try an example** asks the selected tutor for practice. **Later** hides it for this session, **Dismiss** rejects the suggestion and **Figured it out** retires it. These actions leave grades unchanged.

**“Hang on. What’s a derivative?”** or asking in **Teach this part** pins the original lesson while you explore a prerequisite. Ask follow-ups or scrub around, then say **“OK, back to it”** or click **Back to lesson**. The player restores the prior speed and mode. It estimates the start of the last sentence from timed cues, falling back to an eight-second lead-in. Failed playback keeps the pin. **End here** clears it without jumping. If you changed sources, reopen the saved lesson and invite the assistant again. If an article has changed, choose **End here** to clear the old pin before starting a new detour. For a heading without a section ID, return to it manually.

**“What can I build with this?”** or **More options → Find a 10-minute experiment** looks for a saved idea or project related to this source. Try a Chinese Room article with a saved puzzle-game idea. The card shows the two excerpts, why they connect and what to try. **Build together** can offer a collapsed card after an answer. The desktop briefing can also offer one. A given experiment appears proactively at most once per day.

Matching uses links, distinctive shared words and a small set of cross-topic rules. It can miss unusual connections. The proposal is an assistant note under `memories/Assistant` with references to both sources. The draft button sends both sources to the selected model for variations. The app keeps the result in the session. **Useful** and **Dismiss** suppress repeat offers. Dismissing a suggestion leaves your original notes intact.

## Parallel questions

“While you're thinking about that, what does attention mean?” opens a side answer while the main lesson explanation continues generating. **Back to answer** resumes the original speech. Use **Think in background** for a separate, standalone prompt. If you have enabled two ChatGPT models, **Brief + detail** uses two plan requests for one question. The detailed explanation waits in a separate card and never interrupts your lesson.

**Research…** opens an editable Wikipedia search for explicit review. **Search Wikipedia** sends that topic to English Wikipedia. The main model receives the topic and retrieved introductions, without a new frame or lesson excerpt. An online lookup is optional with Ollama too. These tasks are session-only. **Interrupt**, seeking, closing the session or forgetting the activity cancels outstanding tasks. [Desktop and Study Along controls](LIVE.md#side-questions-and-background-tasks)

## What runs and what stays

- On a video invitation, **Use player audio when captions are missing** starts checked. **Keep a searchable transcript of this session** starts unchecked. Review each choice before **Follow along**. Pasting timed lines is separate, and the paste stays out of the searchable transcript.
- The toolbar action uses the browser's [active tab grant](https://developer.chrome.com/docs/extensions/develop/concepts/activeTab) to identify the source. **Follow along** starts a [native messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging) process. The panel checks that the host can match approvals to displayed prompts before sending the source title or address. The extension requests no blanket website access. It never records the whole desktop or mixes computer audio into the lesson.
- A player clock drives the timeline. While following, the extension can retain up to eight changed frames for 45 seconds. Raw frames and player audio stay transient. With captions missing and audio enabled, local Whisper runs on CPU in roughly eight-second chunks, flushing on pause. Some players require pressing Play on the page. A seek drops pending context from the old timeline.
- [Assistant Models](LIVE.md#chatgpt-plan) selects ChatGPT or local discussion for new sessions. In ChatGPT mode, submitted questions send recent discussion, lesson excerpts, previous questions, local topic summaries, an unresolved question and position to OpenAI. Frames require an explicit choice under **More options** for each turn. In local mode the conversational model starts on demand. The local runtime uses Qwen3 8B for text and Qwen3-VL 2B for visual questions. Automatic selection uses wording and available evidence. Override it under **More options**. The panel shows which inputs were supplied. A local model can misinterpret them. The shared microphone defaults to Automatic (Parakeet with local Whisper fallback). Set up [Whisper Large v3 Turbo](LIVE.md#voice-modes) on the desktop to use it with this session’s pronunciation hints. **Read aloud** streams sentences through local Kokoro. See [voice modes](LIVE.md) for microphone behaviour and measurements.
- The host keeps up to 240 recent cues covering at most five minutes of advancing media, with up to 150 seconds of relevant text per question. It records played intervals and up to 160 topic groups, each with at most five short summaries. The [idle worker](WORKER.md) can combine neighbouring groups. Following quietly and grouping topics require no cloud requests.
- Managed Markdown under `memories/Activities` holds the title, source locator, progress, topic summaries, bookmarks, up to 100 session entries and the latest 50 discussion excerpts (450 characters of each question and 400 of each answer). An excerpt may mention the source text. Checkpoints run about every 30 seconds during progress, on question submission, on completed answers, on bookmarks and on orderly stop. The optional archive lives under `memories/Transcripts`. To reuse a saved transcript in a later lesson, enable the archive again for the same video version. Pasted transcripts and highlighted text do not feed topic summaries. Treat the vault and search index as private plaintext.
- Hiding the source tab, changing pages, closing the panel or ending playback stops the session. After 15 minutes without relevant progress or interaction the host closes. Loss of source messages for 45 seconds also ends the session. Long buffering or interruptions can require a new invitation. Use **Stop** before closing the browser for a confirmed checkpoint.
- **More options → Forget activity** deletes the managed activity, its topic jobs and associated transcripts across sessions. Separately created study records, source material, backups and previously shared chat content remain. A new T3 session can consult `recent_activities`, including a timestamped YouTube link. T3's configured provider can receive information returned to it. The selected discussion provider also receives the context described above.

## Setup and removal

For a new Windows checkout, follow the [README](../README.md) and choose a ChatGPT model or provision the portable Ollama runtime and both models as described in [worker setup](WORKER.md). Run from the project root before loading the extension.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[course,live,semantic,voice]"
.\.venv\Scripts\python.exe -m brain.course_audio
.\.venv\Scripts\python.exe -m brain.voice
.\.venv\Scripts\python.exe -m brain.course_host install
.\.venv\Scripts\python.exe -m brain.desktop --check
```

Run `.\.venv\Scripts\python.exe -m brain.course_host check` to test the launcher and inspect the three registrations without changing them. The ordinary install and remove commands stop if another checkout owns a registration. To switch, close active lessons, run [Set up Study Along.cmd](../Set%20up%20Study%20Along.cmd) in the intended checkout and review the paths. Load the `browser` folder from that same checkout. Reloading an extension from an old folder keeps using the old panel. To switch back to a checkout without the helper, remove the registration from the new checkout first, then run the original installer and load its extension.

The installer points the current user's Chrome, Edge and Chromium native messaging entries for `org.personal.study_along` to `data/study-host.json`. The host accepts the unpacked extension ID `icigdmfkoakehbblffgckbhnbkooeioj`. Keep the checkout in place. If the bridge is unavailable, check the ID and rerun the installer. To uninstall, remove the extension in the browser and run `.\.venv\Scripts\python.exe -m brain.course_host remove` from the original directory. This leaves saved activities and model weights in place.

## Reproduce the checks

The [spoken session](../scripts/study_session.py) uses a real Chromium player, the extension and the Python host from the current checkout. It substitutes the native transport and audio devices. It needs FFmpeg and Playwright Chromium. It works without installing the browser bridge.

```powershell
.\.venv\Scripts\python.exe -m scripts.study_session
.\.venv\Scripts\python.exe -m scripts.study_session --here --speech
```

By default the session uses fixed learner words and tutor replies. Add `--here` to start from captions without a saved question. Add `--speech` to synthesise and recognise the learner locally and render replies to a silent output. Use `--hold` to include synthetic speech, an explicit hold and a five-second pause before sending the answer. Learner audio is decoded ahead of playback. The test replays the listener events and waits for the real player to pause. It does not measure speech latency.

Add `--plan` to send the synthetic lesson to the selected ChatGPT model and show usage. The limit is two calls with `--here` or three with the opening question. Inspect the exercise and feedback for teaching quality separately.

Use disposable profiles and vaults. The browser checks require Windows speech synthesis, FFmpeg on PATH, the registered bridge, local weights and Playwright's Chromium. The test copy grants access to the fixture origin to simulate activation. Only the final command samples a public YouTube video and requires live playback. It uses a temporary signed-out profile.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[browser-test]"
.\.venv\Scripts\python.exe -m playwright install chromium
node --test tests/*.test.cjs
.\.venv\Scripts\python.exe -m scripts.course_replay
.\.venv\Scripts\python.exe -m scripts.course_smoke
$env:STUDY_VIDEO_ID = Read-Host "Public YouTube video ID for the optional test"
.\.venv\Scripts\python.exe -m scripts.course_smoke --youtube
```

The offline replay advances a synthetic clock through five hours, runs the idle job and rebuilds the index. It checks the prompts after a restart and a rewind, including a corrected measurement and an open question. It does not measure continuous audio, graphics memory or battery use during a real course.

Add `--notes 1000` or `--notes 10000` to fill the rest of the disposable vault with conflicting measurements from other lessons. The runner checks for those values before sending either question. It reports the time to rebuild the index and to open the activity in a fresh host.

For an optional signed-in run, `.\.venv\Scripts\python.exe -m scripts.course_replay --plan` sends the two synthetic questions and their lesson context to the selected ChatGPT model. It prints the answers and reported usage. Check the answers separately from the automated prompt checks.
