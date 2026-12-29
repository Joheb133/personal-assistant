# Why build Athena?


The user wants one personal assistant that helps him learn, think, create and follow through. Teaching is its first specialty. The test of a useful assistant is what he can do after the conversation ends.

**Athena should become more capable through general-purpose tools, knowledge and reasoning.** A new goal should rarely require a software update. If Athena can already retrieve a lesson and search project ideas, it should be able to suggest a way to practise that lesson by building something. It should know when evidence is missing, ask for a decision when necessary and leave the user in control of consequential actions.

## The problem behind the project

A large vault becomes hard to use when collecting material is easier than revisiting it.

The assistant should do the routine work of finding a source, recovering the reason it mattered and connecting it to something worth doing now. The user should be able to inspect and correct the underlying notes without becoming responsible for maintaining the system every day.

## What success looks like

These are product goals. Check [current coverage](STATUS.md) before assuming any flow works end to end.

- **A passing curiosity becomes a lesson when the time is right.** the user comes across John Searle while thinking about AI and the mind. Keep the question and why it interested him. Weeks later, bring the Chinese Room into a relevant discussion. He gets to decide whether to start studying it.
- **A long course stays watchable.** He watches at 1.5×, rewinds, pauses and asks what the lecturer meant. Ground the answer in that moment. If he takes a detour to understand a prerequisite, help him return to the original question and the right point in the video. He should be free to take his own notes or take none.
- **A vague memory is enough to get started.** “Wasn't there a video idea about filming seasonal changes?” Find the original thought, show the evidence and distinguish later interpretations. If nothing fits, say so.
- **Creative work continues across interests.** A scene in a film suggests a game mechanic. Explore why the scene worked, connect the idea to an existing prototype and suggest a small experiment. On returning to the project, recover the reasoning while leaving the viewing session behind.
- **Everyday requests stay small.** A question during a game or a request to skip a song should take as little attention as possible. Let the user keep doing what they were doing.

## What belongs in scope

Remember shared experiences across subjects. Give the user control over participation, retention and sharing. Make room for initiative during idle time and for quiet when nothing useful needs saying. The assistant can do valuable work without running a conversational model continuously.

Natural timing, personal understanding and continuity matter because they make collaboration easier. A simulated relationship, elaborate persona or continuous awareness can wait. A broader capability earns its place when it removes work, improves understanding or helps turn an idea into action.

## How to judge a proposed change

Ask what the user will be able to do more easily. Identify what the assistant needs to observe, what survives a restart and how a mistaken inference can be corrected. Describe a realistic failure and how to reproduce it. If the feature adds another recurring task for the user, explain why the benefit is worth that cost.

See the [roadmap](ROADMAP.md) for how these goals evolved, [preferences](PREFERENCES.md) for interaction choices, [decisions](DECISIONS.md) for engineering tradeoffs and the [specification](SPEC.md) for requirements.
