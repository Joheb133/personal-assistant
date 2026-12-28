"""Exercise the unpacked extension, native bridge and local inference in a disposable Chromium profile."""

import argparse
import base64
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from brain.handoff import return_study_answer
from brain.memory import MemoryService
from brain.study_bridge import ORIGIN, ROOT


def run(folder, youtube=False, plan=False):
    if plan and youtube:
        raise ValueError("The live plan test uses synthetic content only.")
    ext = folder / "extension"
    shutil.copytree(ROOT / "browser", ext)
    manifest = ext / "manifest.json"
    cfg = json.loads(manifest.read_text())
    # Only the test build can inject without a toolbar click, and only on the fixture.
    pattern = "https://www.youtube.com/*" if youtube else "https://study.invalid/*"
    cfg["host_permissions"] = [pattern]
    manifest.write_text(json.dumps(cfg))
    media = folder / "media.webm"
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            """
        Add-Type -AssemblyName System.Speech
        $v=[System.Speech.Synthesis.SpeechSynthesizer]::new()
        $v.SetOutputToWaveFile((Join-Path $PWD 'audio.wav'))
        $v.Speak('The gradient describes the direction of steepest increase. We use the chain rule to multiply the local derivatives. The diagram shows a bright red square on a white background.')
        $v.Dispose()
    """,
        ],
        cwd=folder,
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=white:size=480x270:r=5:duration=45",
            "-stream_loop",
            "-1",
            "-i",
            str(folder / "audio.wav"),
            "-t",
            "45",
            "-c:a",
            "libopus",
            "-vf",
            "drawbox=x=100:y=50:w=115:h=115:color=red:t=fill",
            "-c:v",
            "libvpx",
            "-threads",
            "2",
            str(media),
        ],
        check=True,
    )
    env = dict(
        os.environ,
        AI_TEACHER_DB_PATH=str(folder / "brain.db"),
        AI_TEACHER_VAULT_PATH=str(folder / "vault"),
        AI_TEACHER_LEGACY_VAULTS="{}",
        AI_TEACHER_LOCAL_ONLY="0" if plan else "1",
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            str(folder / "profile"),
            headless=True,
            channel="chromium",
            env=env,
            args=[
                f"--disable-extensions-except={ext}",
                f"--load-extension={ext}",
                "--autoplay-policy=no-user-gesture-required",
                "--mute-audio",
            ],
        )
        try:
            worker = (
                browser.service_workers[0]
                if browser.service_workers
                else browser.wait_for_event("serviceworker")
            )
            assert worker.url.startswith(ORIGIN), worker.url

            def handle(route):
                if route.request.url.endswith("media.webm"):
                    route.fulfill(path=media, content_type="video/webm")
                elif route.request.url.endswith(("lesson", "audio")):
                    video = base64.b64encode(media.read_bytes()).decode()
                    route.fulfill(
                        content_type="text/html",
                        body=f"""<title>Timeline fixture</title><video src="data:video/webm;base64,{video}" controls></video>""",
                    )
                else:
                    route.fulfill(
                        content_type="text/html",
                        body="""<title>John Searle and the Chinese Room</title>
                         <article><h2 id="s">Tracing</h2><p>The rare bird has a yellow tail.</p></article>""",
                    )

            browser.route("https://study.invalid/**", handle)
            tab = browser.pages[0]
            tab.on("pageerror", lambda e: print("Page error", str(e)[:160], flush=True))

            def open_panel(archive=False, pasted=None):
                with browser.expect_page(timeout=8000) as opened:
                    worker.evaluate(
                        """async pattern => {
                  const [t]=await chrome.tabs.query({url:pattern});
                  await chrome.scripting.executeScript({target:{tabId:t.id},files:["source.js"]});
                  const win=await chrome.windows.create({type:"popup",url:chrome.runtime.getURL("panel.html#"+t.id)});
                  return win.id;
                }""",
                        pattern,
                    )
                panel = opened.value
                panel.wait_for_url(ORIGIN + "**", timeout=5000)
                panel.set_default_timeout(10000)
                panel.on("pageerror", lambda e: print("Panel error", e))
                panel.locator("#follow").wait_for(timeout=5000)
                if archive:
                    panel.locator("#archive").check()
                if pasted:
                    panel.locator("#invite summary").click()
                    panel.locator("#paste").fill(pasted)
                    expect(panel.locator("#parsed")).to_contain_text("timed passages")
                panel.locator("#follow").click()
                try:
                    panel.locator("#ask").wait_for(timeout=10000)
                except Exception:
                    print("Panel", panel.locator("body").inner_text())
                    raise
                assert (folder / "brain.db.memory").exists()
                return panel

            if youtube:
                tab.goto(
                    "https://www.youtube.com/watch?v=" + os.environ["STUDY_VIDEO_ID"],
                    wait_until="domcontentloaded",
                    timeout=30000,
                )
                video = tab.locator("video.html5-main-video").first
                video.wait_for(state="attached", timeout=20000)
                dialog = tab.locator('[role="dialog"]:visible').first
                tab.wait_for_timeout(5000)
                if dialog.is_visible():
                    print(
                        "Consent choices",
                        [x[:40] for x in dialog.locator("button").all_inner_texts()],
                        flush=True,
                    )
                    decline = (
                        dialog.locator("button:visible")
                        .filter(has_text="Reject all")
                        .first
                    )
                    if decline.is_visible():
                        decline.click(timeout=6500)
                        tab.wait_for_timeout(2200)
                    else:
                        raise RuntimeError(
                            "Unable to decline optional cookies in test profile"
                        )
                if video.evaluate("v=>v.paused"):
                    tab.locator("button.ytp-play-button").first.click(timeout=8000)
                deadline = time.monotonic() + 25
                while not video.evaluate(
                    "v=>v.readyState>=2 && v.duration>18000 && !v.paused"
                ):
                    if time.monotonic() > deadline:
                        raise TimeoutError(
                            "The public course is unavailable in this test profile"
                        )
                    tab.wait_for_timeout(300)
                print("Duration", video.evaluate("v=>v.duration"), flush=True)
                video.evaluate("v=>{v.playbackRate=1.5;}")
                cc = tab.locator("button.ytp-subtitles-button").first
                if (
                    cc.is_visible()
                    and cc.is_enabled()
                    and cc.get_attribute("aria-pressed") == "false"
                ):
                    cc.click(timeout=4000)
                panel = open_panel()
                expect(panel.locator("#position")).to_contain_text("1.5", timeout=8000)
                print("Following", panel.locator("#position").inner_text(), flush=True)
                deadline = time.monotonic() + 40
                while video.evaluate("v=>v.currentTime") < 14:
                    if time.monotonic() > deadline:
                        raise TimeoutError("Initial playback stalled")
                    tab.wait_for_timeout(500)
                target = video.evaluate("v=>v.currentTime - 10")
                video.evaluate("(v,t)=>{v.currentTime=t;}", target)
                print("Seeking back 10 seconds to", target, flush=True)
                deadline = time.monotonic() + 30
                while video.evaluate("v=>v.seeking || v.readyState<2"):
                    if time.monotonic() > deadline:
                        raise TimeoutError("Rewind stalled")
                    tab.wait_for_timeout(250)
                tab.wait_for_timeout(5000)
                print(
                    "After rewind",
                    panel.locator("#position").inner_text(),
                    panel.locator("#signal").inner_text(),
                    flush=True,
                )
                assert target + 1 <= video.evaluate("v=>v.currentTime") < target + 15
                panel.locator("#question").fill(
                    "What is the speaker explaining right here? Give a one-sentence paraphrase without quoting."
                )
                panel.locator("#ask").click()
                try:
                    expect(panel.locator("#status")).to_contain_text(
                        "saved locally", timeout=60000
                    )
                finally:
                    print(
                        "Evidence",
                        panel.locator("#context").inner_text(),
                        panel.locator("#signal").inner_text(),
                        flush=True,
                    )
                answer = panel.locator("#answer").inner_text().strip()
                print("Answer received", ascii(answer[:220]), flush=True)
                assert len(answer) > 10
                assert "speech or captions" in panel.locator("#context").inner_text()
                assert video.evaluate("v=>v.paused")
                panel.locator("#end").click()
                expect(panel.locator("#status")).to_contain_text(
                    "progress saved", timeout=9000
                )
                print("PASS public video sample", flush=True)
                return
            tab.goto("https://study.invalid/audio")
            tab.evaluate("document.querySelector('video').playbackRate=1.5")
            panel = open_panel(archive=True)
            panel.locator("#play").click()
            expect(panel.locator("#signal")).to_contain_text(
                "Local transcript", timeout=28000
            )
            panel.locator("#end").click()
            expect(panel.locator("#status")).to_contain_text(
                "progress saved", timeout=9000
            )
            panel.close()
            transcript = next(
                (folder / "vault" / "memories" / "Transcripts").glob("*.md")
            )
            assert "gradient" in transcript.read_text(encoding="utf-8").lower()
            print("Isolated player audio at 1.5x transcribed", flush=True)
            tab.goto("https://study.invalid/lesson")
            tab.evaluate("""() => {
                const v=document.querySelector("video");
                v.playbackRate=1.5;
                const track=v.addTextTrack("captions","English","en");
                const chapters=v.addTextTrack("chapters","Part","en");
                chapters.mode="hidden";
                chapters.addCue(new VTTCue(20,40,"A demonstration"));
                track.mode="showing";
                track.addCue(new VTTCue(0,20,"Gravity is pulling a stone down."));
                track.addCue(new VTTCue(20,45,"The demonstration shows a coloured shape."));
            }""")
            panel = open_panel()
            print("Bridge ready", flush=True)
            tab.evaluate("document.querySelector('video').currentTime=27")
            expect(panel.locator("#position")).to_contain_text("0:00:27", timeout=9000)
            expect(panel.locator("#signal")).to_contain_text("Captions")
            if plan:
                expect(panel.locator("#provider")).to_contain_text("Using ChatGPT plan")
                expect(panel.locator("#preload")).to_be_disabled()
                expect(panel.locator("#evidence")).to_have_value("text")
                panel.get_by_text("More options", exact=True).click()
                panel.locator("#evidence").select_option("current")
            # Inject a recognition event into the disposable extension. No mic
            # permission is required and the rest of the flow uses the real host.
            panel.locator("#reviewSpeech").check()
            panel.evaluate("hear({text: 'What colour is the suitcase?'})")
            expect(panel.locator("#heardText")).to_have_value(
                "What colour is the suitcase?"
            )
            panel.locator("#heardText").fill(
                "What colour is the square? Give one word."
            )
            panel.locator("#submitHeard").click()
            expect(panel.locator("#status")).to_contain_text(
                "saved locally", timeout=45000
            )
            answer = panel.locator("#answer").inner_text()
            print("Plan answer" if plan else "Local answer", ascii(answer), flush=True)
            assert "red" in answer.lower()
            assert "frame at 0:00:27" in panel.locator("#context").inner_text()
            if not plan:
                # Exercise a separate task and a local interjection without adding
                # turns to the lesson or granting the provider another frame.
                expect(panel.locator("#lookup")).to_be_hidden()
                panel.locator("#question").fill("What is the capital of Ireland?")
                panel.locator("#think").click()
                expect(panel.locator("#workCard")).to_be_visible()
                panel.locator("#question").fill("Side question, can you hear me?")
                panel.locator("#ask").click()
                expect(panel.locator("#sideText")).to_contain_text("Yes, I'm here.")
                expect(panel.locator("#workTitle")).to_contain_text(
                    "result ready", timeout=45000
                )
                panel.locator("#workTitle").click()
                expect(panel.locator("#workText")).to_contain_text("Dublin")
                assert panel.locator("#answer").inner_text() == answer
                panel.locator("#cancelWork").click()
                expect(panel.locator("#workCard")).to_be_hidden()
                print(
                    "PASS concurrent background answer, local aside and retained lesson",
                    flush=True,
                )
            panel.locator("#question").fill("Don't ask me questions tonight.")
            panel.locator("#ask").click()
            expect(panel.locator("#status")).to_contain_text("Conversation settings")
            expect(panel.locator("#answer")).to_contain_text("No questions")
            if plan:
                expect(panel.locator("#evidence")).to_have_value("text")
                panel.locator("#question").fill(
                    "Which colour did you just mention? One word."
                )
                panel.locator("#ask").click()
                expect(panel.locator("#status")).to_contain_text(
                    "saved locally", timeout=45000
                )
                assert "red" in panel.locator("#answer").inner_text().lower()
                assert "frame" not in panel.locator("#context").inner_text()
                panel.locator("#end").click()
                expect(panel.locator("#status")).to_contain_text(
                    "progress saved", timeout=9000
                )
                print(
                    "PASS ChatGPT vision, text-only follow-up and session controls",
                    flush=True,
                )
                return
            panel.locator("#question").fill("Take this to T3.")
            panel.locator("#ask").click()
            expect(panel.locator("#transfer")).to_be_visible()
            prompt = panel.locator("#transferText").input_value()
            assert "What colour" in prompt and "0:00:27" in prompt
            assert "tonight" not in prompt
            assert "base64" not in prompt and "https://" not in prompt
            code = prompt.split("and code ")[1].split()[0]
            return_study_answer(
                code, "Local model reports red.", "T3 test fixture", "No frame shared."
            )
            expect(panel.locator("#uncertainty")).to_have_value("No frame shared.")
            panel.locator("#saveTransfer").click()
            expect(panel.locator("#transfer")).to_be_hidden()
            assert panel.locator("#transferText").input_value() == ""
            print("PASS text-only T3 review, reply, save and cleanup", flush=True)
            panel.locator("#pointTitle").click()
            panel.locator("#pin").click()
            expect(panel.locator("#pointTitle")).to_contain_text("Open question")
            panel.locator("#mark").click()
            expect(panel.locator("#status")).to_contain_text("bookmark", timeout=9000)
            panel.locator("#end").click()
            expect(panel.locator("#status")).to_contain_text(
                "progress saved", timeout=9000
            )
            panel.close()
            lessons = (folder / "vault" / "memories").rglob("*.md")
            assert any(
                "origin: player" in p.read_text(encoding="utf-8") for p in lessons
            )
            tab.evaluate("document.querySelector('video').currentTime=1")
            panel = open_panel(
                pasted="0:00 Gravity\n0:18 Here comes the demonstration.\n0:24 Here we call the square Marigold.\n0:35 Now we call it Tulip."
            )
            assert "0:00:27" in panel.locator("#last").inner_text()
            expect(panel.locator("#pointQuestion")).to_contain_text("colour")
            panel.locator("#revisit").click()
            expect(panel.locator("#status")).to_contain_text("Question revisited")
            assert tab.evaluate(
                "()=>{const v=document.querySelector('video');return !v.paused && v.currentTime>=22 && v.currentTime<27}"
            )
            tab.evaluate("document.querySelector('video').pause()")
            panel.locator("#resume").click()
            tab.wait_for_function("document.querySelector('video').currentTime>=26")
            expect(panel.locator("#position")).to_contain_text("0:00:27", timeout=9000)
            panel.locator("#question").fill(
                "Which flower was just mentioned? One word."
            )
            panel.locator("#ask").click()
            expect(panel.locator("#status")).to_contain_text(
                "saved locally", timeout=60000
            )
            assert "pasted transcript" in panel.locator("#context").inner_text()
            assert "marigold" in panel.locator("#answer").inner_text().lower()
            panel.locator("#pointTitle").click()
            expect(panel.locator("#pointQuestion")).to_contain_text("colour")
            panel.locator("#resolve").click()
            expect(panel.locator("#point")).to_be_hidden()
            panel.locator("#mode").select_option("study")
            panel.locator("#question").fill("Hang on. What is a derivative?")
            panel.locator("#ask").click()
            expect(panel.locator("#detourTitle")).to_contain_text("0:00:27")
            expect(panel.locator("#status")).to_contain_text(
                "saved locally", timeout=60000
            )
            assert panel.locator("#answer").inner_text().strip()
            for at in (40, 3):
                tab.evaluate(
                    "(t)=>{const v=document.querySelector('video');v.playbackRate=1;v.currentTime=t;}",
                    at,
                )
                expect(panel.locator("#position")).to_contain_text(f"00:00:{at:02}")
            panel.locator("#end").click()
            expect(panel.locator("#status")).to_contain_text("progress saved")
            panel.close()
            panel = open_panel()
            expect(panel.locator("#mode")).to_have_value("teach")
            panel.locator("#question").fill("OK, back to it.")
            panel.locator("#ask").click()
            expect(panel.locator("#status")).to_contain_text("Back to the lesson")
            expect(panel.locator("#mode")).to_have_value("study")
            expect(panel.locator("#detour")).to_be_hidden()
            assert tab.evaluate(
                "()=>{const v=document.querySelector('video');return !v.paused && v.playbackRate===1.5 && v.currentTime>=24 && v.currentTime<28}"
            )
            print(
                "PASS question replay, teaching detour, two seeks, restart and speed restoration",
                flush=True,
            )
            tab.goto("https://study.invalid/wiki")
            library = MemoryService(folder / "vault", folder / "brain.db", {})
            try:
                library.capture_memory(
                    "My two-player puzzle game prototype", kind="project"
                )
            finally:
                library.close()
            panel.locator("#ask").wait_for(state="hidden")
            assert not panel.locator("#paste").input_value()
            panel.close()
            panel = open_panel()
            expect(panel.locator("#position")).to_contain_text("Tracing", timeout=9000)
            panel.get_by_text("More options", exact=True).click()
            panel.locator("#experiment").click()
            expect(panel.locator("#experimentSteps")).to_contain_text("rulebook")
            for term in ("Searle", "puzzle"):
                expect(panel.locator("#experimentSources")).to_contain_text(term)
            panel.locator("#develop").click()
            expect(panel.locator("#status")).to_contain_text(
                "Local draft", timeout=90000
            )
            draft = panel.locator("#answer").inner_text().strip()
            assert len(draft) > 40
            panel.locator("#experimentTitle").click()
            panel.locator("#reject").click()
            expect(panel.locator("#status")).to_contain_text("Experiment dismissed")
            panel.locator("#experiment").click()
            expect(panel.locator("#status")).to_contain_text("No relevant experiment")
            panel.locator("#end").click()
            expect(panel.locator("#status")).to_contain_text(
                "progress saved", timeout=9000
            )
            notes = list((folder / "vault" / "memories").rglob("*.md"))
            assert len(notes) == 6
            assert any(
                "No frame shared." in n.read_text(encoding="utf-8") for n in notes
            )
            assert not any(code in n.read_text(encoding="utf-8") for n in notes)
            assert not any("suitcase" in n.read_text(encoding="utf-8") for n in notes)
            assert not any(draft in n.read_text(encoding="utf-8") for n in notes)
            print(
                "PASS experiment, local draft, dismissal and draft privacy", flush=True
            )
            assert not any("rare bird" in n.read_text(encoding="utf-8") for n in notes)
            print(
                "PASS · scrub, caption, question, bookmark, stop, resume, pasted transcript, navigation, article",
                flush=True,
            )
        finally:
            browser.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Send two synthetic questions and a generated frame using the selected ChatGPT plan",
    )
    parser.add_argument(
        "--youtube",
        action="store_true",
        help="Sample STUDY_VIDEO_ID in a temporary profile",
    )
    args = parser.parse_args()
    if args.youtube:
        import re

        if not re.fullmatch(r"[a-zA-Z0-9_-]{11}", os.getenv("STUDY_VIDEO_ID", "")):
            parser.error(
                "--youtube requires a valid STUDY_VIDEO_ID environment variable"
            )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        run(Path(temp), args.youtube, args.plan)
