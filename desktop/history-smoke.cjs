"use strict";

const assert = require("node:assert/strict");

// Called from smoke.cjs with its disposable, provider-free practice session.
module.exports = async function historySmoke(page, simulate, capture = async () => {}) {
  const panel = page.locator("#lesson[open]");
  const click = (name) => panel.getByRole("button", { name, exact: true }).click();
  const manage = () => page.locator("#manageEvidence").click();
  const heading = (name) => panel.getByRole("heading", { name, exact: true }).waitFor();
  const highlight = async (text, role) => {
    await panel.getByLabel("Your discussion").evaluate((field, phrase) => {
      const start = field.value.indexOf(phrase);
      if (start < 0) throw new Error("Missing discussion excerpt");
      field.focus();
      field.setSelectionRange(start, start + phrase.length);
    }, text);
    await click(role);
  };
  await page.locator("#actions").click();
  await page.locator("#actionList [data-evidence]").click();
  await click("Review new tasks");
  await panel.locator('[aria-pressed="true"]').filter({ hasText: "Review new tasks" }).waitFor();
  await click("Close lesson review");
  await page.locator("[data-page=home]").click();
  const example = "I can split a sorted list in half.";
  const question = "Which side should I keep?";
  const task = "learn about binary search";
  await page
    .locator("#question")
    .fill(
      "Unselected aside. " +
        example +
        " " +
        question +
        "\nI want to " +
        task +
        " tomorrow, can you add that to my vault?",
    );
  await page.locator("#send").click();
  await page.locator("#reminderBadge:not([hidden])").waitFor({ state: "attached" });
  await page.locator("#manageEvidence.pending").waitFor({ state: "attached" });
  await page.locator("[data-page=lessons]").click();
  await manage();
  await click("Review tomorrow’s task");
  await heading("Review tomorrow’s task");
  assert.doesNotMatch(await panel.getByLabel("Your discussion").inputValue(), /tomorrow/);
  assert(await panel.getByText("No completed tutor answer.").isVisible());
  await highlight(example, "My explanation");
  await click("Clear selection");
  assert(await panel.getByRole("button", { name: "Save task and excerpts" }).isDisabled());
  await highlight(example, "My explanation");
  await highlight(question, "My open question");
  await capture("excerpts");
  await click("Save task and excerpts");
  await page.locator("#subjects .setting").filter({ hasText: task }).click();
  await heading("Review lesson");
  assert.match(await page.locator("#material").textContent(), /sorted list/);
  assert.doesNotMatch(await page.locator("#material").textContent(), /Unselected/);
  // Simulate a checked box in the provider-free room. History must revoke it.
  await page.locator("#share").evaluate((control) => (control.checked = true));
  await click("History");
  await heading("Local history");
  assert(await panel.getByText(question, { exact: false }).isVisible());
  assert(!(await page.locator("#begin").isVisible()));
  await capture("history");
  await click("Back to preview");
  await heading("Review lesson");
  assert(!(await page.locator("#share").isChecked()));
  await click("Close lesson review");
  await page.locator("[data-page=home]").click();
  const revised = "I compare the middle value with my target.";
  await page
    .locator("#question")
    .fill(revised + " I want to study sorting tomorrow, can you add that to my vault?");
  await page.locator("#send").click();
  await page.locator("#manageEvidence.pending").waitFor({ state: "attached" });
  await page.locator("[data-page=lessons]").click();
  await page.locator("#query").fill("binary");
  await page.locator("#subjects .setting").filter({ hasText: task }).click();
  await click("Use last discussion");
  await highlight(revised, "My explanation");
  await panel.locator("select").selectOption("save");
  await click("Save selection");
  await page.locator("#cancelLessonChange").click();
  await panel.locator("select").selectOption("reconsider");
  await click("Save selection");
  await page.locator("#welcome").waitFor();
  await page.locator("[data-page=lessons]").click();
  await page.locator("#subjects .setting").filter({ hasText: task }).click();
  await heading("Review lesson");
  assert.match(await page.locator("#material").textContent(), /middle value/);
  await click("History");
  await heading("Local history");
  assert.match(await panel.textContent(), /sorted list/);
  assert.match(await panel.textContent(), /middle value/);
  await click("Back to preview");
  await panel.locator("summary").click();
  await click("Remove context");
  await page.locator("#cancelLessonChange").click();
  assert.match(await page.locator("#material").textContent(), /middle value/);
  await click("Mark resolved");
  await page.locator("#applyLessonChange").click();
  await page.locator("#welcome").waitFor();
  await page.locator("[data-page=lessons]").click();
  await page.locator("#subjects .setting").filter({ hasText: task }).click();
  await heading("Review lesson");
  assert.doesNotMatch(await page.locator("#material").textContent(), /Which side/);
  await panel.locator("summary").click();
  await click("Remove context");
  await page.locator("#applyLessonChange").click();
  await page.locator("#welcome").waitFor();
  await page.locator("[data-page=settings]").click();
  await page.locator("#settings [data-evidence]").click();
  await click("Private · no excerpts");
  await page.locator("#cancelLessonChange").click();
  await click("Private · no excerpts");
  await page.locator("#applyLessonChange").click();
  await page.locator("#connection").getByText("Private session").waitFor({ state: "attached" });
  await page.locator("[data-page=lessons]").click();
  await page.locator("#subjects .setting").filter({ hasText: task }).click();
  await heading("Review lesson");
  assert.doesNotMatch(await page.locator("#material").textContent(), /sorted list|middle value/);
  assert.equal(await panel.getByRole("button", { name: "History" }).count(), 0);
  await click("Close lesson review");
  await manage();
  await heading("Lesson evidence");
  await simulate({ event: "preview", view: "excerpts", previous: "stale", words: "late evidence" });
  await simulate({ event: "lessonError", id: "stale", text: "late evidence" });
  assert.doesNotMatch(await panel.textContent(), /late evidence/);
  await click("Saved subjects only");
  await page.locator("#applyLessonChange").click();
  await page.locator("#welcome").waitFor();
  assert.equal(await page.locator("#lessonContent").textContent(), "");
};
