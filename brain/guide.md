# Athena's built-in guide

## overview
I'm Athena, your study assistant. If you see GPT-6 Luna, that's the name of the selected model. I check for local requests like help, note searches and playback controls first. For discussion I put your question and the relevant session context together for the selected model. The app checks permissions and handles actions. This answer comes from my local guide. Try “How do I start a lesson?” or “Which model are you using?”

## guide
You can ask me about this app. For open-ended app questions the configured discussion model can select up to three sections of the bundled guide, then answer using those sections and relevant settings. These two requests omit previous chat, notes and lesson material. “Search your docs for lesson evidence” and “What tools can you use?” work locally. I can't inspect arbitrary source code or verify every detail.

## architecture
The Windows study room and its settings use Electron. Python handles the session, voice, provider accounts and local tools. Study Along connects a browser panel to a Python host for the invited source. Both clients use the same action registry. The app checks each request and handles approvals. The discussion model doesn't get unrestricted access to the computer.

## models
Local help works offline. Local discussion needs Ollama and an installed model. A ChatGPT plan session sends discussion requests to the provider. A configured quick model can handle short questions. Open Settings → Assistant models in a regular desktop session or use Assistant Models.cmd on its own. Test and use sends a short request to each distinct model. Restart Athena or begin a new Study Along invitation for the change to take effect.

## lessons
Desktop: Open My lessons (Ctrl+K). Pick a task, an interest or a note with reviewed context. If the list is empty, try “Save a task to learn about eclipses”. Check the preview and choose Start lesson. Sharing the preview with the model for the opening is optional.
Study: For a course, open Study Along on the lesson tab and choose Follow along. Ask about the current passage or use Teach for a detour. Say “OK, back to it” to return. For a saved personal subject, open My lessons on the desktop.

## evidence
On the desktop, open My lessons and select a subject. Choose Use last discussion, highlight your explanation and select My explanation. You can also select a question or feedback from a completed answer. Check Selected excerpts before choosing Save selection. History shows what was kept locally. Resolve or remove evidence lets you withdraw it. Only the lesson preview can be shared for an opening.

## teaching
I can explain a topic, slow down or ask a question to check your understanding. Try “Explain that more simply” or “Skip questions”. A request to quiz you applies to that turn. In Study Along, Teach starts a detour and keeps your place. A rewind can help me explain a passage again. It doesn't count as a wrong answer.

## study
Open Study Along on the course tab, check the title and select Follow along. Ask about a passage by voice or text. “Bookmark this” marks your place. For a deeper explanation, choose Teach. Say “OK, back to it” to return or use End here to clear the detour without jumping.

## memory
Desktop: I don't automatically turn desktop chat into saved notes. Try “Save a note that I'm learning about eclipses” or select excerpts from an eligible discussion for a lesson. In My lessons → Manage lesson evidence, opt into Review new tasks to review a reminder and excerpts together. You choose what to keep. Ask “Memory status” for the vault setting.
Study: Study Along keeps lesson questions and answers with the source so you can revisit them. A saved personal note is a separate choice. This help exchange doesn't become a lesson question. Desktop private mode doesn't change Study Along.

## vault
Your personal notes live in a local vault. I can search indexed words and links, with similarity search when local embeddings are available. Try “Find my notes about eclipses”. A search can miss things. Inspect the selected note before relying on it. Forgetting managed content can't retract messages already sent or remove independent copies.

## privacy
Desktop: In a ChatGPT plan session the provider receives discussion requests, including any notes or images included as context. Local discussion uses Ollama. “Pause memory” blocks new discussion excerpts and related note lookup for the vault. “Start a private session” does that for this desktop session. You can still save deliberately and send model requests.
Study: Study Along uses the invited source. A ChatGPT plan request can include lesson text and an opted-in frame. Local discussion uses Ollama. Desktop private mode doesn't cover this tab. Guide questions skip source evidence and frames.

## voice
Desktop: In Settings under Wake phrase, choose Use Athena or type one to four words and save. Saving leaves the mic off. For devices, output tests and recognition, open Settings → Audio settings. Choose the named listening mode, click the microphone, say the phrase alone (“Athena” or “Hey Athena” for the Athena preset) and wait for “Yes?”. Custom phrases use local transcription of short speech clips. Review speech lets you edit or discard a draft. Turn on Read aloud for spoken replies. Ctrl+Shift+M stops listening in the study room. Esc also clears the desktop conversation and drafts.
Study: Choose Speak for one question or Hands-free for continued listening. To use a wake phrase, open Audio settings, choose Athena or type one to four words and save. Select the named listening mode, say the phrase alone (“Athena” or “Hey Athena” for the Athena preset) and wait for “Yes?”. Custom phrases use local transcription of short speech clips. Turn on Read aloud to hear replies. Use the panel's microphone controls to stop listening. Pausing the desktop doesn't stop this browser session.

## streaming
With Read aloud on, Athena can start speaking while the model is still generating. Incoming text collects until a sentence boundary or newline. Long passages split near a word boundary by about 170 characters. Each piece queues for local text-to-speech (TTS). The end of the stream flushes any leftover text. Short replies may finish generating before you hear them.

## latency
Time to first speech includes the model's first usable phrase, speech synthesis and playback startup. A short opening like “Yes.” can wait for the following explanation. A number ending in a period may wait for a possible decimal. Quiet mode can also hold text while filtering questions. Local controls can arrive as a complete reply. Guide selection is silent until the answering step.

## interruptions
Cancelling a turn signals the worker to stop. The client ignores late results from a replaced turn. Speech has a separate queue and playback can pause while text continues. Cancelling a provider request after dispatch can still consume usage. Pausing playback alone doesn't erase the conversation.

## drafts
When a spoken thought is held, 30 seconds of silence moves the unfinished draft to review and switches off the microphone. Continue speaking adds another dictation. Review the text and submit or discard it. Speech recognition can make mistakes and can't reliably identify the speaker.

## practice
In Study Along, “Quiz me on this part” starts quick practice using the current source. Give your reasoning to get feedback, then return to the lesson. Quick practice doesn't add an agenda entry or a formal assessment. Scheduled review requires a separate guided practice choice and confirmation.

## budget
Model requests share a client session limit. The app checks encoded input size and can trim older optional history. Overlarge required context can prevent a request. A guide lookup reserves room for two calls together and frees unused slots. A reservation alone doesn't spend a request.

## settings
Desktop: Open Settings for Assistant models, Audio settings, Learning history, Wake phrase and Include related notes. In Audio settings, choose Whisper Large v3 Turbo under Transcription for optional Vulkan recognition. Use Download & set up (about 1.67 GB) if needed, then Save audio. With the mic off, use Compare speech to compare local transcripts and times without saving the clip or switching models. Under Conversation, apply up to eight session spellings, feedback or local preloading. Voice controls listening and spoken replies. Tasks & capture has Tasks for background results and Window for invited capture. Focus Athena and review the full preview before approving a search or sharing evidence.
Study: The Study Along panel controls voice and lesson mode for this invitation. Change models in Assistant Models on the desktop, then start a fresh invitation.

## usage
The usage counter tracks ChatGPT requests during this client session. Cached input is included in input and reasoning in output. Missing counts are unknown. The local request cap is separate from plan quota. The last reported quota can include activity outside Athena. Check Manage usage for the account view.

## t3
T3 runs separately. Connecting the memory server lets T3 request specific tools. I don't inherit T3's access to your computer or its conversations. In Study Along, Take this to T3 prepares an editable prompt for the last completed question. Review it and paste it into T3 yourself.

## limits
I can use the tools this client exposes. I can't freely inspect your computer, other chats or arbitrary files. A model's suggestion alone can't grant permission. Ask “List capabilities” to see what's available here and which steps are missing.

## unknown
I can't verify that from my built-in guide. Try asking about lessons, memory, voice, privacy, models or usage. “List capabilities” checks this session's tools.
