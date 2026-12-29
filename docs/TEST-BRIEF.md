# Optional checks with your own voice and apps

[Test Assistant.cmd](../Test%20Assistant.cmd) runs the quick offline checks automatically. See [automated simulations](SIMULATION.md) for voice, conversations, failures and longer histories. The checks below are optional. Pick whichever matters to you, especially how the assistant sounds, when it interrupts or how well a lesson fits your level.

For a short trial, try the headset examples below with a topic you know. For the full walkthrough allow about 15 minutes. Stop at the first point where you have to manage the app instead of learning.

## Before you start

- Reload Study Along in `chrome://extensions` or `edge://extensions`, then refresh the lesson tab. For first-time setup, see [Study Along](STUDY.md#first-use-on-this-pc).
- Reconnect **ai-teacher-brain** in T3 or start a fresh session with the updated server. The second-opinion check uses `return_study_answer`.
- Use a non-sensitive question. The practice app below has its own temporary vault. **Study Along and T3 still use your regular vault.** Study Along saves discussion excerpts, even if you leave transcript archiving off.

## 1. Test the briefing and your own voice · 3 minutes

Double-click **[Try Assistant.cmd](../Try%20Assistant.cmd)**. Check for **Temporary vault** in the [Athena study room](LIVE.md#athena-study-room). These desktop notes disappear on close. Saved audio device and voice choices are shared.

1. Ask “Give me a briefing”. You should get one reading-tracker reminder. Say “Remind me next week” or “Drop the weekly reminder”. Request another briefing. The reminder should stay gone. “Suggest an experiment” should connect the Chinese Room to a two-player puzzle. Would you actually try it?
2. In **Settings → Audio settings → Conversation**, enter `John Searle, backpropagation` under **Session spellings** and choose **Apply conversation settings**. Close the dialog with ×. Enable **Review speech** and **Read aloud** under **Voice**. Select the mode named for your wake phrase, click the microphone and say the phrase alone. Wait for “Yes?” and ask “How would John Searle describe understanding?”
3. Check **Voice draft**, change one word and choose **Send**. With a tutor model, expect one reply to the edited question. Review turns the mic off. Close the practice window before testing the browser.

### Compare the voices and timing

The temporary trial needs portable Ollama for model answers. If the study room reports **No tutor model**, you can still try a reminder or a lesson preview. For your selected ChatGPT model, open **[Start Assistant.cmd](../Start%20Assistant.cmd)** and check the model name below the question box. Turn on **Read aloud** and choose the mode ending in **+ follow-ups**. In the study room click the microphone to start. Try these with headphones.

1. Ask “Are sirens from Greek mythology?” Interrupt with “Wait, do Romans have a mythology?” Listen for a direct reply. If it hears “iron”, try “No, I said siren.” Check for an extra spoken acknowledgement or a clipped first consonant.
2. Ask “How does compound interest work?” If it pauses before the example, say “Go on”. Try “Repeat the last sentence” and then “Read the rest” on a longer answer. In **Audio settings**, compare voices using **Save and test output**. Re-enable the mic after saving.
3. Say “I'm tired, no questions. Explain recursion.” Expect a pause without a check-in. Then try “What makes a quiet scene in a film feel tense?” The discussion should play continuously.

## 2. Try to learn something · 7 minutes

Open a YouTube course of your choice at 1.5×. Press **Alt+Shift+J**, check the title and choose **Follow along**. Keep the lesson tab visible. Use CC if available.

For a first impression, try learning a single idea with headphones, **Read aloud** and **Hands-free**. Ask about something that puzzled you. Say **“Quiz me on that”**, then **“My answer is…”** and think it through. For a longer pause, start with **“Let me think out loud”** and finish with **“I'm done, go ahead”**. Say **“Back to the lesson”** when ready. The useful question is whether you can explain the idea on your own afterwards. The checks below are optional.

1. Enable **Review speech before sending**. After a meaningful sentence press **Alt+Shift+Q** with the lesson focused. Ask about it. Correct a technical word and send once. Check that the question points to the right moment. **More options → Pronunciation hints** can help with recurring errors.
2. Choose **Keep open**. Say or type “Hang on. What’s a derivative?” Ask for an example. Scrub twice, **Stop**, reopen Study Along and follow again. Say or type “OK, back to it.” Expect the original lesson at 1.5× with a short lead-in. Allow a few seconds of timing error. If the seek fails, the return button should remain.
3. Ask “Where were we?” Can you recover your original question in under 30 seconds? Try **Replay** or **Try an example**. Say “We figured that out” when ready. Check whether the explanation was correct and useful.
4. Turn review off. With **Hey Jarvis** and **Read aloud**, interrupt one reply by saying the wake phrase again. Try a cough, a similar phrase like “Hey Travis”, a long thinking pause and nearby speech. Count false starts, cutoffs and whether the assistant hears itself. **Interrupt** should leave the mic off.

## 3. Get a second opinion · 3 minutes

After a normal local answer, choose **Take this to T3**. Delete a sentence. Check the preview includes only what you want to share. **Copy for T3**, paste into a fresh T3 chat and verify the deleted sentence is absent before sending. Keep the source visible alongside T3. The return code lasts ten minutes.

Expect a reply in the panel with a source and uncertainty. If it stays blank, record what T3 said about the tool and try pasting into the three fields. **Save with this question** keeps the second opinion separately. **Close and clear** discards the panel draft. Neither clears clipboard history or the T3 chat. End with **Stop**.

## 4. Check your boundaries · 2 minutes

Open **Start Assistant.cmd** for the regular vault. Try “Find my notes about…” with a vague description of an idea you know is there. Was the right note easy to identify? While looking at a harmless diagram, say “Watch this window”, then “What just happened?” Focus Athena and scroll through the proposed evidence. Verify the destination. Use “Stop following” to discard it or “Use this once” to discuss it. Press **Esc** in the assistant. Check that the attachment and microphone clear. Stop testing if you see unrelated content, the wrong window or capture continuing after stop. [Windows instructions and limitations](WINDOWS.md)

## During normal use

- **Speed.** Compare two short text-only voice questions with **Preload on speech** off and on. On desktop change the switch under **Audio settings → Conversation** and choose **Apply conversation settings**. In Study Along it is under **More options**. Preloading applies only to local discussion. Leave at least 75 seconds idle before each pair. Use the same question and turn off review. Judge the delay from finishing the question to hearing speech and any stutter in your normal apps. Leave preload off if it gets in the way.
- **Long sessions.** During a real course, check a late timestamp, a rewind and a diagram. Notice lag, memory growth and whether the assistant admits missing context. Try a wiki selection and return to it another day. No need to sit through five hours for this test.
- **After a week.** Ask for a briefing in your regular vault. Look for one relevant unfinished item, or none if nothing qualifies. Did it lead to action? Did a dismissed idea or dropped reminder reappear? A chapter duration needs actual player data.

## Send back a short report

Copy only the lines that matter. Redact private content. A timestamp and what you expected are more useful than a recording.

```text
Browser / headset / model in T3 —
Most useful moment —
First point of friction, exact words or buttons, timestamp —
Expected / happened instead —
False wakes / cutoffs / echo —
First reply / follow-up delay, preload off vs on —
Would I use it again tomorrow? Why?
```
