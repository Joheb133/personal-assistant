"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { smokeEnvironment, launchHidden, assertHidden } = require("./smoke-app.cjs");
const { prepareAudioSmoke, audioSmoke } = require("./audio-smoke.cjs");
const { prepareCalibrationSmoke, calibrationSmoke } = require("./calibration-smoke.cjs");

async function smoke() {
  const root = path.dirname(__dirname);
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "luna-room-"));
  const env = {
    ...smokeEnvironment(temp),
    AI_TEACHER_UI_ARGS: "[]",
    AI_TEACHER_PRACTICE: "1",
  };
  let app;
  try {
    prepareAudioSmoke(env, temp);
    prepareCalibrationSmoke(temp);
    app = await launchHidden(temp, env);
    const errors = [];
    app.process().stderr.on("data", (data) => {
      if (/Traceback|Fatal Python error/.test(data)) errors.push(String(data));
    });
    const page = await app.firstWindow({ timeout: 12000 });
    await assertHidden(app);
    page.setDefaultTimeout(7500);
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    page.on("response", (response) => {
      if (!response.ok()) errors.push(response.url());
    });
    const capture = async (name) => {
      if (!process.argv.includes("--pictures")) return;
      const folder = path.join(root, ".local");
      fs.mkdirSync(folder, { recursive: true });
      await page.screenshot({ path: path.join(folder, "room-" + name + ".png"), animations: "disabled" });
    };
    const get = (selector) => page.locator(selector);
    const click = (selector) => get(selector).click();
    const wait = (selector) => get(selector).waitFor();
    const simulate = (packet) =>
      app.evaluate(({ BrowserWindow }, data) => {
        BrowserWindow.getAllWindows()[0].webContents.send("room:event", data);
      }, packet);
    try {
      await wait("body.connected");
      await wait("#practice");
      await page.evaluate(() => document.fonts.ready);
      assert.equal(await page.title(), "Athena · Study room");
      assert.equal(await get("#shell .brand b").textContent(), "Athena");
      assert.equal(await get("#orb").getAttribute("aria-pressed"), "false");
      assert.deepEqual(
        await page.evaluate(() => [typeof require, typeof process, typeof window.room.perform]),
        ["undefined", "undefined", "function"],
      );
      await capture("start");
      await audioSmoke(page, temp, capture);
      await calibrationSmoke(app, page, temp);
      await require("./tools-smoke.cjs")(page, simulate);
      await click("#collapse");
      await get("#rail").waitFor({ state: "hidden" });
      await click("#collapse");
      await click("#shuffle");
      assert.match(await get(".topic:first-child").textContent(), /star/);
      await click(".topic:first-child");
      assert.match(await get("#question").inputValue(), /star/);
      assert.equal(await get("#kind").inputValue(), "task");
      await click("#pause");
      await page.waitForFunction(() => !document.getElementById("question").value);
      await click("#rail [data-mode=Save]");
      await get("#kind").selectOption("task");
      const topic = "Learn how the Moon reflects sunlight <span>test</span>";
      await get("#question").fill(topic);
      await click("#send");
      await wait("#messages .assistant");
      assert.equal(await get("#messages .assistant .who").textContent(), "Athena");
      await capture("chat");
      await click("[data-page=lessons]");
      await click("#subjects .setting");
      await wait("#lesson[open]");
      assert.match(await get("#material").textContent(), /reflects sunlight/);
      assert.equal(await get("#material span").count(), 0);
      assert.equal(await get("#share").isChecked(), false);
      await capture("lesson");
      await click("#begin");
      await page.getByText("Local preview only", { exact: false }).waitFor();
      await capture("reading");
      await page.keyboard.press("Escape");
      await wait("#welcome");
      assert.equal(await get("#messages").textContent(), "");
      assert.equal(await get("#material").textContent(), "");
      await click("#rail [data-page=usage]");
      await wait("#usage .empty");
      await click("[data-page=settings]");
      await click("#useAthena");
      await page.waitForFunction(() => document.getElementById("wakeCurrent").textContent.endsWith("Athena"));
      assert.equal(await get("#orb").getAttribute("aria-pressed"), "false");
      assert.equal(await get("#voiceMode").inputValue(), "wake");
      await get("#wakePhrase").fill("Blue Moon");
      await click("#saveWake");
      await page.waitForFunction(() => document.getElementById("wakeCurrent").textContent.endsWith("Blue Moon"));
      assert.equal(await get("#voiceMode option:checked").textContent(), "Blue Moon");
      assert.equal(await get("#orb").getAttribute("aria-pressed"), "false");
      await click("#useJarvis");
      await page.waitForFunction(() => document.getElementById("wakeCurrent").textContent.endsWith("Hey Jarvis"));
      await click("#related");
      await click("[data-page=home]");
      await wait("#withNotes");
      await click("#withNotes");
      await get("#withNotes").waitFor({ state: "hidden" });
      await get("#question").fill("What can you do?");
      await page.keyboard.press("Enter");
      await wait("#messages .assistant");
      assert.equal(await get("#messages .user").textContent(), "What can you do?");
      await page.getByText("How do you work?", { exact: false }).waitFor();
      await get("#question").fill("How do I start a lesson?");
      await page.keyboard.press("Enter");
      await page.getByText("Sharing the preview", { exact: false }).waitFor();
      await click("#new");
      await click("#confirmNew");
      await wait("#welcome");
      await require("./history-smoke.cjs")(page, simulate, capture);
      // Exercise plan-only states without selecting an account or making a request.
      await simulate({
        event: "ready",
        cloud: true,
        model: "gpt-6-luna",
        practice: false,
        maxChars: 12000,
      });
      await simulate({ event: "usage", session_limit: 100, last_quota: {}, calls: [] });
      await page.waitForFunction(() => document.getElementById("tokens").textContent === "0");
      assert.equal(await get("#modelName").textContent(), "gpt-6-luna");
      assert.equal(await get("#model span:not(.glyph)").textContent(), "GPT-6 Luna");
      assert.equal(await get("#question").getAttribute("placeholder"), "Ask Athena anything…");
      await capture("plan");
      const call = {
        model: "gpt-6-luna",
        branch: "main",
        running: false,
        input_tokens: 1240,
        cached_tokens: 450,
        output_tokens: 103,
        reasoning_tokens: 20,
        elapsed_ms: 1370,
      };
      const usage = {
        event: "usage",
        session_limit: 100,
        last_quota: { primary: { minutes: 300, used_percent: 8 } },
        calls: [call],
      };
      await simulate(usage);
      await click("#rail [data-page=usage]");
      await wait("#usage tbody");
      assert.equal(await get("#tokens").textContent(), "1,343");
      assert.equal(await get("#cached").textContent(), "450");
      assert.match(await get("#quota").textContent(), /5h · 8%/);
      await simulate({ ...usage, calls: [call, { model: "example", branch: "side", running: true }] });
      await wait("#usage tbody tr:nth-child(2)");
      assert.equal(await get("#tokens").textContent(), "1,343+");
      await capture("usage");
      await click("[data-page=home]");
      await simulate({ event: "ready", cloud: false, model: "local", practice: true, maxChars: 12000 });
      await wait("#practice");
      await app.evaluate(({ BrowserWindow }) =>
        BrowserWindow.getAllWindows()[0].setContentSize(890, 640),
      );
      await wait("#tools");
      await page.waitForFunction(() => innerWidth === 890 && innerHeight === 640);
      assert(
        await page.evaluate(
          () =>
            document.querySelector(".barTools").scrollWidth <=
            document.querySelector(".barTools").clientWidth,
        ),
      );
      await capture("small");
      // Exercise read-only renderer paths without activating a microphone or a write.
      await get("#question").fill("Typed");
      await simulate({ event: "dictated", text: "and dictated" });
      await page.waitForFunction(() => document.getElementById("question").value === "Typed and dictated");
      await simulate({ event: "question", text: "Show the local answer" });
      await simulate({ event: "answer", text: "Local trial only", native: true });
      await wait(".nativeReply");
      await simulate({ event: "retireNative" });
      await get(".nativeReply").waitFor({ state: "detached" });
      const base = { event: "state", status: "Ready", mode: "off", mic: "Microphone off", level: 0 };
      // Simulate an existing receipt with the compact session panel covering
      // the answer. Observe renderer IPC without giving the window focus.
      await simulate({ event: "answer", text: "Disposable preview" });
      await click("#tools");
      await wait("#session");
      await app.evaluate(({ ipcMain }) => {
        globalThis.reviewEvents = [];
        ipcMain.on("room:action", (_, { action, data }) => {
          if (action === "shown" || action === "answerHidden") globalThis.reviewEvents.push([action, data.id]);
        });
      });
      await simulate({ ...base, displayKind: "answer", reviewId: 99 });
      await simulate({ ...base, displayKind: "answer", display: 100 });
      await page.evaluate(() => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))));
      assert.deepEqual(await app.evaluate(() => globalThis.reviewEvents), [["answerHidden", 99]]);
      await click("#tools");
      await simulate({
        ...base,
        display: 101,
        displayKind: "native",
        taskReview: { id: 101, text: "Review <b>this</b> task" },
      });
      await wait("#taskReview[open]");
      assert.equal(await get("#taskPreview b").count(), 0);
      assert.equal(await get('#taskReview [data-decision="yes"]').isDisabled(), true);
      await simulate({
        ...base,
        reconciliation: "Earlier turns · one unconfirmed",
        side: "An independent reply",
        work: "Background task in progress",
        draft: "Review this speech",
        draftId: 40,
      });
      await get("#taskReview").waitFor({ state: "hidden" });
      assert.equal(await get("#taskPreview").textContent(), "");
      for (const selector of ["#reconciliation", "#work", "#side", "#draft", "#submitDraft"]) {
        await wait(selector);
        const box = await get(selector).boundingBox();
        assert(box.x >= 0 && box.y >= 0 && box.x + box.width <= 890 && box.y + box.height <= 640, selector);
      }
      await simulate(base);
      await simulate({ event: "reset" });
      await click("#tools");
      await wait("#session");
      const micName = "Studio <b>mock</b> " + "input".repeat(40);
      await simulate({ ...base, mode: "chat", mic: "Mic on", micName });
      await wait("#micName");
      assert.equal(await get("#micName").textContent(), micName);
      assert.equal(await get("#micName").getAttribute("title"), micName);
      assert.equal(await get("#micName b").count(), 0);
      assert.ok(await get("#micName").evaluate((el) => el.scrollWidth > el.clientWidth));
      assert.ok(await get("#session").evaluate((el) => el.scrollWidth <= el.clientWidth));
      await simulate(base);
      await get("#micName").waitFor({ state: "hidden" });
      assert.equal(await get("#micName").textContent(), "");
      assert.equal(await get("#micName").getAttribute("title"), "");
      await click("#tools");
      await require("./composer-smoke.cjs")(app, page, simulate, base);
      await assertHidden(app);
      assert.deepEqual(errors, []);
      console.log("Study room passed with a disposable local vault.");
    } catch (error) {
      console.error(errors.slice(0, 8), await get("#status").textContent());
      await capture("error");
      throw error;
    }
  } finally {
    if (app) await app.close();
    if (path.dirname(temp) === path.resolve(os.tmpdir()) && path.basename(temp).startsWith("luna-room-"))
      fs.rmSync(temp, { recursive: true, force: true, maxRetries: 4 });
  }
}
smoke().then(() => require("./models-smoke.cjs")()).catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
