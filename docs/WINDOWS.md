# Discuss a window or control a player

The [desktop client](LIVE.md) can inspect one selected window, briefly follow it or operate a Windows media session. These are separate requests. Capture starts off. Practice mode disables native access.

## What to say

| Request | Expected result |
| --- | --- |
| “What app am I using?” | Names the foreground executable once. Captures no pixels. |
| “What episode is this?” | Reads the title and position exposed by a matching Windows video session. Details depend on the player. |
| “What's on my screen?” | Takes one snapshot of the foreground window and opens a review. |
| “Watch this game.” | Buffers low-rate frames of the invited window locally. |
| “Which car just went past?” | Offers up to three chronological frames from around the start of the question. |
| “What happened 10 seconds ago?” | Looks for a close sample at that time. Reports a gap if the moment was missed. |
| “Listen to this player.” | Requests local transcription of an eligible player, without collecting frames or keeping an audio replay. |
| “Watch this window with audio and transcription.” | Enables all three inputs for an eligible player. |
| “What did she say?” | Offers the recent transcript for review if transcription was enabled. |
| “Replay the last few seconds of audio.” | Plays up to eight seconds of contiguous audio locally if audio replay was enabled. |
| “Use this once.” | Approves the open review for the displayed question and discussion model. |
| “Stop following.” | Revokes capture and drops buffered evidence and pending review. |
| “Skip this song.” | Requests a single track change on the matching Windows music session, even while a game has focus. |

Make a voice request while the intended window has focus. To choose it manually, open **Tasks & capture → Window → List windows**. Select the app, then **Snapshot** for one image or **Watch** for the selected inputs. Choose **Frames**, **App audio** or **Transcribe** independently. Changing the inputs or replay length stops the current capture. **Discuss with** selects a recent frame. Switching focus never moves the invitation to a different window.

To point without speaking, enable the optional shortcuts under **Window**. **Ctrl+Alt+J** takes a snapshot and **Ctrl+Alt+K** clears capture. **Stop & clear**, closing the panel or minimising Athena also releases the shortcuts. **Esc** in the room clears the desktop session, including drafts and microphone activity.

## Limits and privacy

- The client binds a window by handle, process ID, executable and title. Closing, minimising or renaming it can end the invitation. Exclude an executable with `--exclude KeePass.exe`. Exclusions apply across windows of that executable. A window can still contain private information, so review the excerpt before sharing. A browser may reuse a window and title for multiple tabs. Prefer [Study Along](STUDY.md) for a single tab.
- Replay defaults to 60 seconds. Choose 30–120 seconds under **Window**. The local ring also evicts by size (16 MiB) and count (240 samples). Frames normally arrive about once per second. An expensive capture backs off to about once every three seconds. Fast events can be missed. The client clears replay after 15 minutes without interaction.
- A blank or protected picture can make a question unanswerable. The client never widens the target to a monitor. Before sharing, focus Athena and check the question, excerpt and destination. Scroll to the end of the preview to enable **Use this once**. If the image fails to load, cancel and retry. Losing focus invalidates the current review. Check it again before replying. Approval expires with the evidence. Material already sent to a provider cannot be recalled.
- Application audio uses process loopback. Windows can include descendant processes. The adapter limits capture to a single visible VLC, mpv or Media Player Classic window with no child processes. It rechecks identity and isolation, drops audio and transcript evidence on failure, and never opens a system-wide loopback stream. The executable allowlist limits scope and cannot detect unrelated content mixed inside an allowed player. The mic remains independent.
- Transcription uses the local English Whisper weights used by [Study Along](STUDY.md). Audio and transcription are independently optional. Two-second blocks can leave the latest words pending. The ring stores signed 16-bit mono audio at 16 kHz only if audio replay was requested. A discussion can use reviewed text. It never uploads PCM.
- Windows media controls require the player to publish a compatible session. Try “Pause the video”, “Resume the music” or “Previous track”. Specify the player if prompted. Repeated sessions for the same application can remain ambiguous. The client rechecks the target and looks for a changed track or playback state. It reports an unconfirmed request without retrying. Finding and playing a new recording by name still needs a catalogue integration.

## Capture backends and repeatable checks

The default window backend is PrintWindow. To try Windows Graphics Capture for an accelerated window, set `AI_TEACHER_CAPTURE=wgc` before launching the client. This uses [capturekit](https://pypi.org/project/capturekit/) with a window handle and a client-area crop. Windows may show a capture border. Both modes can fail on protected surfaces. The pinned capturekit version also supplies an in-memory process audio backend. Retest both after any dependency change.

The following PowerShell trial includes two native checks that are skipped by ordinary test runs. Each starts its own silent offscreen fixture. The rest of the cases use synthetic frames, audio, player states and conversation turns. No check operates a real player, opens a microphone, calls a model provider or inspects a personal window.

```powershell
$env:AI_TEACHER_WINDOWS_FIXTURE = '1'
try {
    .\.venv\Scripts\python.exe -m pytest -q -s tests/test_windows.py tests/test_replay.py tests/test_windows_fixture.py tests/test_desktop_context.py
} finally {
    Remove-Item Env:AI_TEACHER_WINDOWS_FIXTURE
}
```

In the 27 December 2026 development trial, both paths preserved the red shape in the 640 × 360 fixture. Five captures per path had median times of 16.6 ms for PrintWindow and 100.7 ms for Windows Graphics Capture, including identity validation and replay ingestion. The silent child process stream opened and closed without an error. Real gameplay performance, protected streaming services, audible player isolation, physical shortcuts and live media playback still require device trials.
