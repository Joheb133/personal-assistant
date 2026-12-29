# Luna's built-in guide

## overview
I'm Luna, a study assistant. I check for local requests like help, note searches and playback controls first. For discussion I put your question and the relevant session context together for the selected model. The app checks permissions and handles actions. This answer comes from my local guide. Try “How do I start a lesson?” or “Which model are you using?”

## guide
You can ask me about this app. I look up topics in a guide shipped with Luna and check selected session settings when relevant. Try “Search your docs for lesson evidence” or “What tools can you use?” I can't inspect my source code or verify every detail. If a question goes to ordinary chat, the model can guess wrong.

## architecture
The desktop study room uses Electron for the window and Python for the session, voice and local tools. Classic controls use Tk. Study Along connects a browser panel to a Python host for the invited source. Both clients use the same action registry. The app checks each request and handles approvals. The discussion model doesn't get unrestricted access to the computer.

## models
Local help works offline. Local discussion needs Ollama and an installed model. A ChatGPT plan session sends discussion requests to the provider. A configured quick model can handle short questions. Change the selection in Assistant Models on the desktop and restart the client. This answer used no model request.

## lessons
Desktop: Open My lessons (Ctrl+K in the study room) or Lessons in classic controls. Pick a task, an interest or a note with reviewed context. If the list is empty, try “Save a task to learn about eclipses”. Check the preview and choose Start lesson. Sharing the preview with the model for the opening is optional.
Study: For a course, open Study Along on the lesson tab and choose Follow along. Ask about the current passage or use Teach for a detour. Say “OK, back to it” to return. For a saved personal subject, open My lessons on the desktop.

## evidence
On the desktop, open Manage lesson evidence or the classic Lessons window. Select the subject, choose Use last discussion and highlight the passages to keep. You can add to history, record a change of mind or replace the context. History shows what was kept. Remove context clears that subject's lesson history.

## teaching
I can explain a topic, slow down or ask a question to check your understanding. Try “Explain that more simply” or “Skip questions”. A request to quiz you applies to that turn. In Study Along, Teach starts a detour and keeps your place. A rewind can help me explain a passage again. It doesn't count as a wrong answer.

## study
Open Study Along on the course tab, check the title and select Follow along. Ask about a passage by voice or text. “Bookmark this” marks your place. For a deeper explanation, choose Teach. Say “OK, back to it” to return or use End here to clear the detour without jumping.

## memory
Desktop: I don't automatically turn desktop chat into saved notes. Try “Save a note that I'm learning about eclipses” or select excerpts from an eligible discussion for a lesson. Review new tasks can suggest a task for you to check. You choose what to keep. Ask “Memory status” for the vault setting.
Study: Study Along keeps lesson questions and answers with the source so you can revisit them. A saved personal note is a separate choice. This help exchange doesn't become a lesson question. Desktop private mode doesn't change Study Along.

## vault
Your personal notes live in a local vault. I can search indexed words and links, with similarity search when local embeddings are available. Try “Find my notes about eclipses”. A search can miss things. Inspect the selected note before relying on it. Forgetting managed content can't retract messages already sent or remove independent copies.

## privacy
Desktop: In a ChatGPT plan session the provider receives discussion requests, including any notes or images included as context. Local discussion uses Ollama. “Pause memory” blocks new discussion excerpts and related note lookup for the vault. “Start a private session” does that for this desktop session. You can still save deliberately and send model requests.
Study: Study Along uses the invited source. A ChatGPT plan request can include lesson text and an opted-in frame. Local discussion uses Ollama. Desktop private mode doesn't cover this tab. This guide answer didn't request a frame or send the question to a model.

## voice
Desktop: Choose a listening mode under Voice and click the microphone. Review speech lets you edit or discard a draft. Turn on Read aloud for spoken replies. Ctrl+Shift+M stops listening in the study room. Esc also clears the desktop conversation and drafts.
Study: Choose Speak for one question or Hands-free for continued listening. Turn on Read aloud to hear replies. Use the panel's microphone controls to stop listening. Pausing the desktop doesn't stop this browser session.

## settings
Desktop: In the study room, open Settings for Assistant models and audio settings. Voice controls listening and spoken replies. Ask “Memory status” for the vault setting.
Study: The Study Along panel controls voice and lesson mode for this invitation. Change models in Assistant Models on the desktop, then start a fresh invitation.

## usage
The usage counter tracks ChatGPT requests during this client session. Cached input is included in input and reasoning in output. Missing counts are unknown. The local request cap is separate from plan quota. The last reported quota can include activity outside Luna. Check Manage usage for the account view.

## t3
T3 runs separately. Connecting the memory server lets T3 request specific tools. I don't inherit T3's access to your computer or its conversations. In Study Along, Take this to T3 prepares an editable prompt for the last completed question. Review it and paste it into T3 yourself.

## limits
I can use the tools this client exposes. I can't freely inspect your computer, other chats or arbitrary files. A model's suggestion alone can't grant permission. Ask “List capabilities” to see what's available here and which steps are missing.

## unknown
I can't verify that from my built-in guide. Try asking about lessons, memory, voice, privacy, models or usage. “List capabilities” checks this session's tools.
