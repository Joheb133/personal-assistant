"use strict";

const assert = require("node:assert/strict");

// Inject synthetic receipts into the hidden room. Exercise Chromium's actual
// selection and input events without focusing the native window.
module.exports = async function composerSmoke(app, page, simulate, base) {
  await app.evaluate(({ ipcMain }) => {
    globalThis.composerActions = [];
    ipcMain.on("room:action", (_, { action, data }) => {
      if (action === "send" || action === "discardDictation")
        globalThis.composerActions.push([action, data]);
    });
  });
  const preview = async (reviewId) => {
    const mic = "Test display " + reviewId;
    await simulate({ ...base, mic, displayKind: "answer", reviewId });
    await page.locator("#micStatus").filter({ hasText: mic }).waitFor({ state: "attached" });
  };
  const question = page.locator("#question");
  const receipt = () => page.evaluate(() => typedReview);
  const clear = async () => {
    await question.press("Control+a");
    await question.press("Backspace");
    assert.equal(await question.inputValue(), "");
  };

  await preview(null);
  await question.fill("Yes");
  await preview(7);
  await question.press("End");
  await question.press("!");
  assert.equal(await receipt(), null);
  await clear();
  await question.pressSequentially("Yes");
  assert.equal(await receipt(), 7);
  await preview(8);
  await question.press("Backspace");
  await question.press("s");
  assert.equal(await receipt(), 7);
  await simulate({ event: "dictated", id: 21, text: "please" });
  await page.waitForFunction(() => document.getElementById("question").value === "Yes please");
  assert.equal(await receipt(), 7);
  await question.press("Control+a");
  await question.pressSequentially("No");
  assert.equal(await receipt(), 8);
  await preview(9);
  await clear();
  await question.press("Control+z");
  assert.equal(await question.inputValue(), "No");
  assert.equal(await receipt(), null);

  await clear();
  await preview(1);
  await question.fill("Yes");
  await preview(null);
  await preview(2);
  await question.press("End");
  await question.press("Space");
  await question.press("Enter");
  await page.waitForFunction(() => !document.getElementById("question").value);
  const actions = await app.evaluate(() => globalThis.composerActions);
  assert.deepEqual(actions.map(([action]) => action), ["discardDictation", "send"]);
  assert.equal(actions[0][1].id, 21);
  assert.equal(actions[1][1].text, "Yes ");
  assert.equal(actions[1][1].reviewId, 1);
};
