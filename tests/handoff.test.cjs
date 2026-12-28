const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function panel() {
  const elements = {}, posts = [], clipboard = [];
  const get = (id) => (elements[id] ??= { value: "", scrollIntoView() {} });
  const ctx = {
    $: get, post: (msg) => posts.push(msg), show() {},
    navigator: { clipboard: { writeText: async (s) => clipboard.push(s) } },
  };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../browser/t3.js"), "utf8"), ctx);
  const api = ctx.studyHandoff;
  api.receive({
    op: "handoff", code: "one",
    fields: { question: "Why?", excerpt: "private excerpt", location: "0:12", explanation: "draft" },
  });
  return { api, get, posts, clipboard };
}

test("only explicit Copy transfers the exact edited text", async () => {
  const { get, clipboard, posts } = panel();
  assert.equal(clipboard.length, 0);
  assert.match(get("transferText").value, /private excerpt/);
  get("transferText").value = "Only this sentence.";
  await get("copyTransfer").onclick();
  assert.deepEqual(clipboard, ["Only this sentence."]);
  assert.equal(posts.length, 0);
  get("cancelTransfer").onclick();
  assert.equal(posts.at(-1).op, "handoff_cancel");
  assert.equal(get("transferText").value, "");
});

test("replies require the live code, user review and uncertainty before save", () => {
  const { api, posts, get } = panel();
  const reply = { op: "handoff_reply", code: "stale", answer: "A", source: "T3", uncertainty: "U" };
  api.receive(reply);
  assert.equal(get("otherAnswer").value, "");
  api.receive({ ...reply, code: "one" });
  assert.equal(get("otherAnswer").value, "A");
  get("uncertainty").value = "";
  get("saveTransfer").onclick();
  assert.equal(posts.length, 0);
  get("uncertainty").value = "Missing image";
  get("saveTransfer").onclick();
  assert.equal(posts[0].op, "handoff_save");
  assert.equal(posts[0].uncertainty, "Missing image");
  api.receive({ op: "handoff_saved" });
  assert.equal(get("otherAnswer").value, "");
  assert.equal(get("transfer").hidden, true);
});
