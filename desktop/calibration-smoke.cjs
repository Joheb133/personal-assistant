"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { assertHidden } = require("./smoke-app.cjs");

function prepareCalibrationSmoke(temp) {
  // Use the real phrase gates with a disposable stream and synthetic models.
  fs.appendFileSync(path.join(temp, "sitecustomize.py"), `
from brain import athena_wake, course_audio, speech_models

def stream(callback, **kwargs):
    source = Mock()
    def run():
        for _ in range(15):
            callback(bytes([0, 0, 0, 1]) * 320, 320, None, None)
    source.start.side_effect = run
    return source

sd.RawInputStream.side_effect = stream
speech_models.load_parakeet = Mock()
speech_models.load_parakeet.return_value.recognize.return_value = "A Tina"
course_audio.Transcriber = Mock()
course_audio.Transcriber.return_value.words.side_effect = [
    "Athena!", "Asina!", "Hey Asina!", "Athena!", "Hey Asina!",
]
athena_wake.load = Mock(side_effect=[lambda pcm, hey: not hey,
                                    lambda pcm, hey: False,
                                    lambda pcm, hey: True,
                                    None])
(root / "mock-calibration-ready").touch()
`);
}

async function calibrationSmoke(app, page, temp) {
  assert(fs.existsSync(path.join(temp, "mock-calibration-ready")));
  const get = (selector) => page.locator(selector);
  const click = (selector) => get(selector).click();
  const sample = async (pattern) => {
    try {
      await get("#sampleStatus").filter({ hasText: pattern }).waitFor();
    } catch (error) {
      console.error("Synthetic calibration status", await get("#sampleStatus").textContent());
      throw error;
    }
  };
  await get("#question").fill("Unsent draft");
  await click("#session [data-audio]");
  await click("#audioCompare");
  await click("#sampleRecord");
  await sample(/Finish your draft/);
  await click("#audioClose");
  assert.equal(await get("#question").inputValue(), "Unsent draft");
  await get("#question").fill("");
  await click("#session [data-audio]");
  await get("#audioInput:enabled").waitFor();
  assert.equal(await get("#audioWake").inputValue(), "Hey Jarvis");
  await click("#audioAthena"); // A pending edit must not change the test.
  await click("#audioCompare");
  const prompt = get("#samplePrompt");
  const recovery = get("#sampleRecovery");
  const wake = get("#sampleWake");
  assert.equal(await prompt.inputValue(), "Hey Jarvis");
  assert(await recovery.isHidden());
  await prompt.selectOption("Athena");
  assert.match(await get("#sampleHelp").textContent(), /3 seconds/);
  assert(!(await recovery.isChecked()));
  assert.match(await get("#sampleInput").textContent(), /Studio <mock>.*2/);
  assert.equal(await get("#sampleInput mock").count(), 0);
  assert(await get("#audioSave").isHidden());
  await click("#sampleRecord");
  await sample(/Keep Athena in focus/);
  await assertHidden(app);
  // Stub only the main-process queries. The native window remains hidden,
  // non-focusable and offscreen, with the smoke harness's show/focus traps.
  await app.evaluate(({ BrowserWindow }) => {
    const win = BrowserWindow.getAllWindows()[0];
    win.isVisible = win.isFocused = () => true;
  });
  try {
    const compare = async () => {
      await click("#sampleRecord");
      await sample(/Recording · 3 s/);
      assert(await recovery.isDisabled());
      await click("#sampleRecord");
      await sample(/Mic off · 0.3 s clip/);
    };
    await compare();
    assert.match(await get("#sampleRows").textContent(), /2 word edits.*Exact words.*<i>yes<\/i>/);
    assert.match(await get("#sampleRows").textContent(), /\d+ ms/);
    assert(await get("#audioSettings").evaluate((el) => el.scrollWidth <= el.clientWidth));
    assert.equal(await get("#sampleRows i").count(), 0);
    assert.match(await wake.textContent(), /Offline wake check · Whisper Base · Exact match\.$/);
    await recovery.check();
    assert.equal(await wake.textContent(), "");
    await compare();
    assert.match(await wake.textContent(), /No exact match\. Experimental check recovered a match/);
    await prompt.selectOption("Hey Athena");
    assert.match(await get("#sampleHelp").textContent(), /requires “Hey”/);
    assert.equal(await wake.textContent(), "");
    await compare();
    assert.match(await wake.textContent(), /No exact match\. Experimental check found no match/);
    await compare();
    assert.match(await wake.textContent(), /No exact match\. Transcript ineligible/);
    await compare();
    assert.match(await wake.textContent(), /No exact match\. Experimental check unavailable/);
    assert.equal(await get("#messages").textContent(), "");
    await prompt.selectOption("Hey Jarvis");
    assert(await recovery.isHidden());
    assert(!(await recovery.isChecked()));
    assert.equal(await wake.textContent(), "");
    assert.equal(await get("#sampleRows").textContent(), "");
    await click("#sampleRecord");
    await sample(/Recording/);
    await click("#sampleCancel");
    await sample(/Cancelled/);
    await click("#sampleRecord");
    await sample(/Recording/);
    await app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].emit("blur"));
    await sample(/cancelled/i);
    await click("#sampleRecord");
    await sample(/Recording/);
    await click("#audioClose");
    await page.waitForFunction(() => document.getElementById("samplePrompt").options.length === 0);
    assert.equal(await get("#question").inputValue(), "");
  } finally {
    await app.evaluate(({ BrowserWindow }) => {
      const win = BrowserWindow.getAllWindows()[0];
      delete win.isFocused;
      delete win.isVisible;
    });
  }
  await assertHidden(app);
  assert.equal(await get("#voiceMode option:checked").textContent(), "Hey Jarvis");
  assert.equal(await get("#orb").getAttribute("aria-pressed"), "false");
}

module.exports = { prepareCalibrationSmoke, calibrationSmoke };
