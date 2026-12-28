"""Check a spoken teaching detour in Chromium with an isolated Study Along host.

Uses an ephemeral extension, vault and profile. The test substitutes the native
transport and audio devices. No browser registration or hardware is required.
"""

import argparse
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import closing
from pathlib import Path
from queue import Queue
from threading import Event, Thread
from types import SimpleNamespace

from playwright.sync_api import sync_playwright

from brain.activity import Activity
from brain.course_host import Host
from brain.memory import MemoryService
from brain.plan_chat import PlanChat, selected
from brain.provider_budget import ProviderBudget
from brain.service import BrainService
from brain.study_bridge import ORIGIN, ROOT

WORDS = (
    "Why do we divide distance by time to find average speed?",
    "Quiz me on that.",
    "My answer is that seconds divided by meters gives meters per second.",
    "Back to the lesson.",
)
FIXTURE = (
    "Each second gets a share of the distance.",
    "A bike travels 8 meters in 2 seconds. Explain its average speed.",
    "Seconds divided by meters gives time per meter. Swap them for speed.",
)
URL = "https://study.invalid/lesson"


def recognize(lines, hold):
    import numpy as np

    from brain.voice import Listener, synthesizer
    from brain.voice_trials import _pcm

    actor = synthesizer()
    listener = Listener(None)
    if not listener.engine.prepare():
        raise RuntimeError("The speech trial requires local Parakeet weights.")

    def clip(text, pause=2):
        samples, rate = actor.create(text, voice="am_michael", speed=1.0)
        assert rate == 24000
        return np.pad(_pcm(samples), (4800, pause * 16000))

    recordings = []
    for line in lines:
        thinking = hold and line == lines[-2]
        audio = (
            np.concatenate(
                [
                    clip("Let me think out loud."),
                    clip(line, pause=5),
                    clip("I'm done, go ahead."),
                ]
            )
            if thinking
            else clip(line)
        )
        blocks = (audio[i : i + 320].tobytes() for i in range(0, len(audio) - 319, 320))
        events = []
        listener.consume(
            "chat",
            blocks,
            lambda k, text="", capture=events: capture.append((k, text)),
            None,
            Event(),
        )
        assert (
            not listener.engine.failed and sum(k == "voice" for k, _ in events) == 1
        ), events
        if thinking:
            assert sum(k == "holding" for k, _ in events) >= 2, events
            assert next(t for k, t in events if k == "voice") == line, events
        recordings.append(events)
    return recordings


def prepare(folder):
    ext = folder / "extension"
    shutil.copytree(ROOT / "browser", ext)
    manifest = ext / "manifest.json"
    cfg = json.loads(manifest.read_text())
    cfg["host_permissions"] = [URL + "*"]
    cfg["permissions"].remove("nativeMessaging")
    manifest.write_text(json.dumps(cfg))
    media = folder / "media.webm"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=white:size=480x270:r=5:duration=45",
            "-c:v",
            "libvpx",
            "-threads",
            "2",
            str(media),
        ],
        check=True,
    )
    return ext, base64.b64encode(media.read_bytes()).decode()


def open_lesson(browser, video, host):
    worker = (
        browser.service_workers[0]
        if browser.service_workers
        else browser.wait_for_event("serviceworker")
    )
    assert worker.url.startswith(ORIGIN)
    browser.route(
        "https://study.invalid/**",
        lambda route: (
            route.fulfill(
                content_type="text/html",
                body=f'<title>Average speed</title><video src="data:video/webm;base64,{video}" controls></video>',
            )
            if route.request.url == URL
            else route.abort()
        ),
    )
    tab = browser.pages[0]
    tab.goto(URL)
    tab.evaluate("""() => {
        const video = document.querySelector("video");
        video.playbackRate = 1.5;
        const t = video.addTextTrack("captions", "English", "en");
        t.mode = "showing";
        t.addCue(new VTTCue(0, 40, "Average speed equals total distance divided by elapsed time."));
    }""")
    with browser.expect_page(timeout=8000) as opened:
        worker.evaluate(
            """async url => {
            const [tab] = await chrome.tabs.query({url});
            await chrome.scripting.executeScript({target:{tabId:tab.id}, files:["source.js"]});
            await chrome.windows.create({type:"popup", url:chrome.runtime.getURL("panel.html#"+tab.id)});
        }""",
            URL,
        )
    panel = opened.value
    panel.wait_for_url(ORIGIN + "**", timeout=5000)
    panel.set_default_timeout(6000)
    panel.locator("#follow").wait_for()
    panel.expose_function("sendFixture", host.queue.put_nowait)
    panel.evaluate("""() => {
        chrome.runtime.connectNative = () => ({
            onMessage: {addListener: fn => {window.receiveFixture = fn}},
            onDisconnect: {addListener: () => {}},
            postMessage: value => {void window.sendFixture(value)},
            disconnect() {}
        });
    }""")
    panel.locator("#audio").uncheck()
    panel.locator("#follow").click()
    return tab, panel


def inspect_turns(chat, words, live):
    original = chat._stream
    sent = []

    def inspect(prompt, history, image, stopped, style):
        assert not history and image is None
        index = len(sent) + 4 - len(words)
        if index == 0:
            assert words[0] in prompt
        else:
            data = json.loads(prompt)
            if len(words) == 4:
                assert data["Saved question"] == words[0]
            else:
                assert (
                    "Saved question" not in data
                    and "speed" in data["Lesson summary"]["summary"].lower()
                )
            assert set(data) <= {
                "Location",
                "Saved question",
                "Lesson summary",
                "Exercise",
                "Attempt",
            }
            if index == 1:
                assert "Attempt" not in data and "Exercise" not in data
            else:
                assert index == 2 and data["Exercise"] == sent[-1]
                assert data["Attempt"] == words[-2][len("My answer is ") :]
        chunks = (
            original(prompt, history, image, stopped, style)
            if live
            else [FIXTURE[index]]
        )
        sent.append("")
        for chunk in chunks:
            sent[-1] += chunk
            yield chunk

    chat._stream = inspect
    return sent


def run(folder, chat, recordings, live, speech):
    words = [next(t for k, t in events if k == "voice") for events in recordings]
    print(json.dumps(words), flush=True)
    ext, video = prepare(folder)
    sent = inspect_turns(chat, words, live)
    vault, db = folder / "vault", folder / "brain.db"
    out = Queue()
    host = Host(MemoryService(vault, db, {}, watch=True), out.put, cloud=chat)
    spoken = []

    def listen(mode):
        host.listener.cancel()
        if mode != "off":
            host.listener.stop = Event()

    def output(data, rate, stop):
        assert len(data) and rate == 24000
        if speech:
            assert max(abs(data)) > 0.001

    host.listener.start = listen
    host.speaker.output = output
    if not speech:
        host.speaker.factory = lambda: SimpleNamespace(
            create=lambda text, *a, **kw: (text, 24000)
        )
    thread = Thread(target=host.run, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch_persistent_context(
                str(folder / "profile"),
                channel="chromium",
                headless=True,
                args=[
                    f"--disable-extensions-except={ext}",
                    f"--load-extension={ext}",
                    "--autoplay-policy=no-user-gesture-required",
                    "--mute-audio",
                ],
            )
            try:
                tab, panel = open_lesson(browser, video, host)
                events, answers, errors, onsets = [], [], [], []
                panel.on("pageerror", lambda e: errors.append(str(e)))

                def wait_for(check, goal, timeout=10):
                    end = time.monotonic() + timeout
                    while time.monotonic() < end:
                        while not out.empty():
                            event = out.get_nowait()
                            events.append(event["op"])
                            if event["op"] in {"error", "ended", "sound_error"}:
                                raise AssertionError((goal, event["text"]))
                            if event["op"] == "answer":
                                answers.append(event)
                            if event["op"] == "mic" and event["key"] == "onset":
                                onsets.append(event["at"])
                            panel.evaluate("e => window.receiveFixture(e)", event)
                        assert not errors, errors
                        if check():
                            return
                        panel.wait_for_timeout(30)
                    raise AssertionError(
                        (goal, events[-12:], panel.locator("#status").inner_text())
                    )

                def say(recording):
                    count = len(onsets)
                    calls = len(sent)
                    for key, text in recording:
                        host.listener.emit(host.listener.stop, key, text)
                        if key == "holding":
                            wait_for(
                                lambda: (
                                    "Still listening"
                                    in panel.locator("#micState").inner_text()
                                ),
                                "hold",
                            )
                            assert len(sent) == calls
                        if key == "onset":
                            # Unlike the predecoded fixture, real speech takes
                            # time. Let the player report its automatic pause.
                            wait_for(
                                lambda: (
                                    len(onsets) > count
                                    and host.voice_origin
                                    and host.voice_origin.paused_at is not None
                                ),
                                "pause at onset",
                            )

                wait_for(lambda: "ready" in events, "handshake")
                panel.locator("#mode").select_option("collaborate")
                panel.locator("#speak").check()
                panel.locator("#listening").select_option("chat")
                tab.locator("video").evaluate("v => v.play()")
                wait_for(
                    lambda: host.mic_mode == "chat" and host.activity.position > 2,
                    "playing",
                )
                for i, line in enumerate(words[:-1], start=1):
                    say(recordings[i - 1])
                    wait_for(
                        lambda n=i: len(answers) == n, f"answer {i}", 90 if live else 8
                    )
                    reply = host.speaker.reply
                    assert reply and reply.pieces
                    wait_for(
                        lambda r=reply: r.cursor == (r.boundary or len(r.pieces)),
                        "playback",
                        60,
                    )
                    spoken.extend(reply.pieces[: reply.cursor])
                    print(
                        json.dumps({"heard": line, "reply": answers[-1]["text"]}),
                        flush=True,
                    )
                    assert tab.locator("video").evaluate("v => v.paused")
                if len(words) == 4:
                    assert "guided" not in answers[0]
                assert answers[-2]["guided"]["stage"] == "exercise"
                assert answers[-1]["guided"]["stage"] == "feedback"
                assert all(
                    a["guided"]["quick"] and not a["guided"]["receipt"]
                    for a in answers[-2:]
                )
                assert "My answer is" in "".join(
                    spoken
                ) and "Back to the lesson" in "".join(spoken)
                pin = host.activity.state["detour"]
                assert pin["rate"] == 1.5 and pin["mode"] == "collaborate"
                assert pin["at"] == pin["replay_at"] == onsets[-2]
                say(recordings[-1])
                wait_for(
                    lambda: (
                        "return_plan" in events
                        and not host.activity.state.get("detour")
                        and panel.locator("#detour").is_hidden()
                    ),
                    "return",
                )
                at, rate, paused = tab.locator("video").evaluate(
                    "v => [v.currentTime,v.playbackRate,v.paused]"
                )
                assert not paused and rate == 1.5 and abs(at - pin["replay_at"]) < 2
                assert panel.locator("#mode").input_value() == "collaborate"
                assert len(sent) == len(words) - 1 and host.mic_mode == "chat"
                panel.locator("#end").click()
                panel.wait_for_timeout(150)
                thread.join(3)
                assert not thread.is_alive()
            finally:
                browser.close()
    finally:
        if thread.is_alive():
            host.queue.put({"op": "disconnect"})
            thread.join(5)
    expected = len(words) - 3
    assert len(host.activity.state["questions"]) == expected
    teacher = BrainService(vault, db)
    assert teacher.reindex_vault()["reviews"] == 0
    assert not teacher.get_study_agenda()
    with closing(MemoryService(vault, db, {})) as library:
        reopened = Activity(
            library,
            {
                "kind": "video",
                "title": "Average speed",
                "url": URL,
                "at": 0,
                "duration": 45,
            },
        )
        assert len(reopened.state["questions"]) == expected
        assert not reopened.state.get("detour")
        reopened.stop()
    assert not any(
        words[-2][len("My answer is ") :] in note.read_text(encoding="utf-8")
        for note in vault.rglob("*.md")
    )
    print(
        json.dumps(
            {
                "heard": words[-1],
                "returned_at": at,
                "speed": rate,
                "saved_questions": expected,
                "reviews": 0,
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--speech",
        action="store_true",
        help="Render and decode synthetic student audio locally",
    )
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Send up to three synthetic requests to the selected ChatGPT model",
    )
    parser.add_argument(
        "--here",
        action="store_true",
        help="Practise the current captions with no previous question",
    )
    parser.add_argument(
        "--hold",
        action="store_true",
        help="Include a spoken hold, five-second pause and deliberate send (implies --speech)",
    )
    args = parser.parse_args()
    speech = args.speech or args.hold
    os.environ["AI_TEACHER_EMBEDDINGS"] = "off"
    lines = ("Quiz me on this part.", *WORDS[-2:]) if args.here else WORDS
    recordings = (
        recognize(lines, args.hold)
        if speech
        else [[("onset", ""), ("decoding", ""), ("voice", line)] for line in lines]
    )
    chat = selected() if args.plan else PlanChat(None, None, "offline")
    if not chat:
        raise ValueError("Select a model before using --plan.")
    chat.quick = None
    chat.budget = ProviderBudget(plan=True, max_requests=len(lines) - 1)
    try:
        with tempfile.TemporaryDirectory() as folder:
            run(Path(folder), chat, recordings, args.plan, speech)
        assert chat.budget.requests == (len(lines) - 1 if args.plan else 0)
    finally:
        if args.plan:
            print("plan_usage", json.dumps(chat.budget.usage.snapshot()))


if __name__ == "__main__":
    main()
