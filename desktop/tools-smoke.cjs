"use strict";

const assert = require("node:assert/strict");

// Called from the practice smoke after the room is ready. Fake host events
// exercise rendering only. No live window, provider, microphone or article.
module.exports = async function smokeTools(page, simulate) {
  const get = (selector) => page.locator(selector);
  await get("#advanced").click();
  await get("#taskTools").waitFor();
  assert.equal(await get("#kind option").count(), 14);
  assert.equal(await get('[data-task="review"]').isVisible(), false);
  await get("#captureTab").click();
  await get("#noCapture").waitFor();
  assert.equal(await get("#listWindows").isVisible(), false);
  await get("#closeTools").click();
  await get("#toolPanel").waitFor({ state: "hidden" });
  if (!simulate) return;

  const image = await page.evaluate(() => document.createElement("canvas").toDataURL().split(",")[1]);
  await simulate({
    event: "toolReview",
    kind: "context",
    id: -10,
    question: "<b>Fixture</b>",
    label: "One test frame",
    recipient: "Local fixture",
    image,
  });
  await get("#reviewImage").waitFor();
  assert.equal(await get("#reviewText b").count(), 0);
  assert.equal(await get("#acceptReview").isDisabled(), true);
  await simulate({
    event: "toolReview",
    kind: "lookup",
    id: -11,
    recipient: "Local fixture",
    topic: "Tidal forces",
    limit: 240,
  });
  await get("#editTopic").waitFor();
  assert.equal(await get("#reviewImage").isVisible(), false);
  assert.equal(await get("#reviewImage").evaluate((el) => el.width), 0);
  assert.equal(await get("#reviewText").textContent(), "Tidal forces");
  await simulate({ event: "toolReview", kind: null });
  await get("#toolReview").waitFor({ state: "hidden" });
  assert.equal(await get("#reviewText").textContent(), "");

  const state = {
    event: "tools",
    enabled: false,
    panel: null,
    windows: [],
    attachments: [],
    seconds: 60,
    frames: true,
    screen: "Screen off",
  };
  await simulate({
    ...state,
    work: { id: "fake", text: "<a>not a link</a>", readable: true, sources: ["<span>Test article</span>"] },
  });
  await get("#workResult[open]").waitFor();
  assert.equal(await get("#workResult a, #articles span").count(), 0);
  assert.equal(await get("#articles button").count(), 1);
  await simulate({ ...state, work: null });
  await get("#workResult").waitFor({ state: "hidden" });
  assert.equal(await get("#resultText").textContent(), "");
};
