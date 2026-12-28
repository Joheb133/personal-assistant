# What would make the assistant worth coming back to?

All seven ideas have pilot implementations. Start with the [testing brief](TEST-BRIEF.md) or see [verification notes](STATUS.md). The descriptions below preserve the original goals and the checks that motivated them.

## 1. Remember the question that was still open

Imagine stopping a backpropagation lecture after asking why gradients get multiplied. Tomorrow, “Where were we?” should offer the timestamp, a sentence about the disagreement or uncertainty, and one choice. “You asked why multiplication works through a chain. Want to replay the diagram or try a tiny example?”

- Keep the last explanation, the learner’s own words and any verified practice result separate. Label a possible gap as a guess. A pause alone establishes nothing about understanding.
- Save a single return point when the user asks a question, moves on or stops. Use the existing activity reference, original timestamp and a link to the current project if one exists.
- In a fresh session, check whether the learner can resume within 30 seconds. Count wrong assumptions and ignored suggestions. Let “we figured that out” retire the question.

## 2. Make an interruption a detour you can return from

“Hang on. What’s a derivative?” should pause the original lesson and pin a return point. Teach with a small example. “OK, back to it” should restore the original speed and replay the last sentence before the detour. If the video changed, offer the saved link and ask before following it.

Start with a single saved detour. Check that the tutor never loses the original timestamp after two rewinds and a restart. Count a review only after an explicit practice attempt.

## 3. Turn curiosity into a small experiment

Suppose a discussion of John Searle’s Chinese Room overlaps with an existing game-prototype idea. The assistant could suggest a two-player puzzle in which one person follows a rulebook to answer unfamiliar symbols and the other tries to determine what the first person understands. A useful follow-up would be “What result would actually change your view?”

Keep the generated connection separate from the original idea. Show which two observations motivated it. Offer one ten-minute experiment during the next relevant conversation. If dismissed, avoid sending another variation of the same suggestion.

## 4. Make a voice session fast without keeping the GPU busy all day

**Available on request.** Enable preloading on speech in either client. [Timing results](LIVE.md#onset-preloading) cover ten pairs per policy. Real workstation contention still needs a trial.

The warm text model delivered a short reply in under a second in a synthetic trial. Loading it from idle added several seconds. The speech synthesiser alone was already quick.

Try warming the selected reasoning model when the user says “Hey Jarvis” or opens a deliberate conversation. Leave silent course following cheap. Compare ten first questions and ten follow-ups with cold loading, wake-triggered loading and a short keep-alive. Measure first audible sound, idle GPU memory and impact on other applications. Keep the change only if the median and slowest turns improve without noticeable contention.

## 5. Let the assistant know when it misheard you

**Available.** Enable speech review to edit before submitting. Spelling hints stay in the session. See [voice controls](STUDY.md#talking-while-watching).

A small, temporary “I heard…” line would let the learner correct “back propagation” or a name before it becomes part of a discussion. Start with a correction button and an in-session pronunciation list drawn from the current chapter. Never save the raw microphone recording. A correction should update the question once and leave the original lesson position intact.

Before adding a better voice, run a headset trial with a real lecture at 1.5×. Include a cough, a long thinking pause, an interruption, a nearby speaker and a deliberately similar wake phrase. Track false activations, truncated questions and whether the assistant hears itself. Keep push-to-talk available.

## 6. Give the stronger model a small, inspectable question

**Available.** [Take this to T3](STUDY.md#take-this-to-t3) creates an editable prompt. The learner controls the transfer. Returned text needs a separate save.

For a difficult step, offer “Take this to T3”. Preview exactly what would be supplied, typically a question, timestamp, a few relevant sentences and the local model’s explanation. Let the user remove material before sending. Keep raw audio, the rest of the course and unrelated memories local. Bring the answer back with its source and mark any remaining uncertainty.

## 7. Make forgetting useful

**Available.** Desktop and T3 briefings can offer one item per rolling week. A new [practice vault](../Try%20Assistant.cmd) includes a due sample so you can test the controls immediately.

A weekly briefing could surface a single unfinished item that has become relevant again. “You saved a five-hour course. You have a 12-minute section left in this chapter. Continue, save it for later, or drop it?” Only claim a chapter length when the player supplies it. Avoid treating everything saved as a commitment.

Judge the system by how often it helps resume learning or start work. A growing collection of notes alone is a poor measure of success.
