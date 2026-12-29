"use strict";

// In smoke.cjs call prepareAudioSmoke(env, temp) before launch, then
// await audioSmoke(page, temp, capture) once the practice room is connected.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

function prepareAudioSmoke(env, temp) {
  assert.equal(env.AI_TEACHER_PRACTICE, "1");
  env.PYTHONPATH = [temp, path.dirname(__dirname), env.PYTHONPATH].filter(Boolean).join(path.delimiter);
  // Only the disposable Python subprocess imports these replacements. Keep
  // voice.save_audio and all of the actual renderer/IPC/dispatch code in use.
  fs.appendFileSync(path.join(temp, "sitecustomize.py"), `
import sys
from pathlib import Path
from unittest.mock import Mock
from brain import speech_models, turbo_assets, voice

root = Path(__file__).parent
voice.ROOT = root / "synthetic-voice"
speech_models.DATA = root
started = root / "synthetic-setup"
installed = root / "synthetic-turbo"
def setup(folder, stop, report):
    if not started.exists():
        started.touch()
        report("Synthetic download")
        stop.wait(10)
        raise turbo_assets.TurboError(turbo_assets.CANCELLED)
    installed.touch()

turbo_assets.setup = setup
turbo_assets.supported = lambda: True
turbo_assets.offline = lambda: False
turbo_assets.available = lambda folder: installed.exists()
def load_turbo(*, stop=None):
    if not (root / "probe-attempted").exists():
        (root / "probe-attempted").touch()
        raise turbo_assets.TurboError("Synthetic GPU unavailable.")
    if not (root / "retry-attempted").exists():
        (root / "retry-attempted").touch()
        stop.wait(10)
        raise turbo_assets.TurboError(turbo_assets.CANCELLED)
    model = Mock()
    model.words.return_value = "<i>yes</i>"
    return model

speech_models.load_turbo = load_turbo
sd = sys.modules["sounddevice"] = Mock()
sd.query_hostapis.return_value = [{"name": "Demo API"}]
sd.query_devices.return_value = [{
    "name": "Studio <mock>",
    "hostapi": 0, "max_input_channels": 2, "max_output_channels": 2,
}]

def feed(self, text, final, **kwargs):
    if text != "This is your selected audio output.":
        return
    if (root / "test-output.txt").exists():
        self.error("Synthetic output unavailable.")
        return
    with (root / "test-output.txt").open("a", encoding="utf-8") as file:
        print(self.voice, text, file=file)

voice.Speaker.feed = feed
(root / "mock-audio-ready").touch()
`);
}

async function audioSmoke(page, temp, capture = async () => {}) {
  // Fail closed before requesting a device list if the host ignored PYTHONPATH.
  assert(fs.existsSync(path.join(temp, "mock-audio-ready")));
  const output = path.join(temp, "test-output.txt");
  const get = (selector) => page.locator(selector);
  const click = (selector) => get(selector).click();
  const ready = () => get("#audioInput:enabled").waitFor();
  const result = (match) => get("#audioResult").filter({ hasText: match }).waitFor();
  const dialog = page.getByRole("dialog", { name: "Audio settings" });
  await click("#session [data-audio]");
  await dialog.waitFor();
  await ready();
  await capture("audio");
  assert.equal(await dialog.locator("mock").count(), 0);
  await click("#audioAthena");
  assert.equal(await get("#audioWake").inputValue(), "Athena");
  await click("#audioJarvis");
  assert.equal(await get("#audioWake").inputValue(), "Hey Jarvis");
  await get("#audioInput").selectOption("Studio <mock>");
  await get("#audioChannel").selectOption("2");
  await get("#audioOutput").selectOption("Studio <mock>");
  await get("#audioVoice").selectOption("George (UK)");
  await get("#audioPause").selectOption("Relaxed");
  await get("#audioRecognizer").selectOption("Whisper Large v3 Turbo");
  await get("#turboAction").filter({ hasText: /Download/ }).waitFor();
  assert(!fs.existsSync(path.join(temp, "synthetic-setup")));
  assert(await get("#audioSave").isDisabled());
  await click("#turboAction");
  await get("#turboStatus").filter({ hasText: /Synthetic download/ }).waitFor();
  assert(await get("#audioCompare").isDisabled());
  await click("#turboAction");
  await get("#turboStatus").filter({ hasText: /setup cancelled/ }).waitFor();
  await click("#turboAction");
  await get("#turboStatus").filter({ hasText: /Synthetic GPU unavailable/ }).waitFor();
  assert(await get("#audioSave").isDisabled());
  await click("#turboAction");
  await get("#turboStatus").filter({ hasText: /Testing the local Vulkan GPU/ }).waitFor();
  await click("#turboAction");
  await get("#turboStatus").filter({ hasText: /Retry verification/ }).waitFor();
  assert(await get("#audioSave").isDisabled());
  assert(await get("#audioTest").isDisabled());
  await click("#turboAction");
  await get("#turboStatus").filter({ hasText: /verified/ }).waitFor();
  await click("#audioSave");
  await result(/mic off/i);
  await click("#audioClose");
  await click("#session [data-audio]");
  await ready();
  assert.equal(await get("#audioRecognizer").inputValue(), "Whisper Large v3 Turbo");
  await get("#audioRecognizer").selectOption("Whisper");
  assert(await get("#turboSetup").isHidden());
  await get("#audioWake").fill("!");
  await click("#audioTest");
  await result(/one to four words/i);
  await get("#audioWake").fill("Blue Moon");
  await click("#audioSave");
  await result(/mic off/i);
  assert(!fs.existsSync(output));
  await click("#audioTest");
  await result(/short spoken message/i);
  assert.equal(fs.readFileSync(output, "utf8").trim(), "bm_george This is your selected audio output.");
  await click("#audioTest");
  await result(/Synthetic output unavailable/);
  await click("#audioConversation");
  await get("#audioTerms").fill("!");
  await click("#audioApply");
  await result(/eight short names/i);
  await get("#audioTerms").fill("Kepler, Io");
  await get("#audioCue").selectOption("Tone");
  await get("#audioPreload").check();
  await click("#audioApply");
  await result(/applied/i);
  await capture("conversation");
  await click("#audioClose");
  assert.equal(await get("#orb").getAttribute("aria-pressed"), "false");
  assert.equal(await get("#voiceMode option:checked").textContent(), "Blue Moon");
  await click("[data-page=settings]");
  await click("#settings [data-audio]");
  await ready();
  assert.equal(await get("#audioWake").inputValue(), "Blue Moon");
  assert.equal(await get("#audioVoice").inputValue(), "George (UK)");
  await click("#audioConversation");
  assert.equal(await get("#audioTerms").inputValue(), "Kepler, Io");
  assert.equal(await get("#audioCue").inputValue(), "Tone");
  assert(await get("#audioPreload").isChecked());
  await page.keyboard.press("Escape");
  await dialog.waitFor({ state: "hidden" });
  await page.waitForFunction(() => document.getElementById("audioTerms").value === "");
  await click("#session [data-audio]");
  await click("#audioConversation");
  assert.equal(await get("#audioTerms").inputValue(), "");
  await get("#audioCue").selectOption("Off");
  await get("#audioPreload").uncheck();
  await click("#audioApply");
  await result(/applied/i);
  await click("#audioClose");
  await click("[data-page=settings]");
  await click("#useJarvis");
  await get("#wakeCurrent").filter({ hasText: "Hey Jarvis" }).waitFor();
  await click("[data-page=home]");
}

module.exports = { prepareAudioSmoke, audioSmoke };
