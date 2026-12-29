const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function beforeFollow({ kind = "video", invite } = {}) {
  let command;
  const elements = new Map();
  const timers = new Map();
  let serial = 0;
  function get(id) {
    if (!elements.has(id))
      elements.set(id, {
        value: "",
        textContent: "",
        dataset: {},
        focus() {},
        querySelector() { return {}; },
        replaceChildren(...items) {
          this.items = items;
        },
      });
    return elements.get(id);
  }
  function port() {
    const log = [];
    const p = {
      log,
      postMessage: (m) => log.push(m),
      disconnect() { p.disconnected = true; },
      onDisconnect: { addListener(fn) { p.drop = fn; } },
      onMessage: {
        addListener(fn) {
          p.receive = fn;
        },
      },
    };
    return p;
  }
  const source = port(),
    host = port();
  const document = {
    getElementById: get,
    querySelectorAll: () => [],
    createElement: () => ({}),
  };
  vm.runInNewContext(
    fs.readFileSync(path.join(__dirname, "../browser/panel.js"), "utf8"),
    {
      location: { hash: "#1" },
      setTimeout(fn) {
        timers.set(++serial, fn);
        return serial;
      },
      clearTimeout(id) {
        timers.delete(id);
      },
      document,
      Option: function(text, value) { this.text = text; this.value = value; },
      chrome: {
        tabs: { connect: () => source },
        runtime: { connectNative: () => host },
        commands: { onCommand: { addListener(fn) { command = fn; } } },
      },
      window: { addEventListener() {} },
      ...require("../browser/transcript.js"),
    },
  );
  source.receive({ op: "source", source: { kind, title: "Test" } });
  invite?.(get);
  return { host, source, get, timers, command, document };
}

const hello = { op: "hello", reviewAck: true, spokenDraft: true };
function ready(overrides = {}) {
  return {
    op: "ready", coordination: true, reviewAck: true, questionChars: 12000,
    session: "active", bookmarks: [], questions: [], ...overrides,
  };
}
function panel(planModel = null, capabilities = {}, options) {
  const view = beforeFollow(options);
  view.get("follow").onclick();
  view.host.receive(hello);
  view.host.receive(ready({ planModel, ...capabilities }));
  return view;
}

function ordinaryReply(host) {
  const turn = host.log.at(-1);
  assert.equal(turn.action, "interpret");
  host.receive({ op: "ordinary", id: turn.id });
}

function arm({ host, get }, mode = "chat") {
  if (mode === "once") get("mic").onclick();
  else {
    get("listening").value = mode;
    get("listening").onchange();
  }
  let serial = 0;
  return (review) => {
    const commandId = host.log.findLast((event) => event.commandId != null)?.commandId;
    const message = { op: "mic", mode, commandId, utterance: ++serial };
    host.receive({ ...message, key: "onset", text: "", review });
    return (text, key = "voice") => host.receive({
      ...message, key, text,
      mode: key === "failed" || (key === "voice" && mode === "once") ? "off" : mode,
    });
  };
}

function say(view, text, mode, review) {
  const start = arm(view, mode);
  start(review)(text);
}

test("a held question crosses the automatic pause with its original time and only trailing action", () => {
  for (const review of [false, true]) {
    const view = panel();
    const { host, get, source } = view;
    get("reviewSpeech").checked = review;
    const sample = { op: "sample", epoch: 0, at: 27, playing: true, rate: 1.5 };
    source.receive(sample);
    const speak = arm(view)();
    source.receive({ ...sample, playing: false, at: 28.5 });
    const text = "Ink and paper on the same press. ".repeat(80) + "Save a note: compare the blocks.";
    const before = host.log.length;
    speak("", "holding");
    assert.match(get("micState").textContent, /Still listening/);
    speak("", "resumed");
    assert.equal(host.log.length, before);
    speak(text);
    if (review) {
      assert.equal(get("heardText").value, text);
      assert.match(get("heardAt").textContent, /00:00:27/);
      get("submitHeard").onclick();
    }
    const turn = host.log.at(-1);
    assert.equal(turn.voiceAt, 27);
    assert.equal(turn.query, text);
    ordinaryReply(host);
    const request = source.log.at(-1).request;
    source.receive({ op: "evidence", epoch: 0, request, frameAt: 28.5, image: "newer" });
    source.receive({ op: "evidence", epoch: 0, request });
    const sent = host.log.filter((m) => m.op === "ask");
    assert.equal(sent.length, 1);
    assert.equal(sent[0].voiceAt, 27);
    assert.equal(sent[0].question, text);
    assert.ok(!sent[0].image);
  }
});

test("a parked draft requires explicit recovery and cannot renew confirmation", () => {
  const view = panel();
  const { host, get, source } = view;
  source.receive({ op: "sample", epoch: 0, at: 41, playing: false, rate: 1 });
  const first = arm(view)();
  first("", "holding");
  first("For the print to change", "parked");
  assert.equal(get("listening").value, "off");
  assert.equal(get("heardText").value, "For the print to change");
  assert.ok(!host.log.some((m) => m.op === "coordinate"));
  first("Yes.");
  get("appendHeard").onclick();
  const next = host.log.at(-1);
  assert.equal(next.op, "dictate");
  assert.equal(next.voiceAt, 41);
  const packet = { op: "mic", commandId: next.commandId, utterance: 2, at: 41 };
  host.receive({ ...packet, mode: "once", key: "onset", review: "later" });
  host.receive({ ...packet, mode: "off", key: "voice", text: "would I need another block?" });
  assert.equal(get("heardText").value, "For the print to change would I need another block?");
  assert.ok(!host.log.some((m) => m.op === "coordinate"));
  get("submitHeard").onclick();
  const turn = host.log.at(-1);
  assert.equal(turn.query, "For the print to change would I need another block?");
  assert.equal(turn.voiceAt, 41);
  assert.equal(turn.review, null);
});

test("over-limit typed or spoken text retains the tail for editing without any dispatch", () => {
  for (const route of ["typed", "voice", "parked"]) {
    const view = panel();
    const { get, host } = view;
    const text = "🖋".repeat(12000) + "save the final instruction";
    if (route === "typed") {
      get("question").value = text;
      get("ask").onclick();
    } else {
      arm(view)()(text, route);
      get("submitHeard").onclick();
    }
    const editor = get(route === "typed" ? "question" : "heardText");
    assert.equal(editor.value, text);
    assert.match(get("status").textContent, /Shorten/);
    assert.ok(!host.log.some((m) => m.op === "coordinate"));
    editor.value = "🖋".repeat(12000);
    get(route === "typed" ? "ask" : "submitHeard").onclick();
    assert.equal(host.log.at(-1).query, "🖋".repeat(12000));
  }
});

test("provider envelope refusal recovers the complete question while the speech source is valid", () => {
  const view = panel();
  const { get, host, source, timers } = view;
  const question = "The plate is fixed. ".repeat(99) + "How does the image change?";
  say(view, question);
  ordinaryReply(host);
  const request = source.log.at(-1).request;
  source.receive({ op: "evidence", epoch: 0, request });
  host.receive({ op: "error", id: request, text: "Model context limit reached.", recover: true });
  for (const expire of timers.values()) expire();
  assert.equal(get("heardText").value, question);
  assert.equal(get("listening").value, "off");
  get("discardHeard").onclick();
  assert.equal(get("heardText").value, "");
});

test("a held draft cannot cross movement, a later frame, privacy pause or a new listener", () => {
  for (const change of ["seek", "move", "newer", "privacy", "listener"]) {
    const view = panel();
    const { get, host, source } = view;
    source.receive({ op: "sample", epoch: 0, at: 11, playing: false, rate: 1 });
    const say = arm(view)();
    say("", "holding");
    if (change === "seek") source.receive({ op: "seeking" });
    if (change === "move") source.receive({ op: "sample", epoch: 0, at: 12, playing: false, rate: 1 });
    if (change === "privacy") {
      say("Hey Athena, privacy pause.");
      assert.equal(host.log.at(-1).op, "stop");
      assert.equal(get("signal").textContent, "Capture off");
    }
    if (change === "listener") arm(view, "wake");
    if (change === "newer") {
      get("evidence").value = "current";
      say("What did he show?");
      ordinaryReply(host);
      source.receive({ op: "evidence", epoch: 0, request: source.log.at(-1).request, frameAt: 12, image: "newer" });
    }
    say("Save the wrong note.");
    say("Stale draft.", "parked");
    assert.ok(!get("heardText").value);
    assert.ok(!host.log.some((m) => m.op === "ask" || m.query === "Save the wrong note."), change);
  }
});

test("queued speech cannot save, consume fresh frame consent or replace a new utterance", () => {
  for (const action of ["interrupt", "reopen", "once", "mute", "replace", "play", "seek", "failed", "empty"]) {
    const view = panel("main", { coordination: true });
    const { host, get, source } = view;
    const start = arm(view);
    const old = start();
    old("", "decoding");
    let fresh;
    if (action === "replace") submit(view, "List capabilities");
    else if (action === "mute") {
      get("listening").value = "off";
      get("listening").onchange();
    } else if (action === "play") get("play").onclick();
    else if (action === "seek") source.receive({ op: "seeking" });
    else if (action === "failed" || action === "empty") old("No input.", action);
    else {
      get("cancel").onclick();
      if (action === "reopen") fresh = arm(view)();
      if (action === "once") fresh = arm(view, "once")();
    }
    get("evidence").value = "current";
    const before = [host.log.length, source.log.length, get("micState").textContent];
    old("Save a note: before cancel");
    old("Explain this.");
    old("Stop listening.");
    old("Still decoding", "decoding");
    old("Old failure", "failed");
    assert.deepEqual([host.log.length, source.log.length, get("micState").textContent], before, action);
    assert.equal(get("evidence").value, "current", action);
    if (fresh) {
      fresh("Explain this.");
      const current = host.log.at(-1);
      assert.equal(current.query, "Explain this.");
      host.receive({ op: "ordinary", id: current.id });
      source.receive({ op: "evidence", request: current.id, epoch: 0, image: "fresh", frameAt: 0 });
      assert.equal(host.log.at(-1).image, "fresh");
    }
  }
});

test("a delayed onset, duplicate transcript or earlier speech in one listener cannot act", () => {
  const view = panel(null, { coordination: true });
  const { host, get, source } = view;
  const start = arm(view);
  const first = start();
  const newer = start();
  const before = host.log.length;
  first("Save a note: stale");
  assert.equal(host.log.length, before);
  newer("Current question");
  assert.equal(host.log.at(-1).query, "Current question");
  const obsolete = { op: "mic", key: "onset", mode: "chat", commandId: host.log.at(-1).commandId, utterance: 3 };
  get("cancel").onclick();
  const next = arm(view);
  get("reviewSpeech").checked = true;
  const counts = [host.log.length, source.log.length];
  host.receive(obsolete);
  host.receive({ ...obsolete, key: "voice", text: "Save a note: too late" });
  newer("Current question");
  assert.deepEqual([host.log.length, source.log.length], counts);
  assert.equal(get("review").hidden, true);
  const draft = next();
  draft("Correct this");
  assert.equal(get("heardText").value, "Correct this");
  get("discardHeard").onclick();
  draft("Correct this");
  assert.equal(get("review").hidden, true);
});

test("switching listeners mid-utterance retires the earlier frame choice", () => {
  for (const mode of ["conversation", "once"]) {
    const view = panel("main", { coordination: true });
    const { host, get } = view;
    get("evidence").value = "current";
    const old = arm(view)();
    const next = arm(view, mode);
    assert.equal(get("evidence").value, "text");
    const current = next();
    get("evidence").value = "current";
    old("What changed?");
    assert.equal(get("evidence").value, "current");
    current("What is visible now?");
    assert.equal(host.log.at(-1).query, "What is visible now?");
    assert.equal(get("evidence").value, "text");
  }
});

test("Bookmark retires a single dictation before its transcript or failure arrives", () => {
  for (const key of ["voice", "failed"]) {
    const view = panel();
    const { host, get, source } = view;
    const old = arm(view, "once")();
    old("", "decoding");
    get("mark").onclick();
    const counts = [host.log.length, source.log.length];
    old("Save a note: expired", key);
    assert.equal(get("micState").textContent, "Microphone off");
    assert.equal(get("micInput").hidden, true);
    assert.doesNotMatch(get("status").textContent, /speak once|expired/);
    assert.deepEqual([host.log.length, source.log.length], counts);
  }
});

test("Bookmark retires words without hiding live follow-ups or their expiry", () => {
  for (const stateOnly of [false, true]) {
    const view = panel("main");
    const { host, get, source } = view;
    const start = arm(view, "conversation");
    const listenerId = host.log.at(-1).commandId;
    const expired = start();
    expired("", "decoding");
    get("mark").onclick();
    assert.doesNotMatch(get("micState").textContent, /Waiting for Hey Jarvis/);
    showDeletion(view);
    get("evidence").value = "current";
    const state = () => [host.log.length, source.log.length, get("status").textContent];
    const before = state();
    expired("Yes.");
    const ready = { op: "mic", key: "ready", commandId: listenerId, listenerId,
      mode: "conversation", utterance: 0, stateOnly, text: "follow", signalId: 3 };
    host.receive(ready);
    host.receive({ ...ready, text: "conversation", signalId: 1 });
    assert.match(get("micState").textContent, /follow-ups/);
    host.receive({ ...ready, text: "conversation", signalId: 4 });
    host.receive(ready);
    assert.match(get("micState").textContent, /Waiting for Hey Jarvis/);
    assert.deepEqual(state(), before);
    assert.equal(get("evidence").value, "current");
    assert.equal(submit(view, "Yes").review, "preview");
  }
});

test("follow-up readiness cannot replace a newer recording or a restarted listener", () => {
  const view = panel();
  const { host, get } = view;
  const start = arm(view, "conversation");
  const listenerId = host.log.at(-1).commandId;
  start();
  get("mark").onclick();
  const ready = { op: "mic", key: "ready", commandId: listenerId, listenerId,
    mode: "conversation", utterance: 0, text: "follow", signalId: 3 };
  host.receive(ready);
  const next = start();
  host.receive({ ...ready, stateOnly: true, signalId: 4 });
  assert.match(get("micState").textContent, /listening/);
  next("Current question");
  assert.equal(host.log.at(-1).query, "Current question");
  arm(view, "conversation");
  const current = host.log.at(-1).commandId;
  host.receive({ ...ready, text: "conversation", listenerId: current, commandId: current, signalId: 5 });
  host.receive({ ...ready, signalId: 6 });
  assert.match(get("micState").textContent, /Waiting for Hey Jarvis/);
});

test("a late listener shutdown changes only its own mic after Bookmark", () => {
  for (const failure of ["in transit", "superseded", "idle"]) {
    const view = panel("main");
    const { host, get, source } = view;
    const start = arm(view);
    const listenerId = host.log.at(-1).commandId;
    const old = start();
    old("", "decoding");
    get("mark").onclick();
    assert.equal(get("micState").textContent, "Mic on - hands-free");
    showDeletion(view);
    get("evidence").value = "current";
    const state = () => [host.log.length, source.log.length, get("status").textContent];
    const before = state();
    const expired = { op: "mic", commandId: listenerId, listenerId, utterance: 1 };
    host.receive({ ...expired, mode: "chat", key: "onset", utterance: 2 });
    old("Yes.");
    old("", "empty");
    host.receive({ ...expired, mode: "off", key: "failed", commandId: 9999 });
    assert.equal(get("micState").textContent, "Mic on - hands-free");
    // The failure may have been queued on either side of the native port.
    const idle = failure === "idle";
    host.receive({
      ...expired, key: "failed", mode: "off", stateOnly: failure !== "in transit",
      commandId: idle ? host.log.findLast((event) => event.commandId).commandId : listenerId,
      utterance: idle ? 0 : 1, text: "Old failure",
    });
    assert.equal(get("micState").textContent, "Microphone off");
    assert.equal(get("listening").value, "off");
    assert.equal(get("micInput").hidden, true);
    assert.deepEqual(state(), before);
    assert.equal(get("evidence").value, "current");
    assert.equal(submit(view, "Yes").review, "preview");
  }
});

test("saving audio before listening or across a new question updates the right controls", () => {
  const view = panel();
  const { host, get } = view;
  get("saveAudio").onclick();
  host.receive({ op: "audio_saved", commandId: host.log.at(-1).commandId, listenerId: 0 });
  assert.equal(get("status").textContent, "Audio saved · mic off");
  arm(view)();
  const listenerId = host.log.at(-1).commandId;
  get("saveAudio").onclick();
  const { commandId } = host.log.at(-1);
  const help = submit(view, "List capabilities");
  host.receive({ op: "audio_saved", commandId, listenerId });
  assert.equal(get("micState").textContent, "Microphone off");
  host.receive({ op: "ordinary", id: help.id, local: true });
  assert.equal(host.log.at(-1).question, "List capabilities");
});

test("a timeout from the previous listener cannot stop a restarted microphone", () => {
  const view = panel();
  const { host, get } = view;
  const old = arm(view)();
  const listenerId = host.log.at(-1).commandId;
  get("mark").onclick();
  const fresh = arm(view)();
  old("Save a note: obsolete");
  host.receive({ op: "mic", key: "failed", mode: "off", stateOnly: true,
    commandId: listenerId, listenerId, utterance: 1 });
  assert.equal(get("micState").textContent, "Mic on - listening...");
  fresh("Current question");
  assert.equal(host.log.at(-1).query, "Current question");
});

test("saved article labels without a destination do not enter the Jump picker", () => {
  const { host, source, get } = panel(null, {}, { kind: "article" });
  const label = { location: "Area", label: "Question", anchor: "", at: 0 };
  host.receive({ op: "marked", mark: label, jumpable: false });
  assert.match(get("status").textContent, /Saved bookmark/);
  assert.equal(get("marks").hidden, true);
  get("jump").onclick();
  assert.ok(!source.log.some((m) => m.op === "control"));
  host.receive({ op: "marked", mark: { ...label, anchor: "area" }, jumpable: true });
  host.receive({ op: "marked", mark: label, jumpable: false });
  assert.equal(get("bookmarks").items.length, 1);
  get("jump").onclick();
  assert.equal(source.log.at(-1).anchor, "area");
});

test("the invitation keeps player audio, archival and pasted passages separate", () => {
  const markup = fs.readFileSync(path.join(__dirname, "../browser/panel.html"), "utf8");
  assert.match(markup, /<input[^>]*id="audio"[^>]* checked/);
  assert.doesNotMatch(markup, /<input[^>]*id="archive"[^>]* checked/);
  for (const [audio, archive] of [[true, false], [false, true]]) {
    const { host, source, get } = panel(null, {}, {
      invite(get) {
        get("audio").checked = audio;
        get("archive").checked = archive;
        get("paste").value = "0:00 Near the start\n12:00 Unrelated material";
        get("paste").oninput();
      },
    });
    const opening = host.log.find((m) => m.op === "open");
    const start = source.log.find((m) => m.op === "start");
    assert.equal(opening.archive, archive);
    assert.equal(start.audio, audio);
    assert.ok(!("audio" in opening) && !("archive" in start));
    assert.ok(!JSON.stringify([opening, start]).includes("Near the start"));
    get("question").value = "Explain this.";
    get("ask").onclick();
    ordinaryReply(host);
    const request = source.log.at(-1).request;
    source.receive({ op: "evidence", epoch: 0, request });
    assert.match(host.log.at(-1).passage, /Near the start/);
    assert.ok(!JSON.stringify(host.log).includes("Unrelated material"));
    get("end").onclick();
    assert.equal(get("paste").value, "");
  }
});

test("a side question leaves the lesson stream live and requests no additional frame", () => {
  const { host, source, get } = panel("main", { coordination: true });
  get("question").value = "Explain attention.";
  get("ask").onclick();
  const first = host.log.at(-1);
  assert.equal(first.action, "interpret");
  host.receive({ op: "ordinary", id: first.id });
  const request = source.log.at(-1).request;
  source.receive({ op: "evidence", epoch: 0, request });
  host.receive({ op: "context", id: first.id, text: "Lecture" });
  host.receive({ op: "token", id: first.id, text: "First. " });
  const before = host.log.length;
  say({ host, get }, "Side question, what is a key?", "conversation");
  const side = host.log.at(-1);
  assert.equal(side.action, "interpret");
  assert.notEqual(side.id, first.id);
  host.receive({ op: "token", id: first.id, text: "Second." });
  host.receive({ op: "interpreted", id: side.id });
  host.receive({ op: "task", kind: "side", text: "A short answer.", done: true });
  assert.equal(get("answer").textContent, "First. Second.");
  assert.equal(get("sideText").textContent, "A short answer.");
  assert.ok(!host.log.slice(before).some(m => m.op === "cancel"));
  assert.equal(source.log.filter(m => m.op === "evidence").length, 1);
  get("backToAnswer").onclick();
  assert.equal(host.log.at(-1).action, "continue");
});

test("public lookups require explicit review and tasks clear on seek", () => {
  const { host, source, get } = panel("main", { lookup: true, coordination: true, paired: true });
  get("question").value = "private draft";
  get("lookup").onclick();
  assert.equal(get("lookupTopic").value, "private draft");
  assert.equal(get("reviewLookup").hidden, false);
  assert.match(get("lookupNotice").textContent, /ChatGPT/);
  assert.ok(!JSON.stringify(host.log).includes("private draft"));
  get("lookupTopic").value = "backpropagation";
  get("sendLookup").onclick();
  get("sendLookup").onclick();
  const sent = host.log.filter(m => m.action === "research");
  assert.equal(sent.length, 1);
  assert.equal(sent[0].query, "backpropagation");
  assert.equal(get("lookupTopic").value, "");
  host.receive({ op: "task", kind: "research", text: "Information", done: true, success: true,
    sources: [{ title: "Test", url: "https://en.wikipedia.org/?curid=12" }] });
  assert.equal(get("workLinks").items[0].textContent, "[1] Test");
  assert.equal(get("readWork").hidden, false);
  get("readWork").onclick();
  assert.equal(host.log.at(-1).action, "read_aloud");
  source.receive({ op: "seeking" });
  assert.equal(get("workText").textContent, "");
  assert.equal(get("workLinks").items.length, 0);
  assert.equal(get("workCard").hidden, true);
  assert.equal(get("pair").hidden, false);
  get("pair").onclick();
  assert.equal(host.log.at(-1).action, "pair");
});

test("a save crossing a new listen changes the wake label without disarming the new mic", () => {
  const view = panel(null, { wakePhrase: "Blue Moon" });
  const { host, get } = view;
  get("wakePhrase").value = "Athena";
  get("saveAudio").onclick();
  const save = host.log.at(-1);
  arm(view, "wake");
  host.receive({ op: "audio_saved", commandId: save.commandId, listenerId: 0, wakePhrase: "Athena" });
  host.receive({ op: "mic", key: "ready", commandId: host.log.at(-1).commandId, mode: "wake", text: "wake", utterance: 0 });
  assert.equal(get("listening").value, "wake");
  assert.match(get("micState").textContent, /waiting for Athena/);
});

test("the audio panel shares the selected voice and transcriber with the host", () => {
  const { host, get } = panel("model");
  host.receive({
    op: "audio_options",
    input: { options: ["USB"], selected: "USB" },
    output: { options: ["Phones"], selected: "Phones" },
    channel: "1",
    voice: "Heart (US)", voices: ["Heart (US)", "Emma (UK)"],
    recognizer: "Automatic", recognizers: ["Automatic", "Whisper"],
    wake: "Athena",
  });
  assert.equal(get("wakePhrase").value, "Athena");
  get("wakePhrase").value = "Blue Moon";
  assert.equal(get("speechVoice").items.length, 2);
  assert.equal(get("recognizer").value, "Automatic");
  get("speechVoice").value = "Emma (UK)";
  get("testAudio").onclick();
  assert.equal(host.log.at(-1).op, "save_audio");
  assert.equal(host.log.at(-1).voice, "Emma (UK)");
  assert.equal(host.log.at(-1).recognizer, "Automatic");
  assert.equal(host.log.at(-1).wake, "Blue Moon");
  host.receive({ op: "audio_saved", commandId: host.log.at(-1).commandId, wakePhrase: "Blue Moon" });
  assert.equal(get("listening").value, "off");
  arm({ host, get }, "wake");
  host.receive({ op: "mic", key: "ready", commandId: host.log.at(-1).commandId, mode: "wake", text: "wake", utterance: 0 });
  assert.match(get("micState").textContent, /waiting for Blue Moon/);
});

test("speech navigation needs no turn or frame and a disconnect keeps read aloud enabled", () => {
  const { host, source, get } = panel("model");
  get("speak").checked = true;
  get("answer").textContent = "Last answer.";
  host.receive({ op: "sound_error", text: "Audio unavailable." });
  assert.equal(get("speak").checked, true);
  assert.match(get("speechStatus").textContent, /unavailable/);
  get("speechResume").onclick();
  assert.equal(host.log.at(-1).text, "resume speech");
  get("speechAll").onclick();
  assert.equal(host.log.at(-1).text, "read the rest");
  get("waitingCue").value = "off";
  get("waitingCue").onchange();
  assert.equal(host.log.at(-1).mode, "off");
  say({ host, get }, "Repeat the last sentence.");
  assert.equal(host.log.at(-1).op, "playback");
  assert.equal(host.log.at(-1).text, "Repeat the last sentence.");
  say({ host, get }, "Resume speech, yeah.");
  assert.equal(host.log.at(-1).op, "playback");
  assert.equal(host.log.at(-1).text, "Resume speech, yeah.");
  assert.equal(get("answer").textContent, "Last answer.");
  assert.ok(!source.log.some((item) => item.op === "evidence"));
});

test("ChatGPT starts text only and an explicit frame lasts one turn", () => {
  const { host, source, get } = panel("model");
  assert.equal(get("preload").disabled, true);
  assert.equal(get("evidence").value, "text");
  assert.match(get("provider").textContent, /ChatGPT/);
  get("evidence").value = "current";
  get("question").value = "What colour is this?";
  get("ask").onclick();
  ordinaryReply(host);
  const request = source.log.at(-1).request;
  assert.equal(get("evidence").value, "text");
  source.receive({ op: "evidence", epoch: 0, request, image: "image" });
  assert.equal(host.log.at(-1).useFrame, true);
  host.receive({ op: "answer", id: request, text: "Red." });
  assert.equal(get("answer").textContent, "Red.");
  get("question").value = "Explain.";
  get("ask").onclick();
  ordinaryReply(host);
  assert.equal(source.log.at(-1).textOnly, true);
});

test("follow-up state is visible and the source shortcut disarms the mic", () => {
  const { host, get, command } = panel();
  arm({ host, get }, "conversation");
  assert.equal(host.log.at(-1).mode, "conversation");
  host.receive({ op: "mic", key: "ready", text: "follow", mode: "conversation",
    commandId: host.log.at(-1).commandId, utterance: 0 });
  assert.match(get("micState").textContent, /follow-ups/);
  command("mute", { id: 1 });
  assert.equal(host.log.at(-1).mode, "off");
});

test("review keeps the original moment and submits the edited voice question exactly once", () => {
  const { host, source, get } = panel();
  get("reviewSpeech").checked = true;
  get("question").value = "private typed draft";
  const sample = { op: "sample", epoch: 0, at: 27, playing: false, rate: 1.5 };
  source.receive(sample);
  const heard = arm({ host, get }, "wake")();
  heard("Why back propane?");
  assert.equal(get("heardText").value, "Why back propane?");
  assert.equal(get("review").hidden, false);
  assert.match(get("heardAt").textContent, /00:00:27/);
  assert.equal(host.log.at(-1).mode, "off");
  assert.ok(!host.log.some((m) => m.op === "ask"));
  heard("late");
  assert.equal(get("heardText").value, "Why back propane?");
  get("heardText").value = "Why backpropagation?";
  get("submitHeard").onclick();
  get("submitHeard").onclick();
  ordinaryReply(host);
  const { request } = source.log.at(-1);
  source.receive(sample);
  source.receive({ op: "evidence", epoch: 0, request });
  source.receive({ op: "evidence", epoch: 0, request });
  assert.deepEqual(
    host.log.filter((m) => m.op === "ask").map((m) => m.question),
    ["Why backpropagation?"],
  );
  assert.ok(!JSON.stringify(host.log).includes("propane"));
  assert.equal(get("heardText").value, "");
  assert.equal(get("question").value, "private typed draft");
});

test("discard, seek, playback and a late position update never move a reviewed question", () => {
  for (const action of ["interrupt", "discard", "seek", "play", "late"]) {
    const { host, source, get } = panel();
    get("reviewSpeech").checked = true;
    const sample = {
      op: "sample",
      epoch: 0,
      at: 27,
      playing: false,
      rate: 1.5,
    };
    source.receive(sample);
    say({ host, get }, "Misheard", "once");
    assert.equal(get("heardText").value, "Misheard");
    if (action === "interrupt") get("cancel").onclick();
    if (action === "discard") get("discardHeard").onclick();
    if (action === "seek") source.receive({ op: "seeking" });
    if (action === "play") source.receive({ ...sample, playing: true });
    get("submitHeard").onclick();
    if (action === "late") ordinaryReply(host);
    const request = source.log.at(-1)?.request;
    if (action === "late") source.receive({ ...sample, at: 27.01 });
    source.receive({ op: "evidence", epoch: 0, request });
    assert.ok(!host.log.some((m) => m.op === "ask"), action);
    assert.equal(get("heardText").value, "", action);
  }
});

test("in-flight recognition cannot attach an utterance to a new section", () => {
  const { host, source, get } = panel();
  get("reviewSpeech").checked = true;
  source.receive({ op: "sample", epoch: 0, at: 0, heading: "First" });
  const heard = arm({ host, get })();
  source.receive({ op: "sample", epoch: 0, at: 0, heading: "Second" });
  heard("Which one?");
  assert.equal(get("review").hidden, true);
  assert.ok(!host.log.some((m) => m.op === "ask"));
});

test("automatic hearing is temporary and stop listening stays immediate during review mode", () => {
  const { host, get, timers } = panel();
  const start = arm({ host, get });
  start()("How so?");
  assert.match(get("heard").textContent, /How so/);
  for (const expire of timers.values()) expire();
  assert.equal(get("heard").textContent, "");
  get("reviewSpeech").checked = true;
  start()("Stop listening.");
  assert.equal(host.log.at(-1).mode, "off");
  assert.equal(get("review").hidden, true);
});

test("local spelling suggestions are opt-in, updated on seek and cleared on stop", () => {
  const { host, source, get } = panel();
  get("options").open = true;
  source.receive({
    op: "sample",
    epoch: 0,
    at: 30,
    caption: "Searle discusses backpropagation",
  });
  const item = (term) =>
    get("termChoices").items.find((b) => b.textContent === term);
  item("Searle").onclick();
  assert.ok(!host.log.some((m) => m.op === "mic_terms"));
  get("applyTerms").onclick();
  assert.equal(host.log.at(-1).op, "mic_terms");
  assert.equal(host.log.at(-1).terms.join(), "Searle");
  source.receive({
    op: "sample",
    epoch: 1,
    at: 430,
    caption: "Multiplication",
  });
  assert.equal(item("Searle"), undefined);
  assert.ok(item("Multiplication"));
  get("clearTerms").onclick();
  assert.equal(host.log.at(-1).terms.length, 0);
  get("terms").value = "my private hints";
  get("end").onclick();
  assert.equal(get("terms").value, "");
  assert.equal(get("termChoices").items.length, 0);
});

test("spoken detours, returns and experiment feedback route to the right action", () => {
  const { host, source, get } = panel();
  const start = arm({ host, get }, "wake");
  const say = (text) => {
    start()(text);
    ordinaryReply(host);
  };
  say("Hang on. What is a derivative?");
  const { request } = source.log.at(-1);
  source.receive({ op: "evidence", epoch: 0, request });
  assert.equal(host.log.at(-1).detour, true);
  say("OK, back to it.");
  assert.equal(host.log.at(-1).op, "return");
  say("What can I build with this?");
  assert.equal(host.log.at(-1).op, "experiment");
  host.receive({
    op: "experiment",
    offer: { suggestion_id: "one", sources: [] },
  });
  say("Dismiss that idea.");
  assert.equal(host.log.at(-1).action, "dismissed");
  assert.equal(host.log.at(-1).id, "one");
});

test("Later survives a panel update until the learner requests a recap", () => {
  const { host, get } = panel();
  const point = {
    id: "p",
    ignored_session: "active",
    question: "Why?",
    location: "0:27",
  };
  host.receive({ op: "point", action: "ignore", point });
  host.receive({ op: "point", point });
  assert.equal(get("point").hidden, true);
  say({ host, get }, "Where were we?", "wake");
  ordinaryReply(host);
  assert.equal(get("point").hidden, false);
});

test("open microphone requires a choice, pauses on speech and stops on interrupt", () => {
  const { host, source, get } = panel();
  assert.equal(
    host.log.some((e) => e.op === "mic_mode"),
    false,
  );
  get("speak").checked = true;
  get("speak").onchange();
  assert.equal(host.log.at(-1).op, "read_aloud");
  const start = arm({ host, get });
  assert.equal(host.log.at(-1).mode, "chat");
  const heard = start();
  assert.equal(source.log.at(-1).action, "pause");
  get("question").value = "A draft bookmark";
  heard("Why did he do that?");
  ordinaryReply(host);
  assert.equal(get("question").value, "A draft bookmark");
  const evidence = source.log.at(-1);
  assert.equal(evidence.op, "evidence");
  source.receive({ op: "evidence", epoch: 0, request: evidence.request });
  assert.equal(host.log.at(-1).question, "Why did he do that?");
  get("cancel").onclick();
  assert.equal(host.log.at(-1).mode, "off");
  assert.equal(get("micState").textContent, "Microphone off");
});
test("explicit microphone stops abandon pending approvals before disarming", () => {
  for (const text of [
    "Microphone off", "Stop listening.", "Jarvis, microphone off!",
    "Hey Athena, stop listening.", "Athena, microphone off!", "Please, stop listening.",
  ]) {
    for (const input of ["typed", "spoken", "review"]) {
      const { host, source, get } = panel(null, { coordination: true });
      get("reviewSpeech").checked = input === "review";
      const heard = input === "typed" ? null : arm({ host, get })();
      const start = host.log.length;
      if (input === "typed") {
        get("question").value = text;
        get("ask").onclick();
      } else {
        heard(text);
      }
      const events = host.log.slice(start);
      assert.deepEqual(events.map((e) => e.op), ["cancel", "mic_mode"], text);
      assert.equal(events[0].replace, false, text);
      assert.equal(events[1].mode, "off");
      assert.equal(get("question").value, "");
      assert.ok(!source.log.some((e) => e.op === "evidence"));
    }
  }
});

test("an ordinary spoken reply still uses the selected lesson evidence", () => {
  for (const review of [false, true]) {
    const { host, source, get } = panel(null, { coordination: true });
    get("reviewSpeech").checked = review;
    say({ host, get }, "Explain this.");
    if (review) {
      assert.equal(host.log.at(-1).mode, "off");
      get("submitHeard").onclick();
    }
    const turn = host.log.at(-1);
    assert.equal(turn.action, "interpret");
    host.receive({ op: "ordinary", id: turn.id });
    assert.deepEqual(host.log.filter((e) => e.op === "cancel").map((e) => e.replace), [true]);
    const evidence = source.log.at(-1);
    source.receive({ op: "evidence", epoch: 0, request: evidence.request });
    assert.equal(host.log.at(-1).op, "ask");
    assert.equal(host.log.at(-1).question, "Explain this.");
  }
});

function submit({ host, get }, text) {
  get("question").value = text;
  get("ask").onclick();
  return host.log.at(-1);
}

function startCard({ host, get }, action) {
  if (action === "practice")
    host.receive({ op: "point", point: { id: "saved", question: "Why?", location: "0:27" } });
  else host.receive({ op: "experiment", offer: { suggestion_id: "saved", sources: [] } });
  get(action).onclick();
  const event = host.log.at(-1);
  assert.equal(event.id, "saved");
  assert.equal(event.action, action);
  assert.ok(Number.isInteger(event.request));
  assert.equal(event.epoch, 0);
  return event.request;
}

test("guide answers stream without source evidence or a saved discussion label", () => {
  const view = panel("main", { coordination: true });
  const { host, get } = view;
  const { id } = submit(view, "How does Athena handle a long silence?");
  host.receive({ op: "ordinary", id, local: true });
  assert.equal(host.log.at(-1).op, "ask");
  assert.equal(host.log.at(-1).useFrame, undefined);
  host.receive({ op: "context", id, text: "Athena guide" });
  host.receive({ op: "token", id, text: "You can review" });
  assert.equal(get("answer").textContent, "You can review");
  host.receive({ op: "answer", id, guide: true, preference: true, text: "You can review a draft." });
  assert.equal(get("status").textContent, "Athena guide · session only");
  assert.equal(get("answer").textContent, "You can review a draft.");
});

test("superseded practice and experiment streams cannot overwrite help or cancel its reply", () => {
  for (const action of ["practice", "develop"]) {
    for (const phase of ["interpret", "answer", "done"]) {
      const view = panel("main", { coordination: true });
      const { host, get } = view;
      const id = startCard(view, action);
      host.receive({ op: "context", id, text: "Saved question" });
      host.receive({ op: "token", id, text: "Working" });
      assert.equal(get("answer").textContent, "Working");
      const help = submit(view, "List capabilities");
      assert.ok(help.id > id);
      const ordinary = { op: "ordinary", id: help.id, local: true };
      const answer = { op: "answer", id: help.id, text: "Local help", instant: true, preference: true };
      if (phase !== "interpret") host.receive(ordinary);
      if (phase === "done") host.receive(answer);
      get("evidence").value = "current";
      const state = () => ["answer", "context", "status"].map((key) => get(key).textContent);
      const before = state();
      for (const old of [id, undefined]) {
        for (const op of ["status", "context", "token", "answer", "error", "dropped", "playback"])
          host.receive({ op, id: old, text: "Late", asked: op === "playback" });
      }
      assert.deepEqual(state(), before, phase);
      if (phase === "interpret") host.receive(ordinary);
      assert.equal(host.log.at(-1).question, "List capabilities");
      if (phase !== "done") host.receive(answer);
      assert.equal(get("answer").textContent, "Local help");
      assert.equal(get("evidence").value, "current");
    }
  }
});

test("only the current request can finish or fail a repeated card action", () => {
  for (const action of ["practice", "develop"]) {
    const view = panel(null, { coordination: true });
    const { host, get } = view;
    const first = startCard(view, action);
    const next = startCard(view, action);
    assert.ok(next > first);
    host.receive({ op: "answer", id: first, text: "Stale" });
    host.receive({ op: "error", id: first, text: "Old error" });
    host.receive({ op: "answer", id: next, text: "Here it is", draft: action === "develop" });
    assert.equal(get("answer").textContent, "Here it is");
    const again = startCard(view, action);
    host.receive({ op: "error", id: again, text: "Unavailable" });
    host.receive({ op: "answer", id: again, text: "Too late" });
    assert.equal(get("status").textContent, "Unavailable");
    assert.equal(get("answer").textContent, "");
  }
});

test("late player, audio and return messages cannot disturb a new request", () => {
  const view = panel("main", { coordination: true });
  const { host, source, get } = view;
  startCard(view, "practice");
  const old = source.log.at(-1);
  assert.equal(old.action, "pause");
  const { commandId } = host.log.at(-1);
  const help = submit(view, "List capabilities");
  get("evidence").value = "current";
  const counts = [host.log.length, source.log.length];
  const pin = { id: "saved", replay_at: 20, rate: 1 };
  host.receive({ op: "return_plan", pin, commandId });
  host.receive({ op: "audio_saved", commandId });
  host.receive({ op: "error", commandId, text: "Old audio error" });
  source.receive({ op: "error", controlId: old.controlId, text: "Old player error" });
  assert.deepEqual([host.log.length, source.log.length], counts);
  host.receive({ op: "ordinary", id: help.id, local: true });
  assert.equal(host.log.at(-1).question, "List capabilities");
  assert.equal(get("evidence").value, "current");
  host.receive({ op: "answer", id: help.id, text: "Local help." });
  assert.equal(get("answer").textContent, "Local help.");

  get("returnLesson").onclick();
  host.receive({ op: "return_plan", pin, commandId: host.log.at(-1).commandId });
  const player = source.log.at(-1);
  assert.equal(player.action, "detour");
  source.receive({ op: "seeking" });
  source.receive({ op: "sample", epoch: 1, at: 20, playing: true, rate: 1 });
  source.receive(player);
  assert.equal(host.log.at(-1).op, "returned");
  assert.equal(host.log.at(-1).id, pin.id);
  const total = host.log.length;
  source.receive(player);
  assert.equal(host.log.length, total);
});

test("player failure and setup failure retire only their own pending speech", () => {
  const view = panel("main", { coordination: true });
  const { host, source, get } = view;
  const start = arm(view);
  const first = start();
  const paused = source.log.at(-1);
  source.receive({ op: "error", controlId: paused.controlId, text: "Could not pause." });
  assert.equal(get("status").textContent, "Could not pause.");
  get("evidence").value = "current";
  const before = host.log.length;
  first("Save a note: stale");
  assert.equal(host.log.length, before);
  const current = start();
  source.receive({ op: "error", controlId: paused.controlId, text: "Old pause error." });
  current("Current question");
  assert.equal(host.log.at(-1).query, "Current question");
  assert.equal(get("evidence").value, "text");
  get("cancel").onclick();
  arm(view, "once");
  host.receive({ op: "mic", key: "failed", mode: "off", utterance: 0,
    commandId: host.log.at(-1).commandId, text: "Fixture unavailable" });
  assert.equal(get("status").textContent, "Fixture unavailable");
  assert.equal(get("micState").textContent, "Microphone off");
});

function prepareDeletion(view) {
  const { host, source } = view;
  const turn = submit(view, "Forget that note");
  host.receive({ op: "ordinary", id: turn.id });
  source.receive({ op: "evidence", epoch: 0, request: source.log.at(-1).request });
  return { op: "answer", id: turn.id, review: "preview", text: "Delete the note?" };
}

function showDeletion(view) {
  view.host.receive(prepareDeletion(view));
  assert.equal(view.get("answer").textContent, "Delete the note?");
}

test("replacement retires interpretation, evidence and delayed previews immediately", () => {
  for (const phase of ["interpret", "evidence", "answer"]) {
    const view = panel("main", { coordination: true });
    const { host, source, get } = view;
    get("evidence").value = "current";
    const old = submit(view, "Forget that note");
    if (phase !== "interpret") host.receive({ op: "ordinary", id: old.id });
    const request = source.log.at(-1).request;
    const evidence = { op: "evidence", epoch: 0, request, image: "old frame" };
    if (phase === "answer") source.receive(evidence);
    const pause = submit(view, "Pause");
    const before = host.log.length;
    host.receive({ op: "ordinary", id: old.id });
    source.receive(evidence);
    host.receive({ op: "answer", id: old.id, review: "unseen", text: "Delete?" });
    assert.ok(!host.log.slice(before).some((m) => ["ask", "review_shown"].includes(m.op)), phase);
    assert.notEqual(get("answer").textContent, "Delete?");
    host.receive({ op: "ordinary", id: pause.id });
    const yes = submit(view, "Yes");
    assert.ok(!yes.review);
    host.receive({ op: "ordinary", id: yes.id, local: true, review: "unseen" });
    assert.ok(!host.log.at(-1).review, "interpretation cannot issue approval");
    assert.equal(get("evidence").value, "text");
  }
});

test("a one-shot frame belongs only to its submission, including local help and cancellations", () => {
  for (const action of ["Cancel", "List capabilities", "What can you do right now?", "Pause", "side", "error", "interrupt"]) {
    const view = panel("main", { coordination: true });
    const { host, source, get } = view;
    showDeletion(view);
    get("mode").value = "teach";
    get("evidence").value = "current";
    const before = source.log.length;
    if (action === "interrupt") get("cancel").onclick();
    else if (action === "side") get("sideQuestion").onclick();
    else {
      const turn = submit(view, action);
      assert.equal(get("evidence").value, "text", action);
      if (action === "error") host.receive({ op: "error", text: "Failed" });
      else if (action === "Pause") host.receive({ op: "ordinary", id: turn.id });
      else {
        host.receive({ op: "ordinary", id: turn.id, local: true });
        const ask = host.log.at(-1);
        assert.equal(ask.mode, "teach");
        assert.ok(!("image" in ask || "passage" in ask));
        host.receive({ op: "answer", id: turn.id, text: "Local." });
      }
    }
    assert.ok(!source.log.slice(before).some((m) => m.op === "evidence"), action);
    source.receive({ op: "sample", epoch: 0, at: 28, rate: 1, playing: false });
    const next = submit(view, "Explain this.");
    host.receive({ op: "ordinary", id: next.id });
    const evidence = source.log.at(-1);
    assert.equal(evidence.textOnly, true, action);
    source.receive({ op: "evidence", request: evidence.request, epoch: 0, image: "unexpected" });
    assert.equal(host.log.at(-1).useFrame, false, action);
    assert.ok(!host.log.at(-1).image);
  }
});

test("a failing primary stream cannot retire the next submission", () => {
  const view = panel(null, { coordination: true });
  const { host, source, get } = view;
  const old = submit(view, "Explain this.");
  host.receive({ op: "ordinary", id: old.id });
  source.receive({ op: "evidence", epoch: 0, request: old.id });
  const help = submit(view, "List capabilities");
  host.receive({ op: "error", id: old.id, text: "Model unavailable." });
  host.receive({ op: "ordinary", id: help.id, local: true });
  assert.equal(host.log.at(-1).question, "List capabilities");
  host.receive({ op: "answer", id: help.id, text: "Local help." });
  assert.equal(get("answer").textContent, "Local help.");
});

test("help ignores a missing previous frame and stale source errors", () => {
  for (const text of ["Please list capabilities", "What can you do right now?"]) {
    const view = panel(null, { coordination: true });
    const { host, source, get } = view;
    const old = submit(view, "Explain this.");
    host.receive({ op: "ordinary", id: old.id });
    get("evidence").value = "previous";
    const before = source.log.length;
    const help = submit(view, text);
    source.receive({ op: "error", request: old.id, text: "Previous frame unavailable" });
    host.receive({ op: "ordinary", id: help.id, local: true });
    assert.equal(host.log.at(-1).op, "ask");
    assert.equal(host.log.at(-1).question, text);
    assert.equal(get("evidence").value, "auto");
    assert.equal(source.log.length, before);
    host.receive({ op: "answer", id: help.id, text: "Local help." });
    assert.equal(get("answer").textContent, "Local help.");
  }
});

test("local review decisions skip frame selection and lesson evidence", () => {
  for (const text of ["Cancel", "No, thanks", "Yes", "Yes, please!"]) {
    for (const input of ["typed", "voice", "reviewed"]) {
      const { host, source, get } = panel(null, { coordination: true });
      showDeletion({ host, source, get });
      const before = source.log.length;
      get("evidence").value = "previous";
      if (input === "typed") {
        get("question").value = text;
        get("ask").onclick();
      } else {
        get("reviewSpeech").checked = input === "reviewed";
        say({ host, get }, text, "chat", "preview");
        if (input === "reviewed") get("submitHeard").onclick();
      }
      const turn = host.log.at(-1);
      assert.equal(turn.review, "preview");
      host.receive({ op: "ordinary", id: turn.id, local: true });
      const ask = host.log.at(-1);
      assert.equal(ask.op, "ask");
      assert.equal(ask.id, turn.id);
      assert.equal(ask.review, "preview");
      assert.equal(ask.question, text);
      assert.ok(!("image" in ask || "passage" in ask));
      assert.ok(!source.log.slice(before).some((m) => m.op === "evidence"));
      host.receive({ op: "answer", id: turn.id, instant: true, preference: true, text: "Done." });
      assert.equal(get("answer").textContent, "Done.");
      assert.equal(get("question").value, "");
    }
  }
});

test("a local recap, edited approval or missing frame retires the previous review", () => {
  const { host, source, get } = panel(null, { coordination: true });
  host.receive({ op: "point", point: { id: 1, location: "0:30", question: "Why?" } });
  get("question").value = "Where were we?";
  get("ask").onclick();
  host.receive({ op: "ordinary", id: host.log.at(-1).id });
  assert.match(get("answer").textContent, /Why\?/);
  assert.equal(host.log.at(-1).op, "recap");

  get("question").value = "Yes";
  get("ask").onclick();
  get("question").value = "Actually, no";
  host.receive({ op: "ordinary", id: host.log.at(-1).id, local: true });
  assert.equal(host.log.at(-1).op, "dismiss_review");
  get("evidence").value = "previous";
  get("ask").onclick();
  host.receive({ op: "ordinary", id: host.log.at(-1).id });
  source.receive({ op: "evidence", epoch: 0, request: source.log.at(-1).request });
  assert.equal(host.log.at(-1).op, "dismiss_review");
  assert.ok(!host.log.some((m) => m.op === "ask"));
});

test("only the display acknowledged at speech onset can supply a decision, even after edits", () => {
  for (const reviewed of [false, true]) {
    for (const atOnset of [undefined, null, "older", "preview"]) {
      const view = panel("main", { coordination: true });
      const { host, get, source } = view;
      get("reviewSpeech").checked = reviewed;
      arm(view);
      if (atOnset === "older")
        host.receive({ ...prepareDeletion(view), review: "older" });
      const answer = prepareDeletion(view);
      const packet = { op: "mic", mode: "chat", commandId: host.log.at(-1).commandId, utterance: 1 };
      const onset = { ...packet, key: "onset", text: "", review: atOnset };
      const send = host.postMessage;
      host.postMessage = (message) => {
        if (message.op === "review_shown") assert.equal(get("answer").textContent, answer.text);
        send(message);
      };
      get("evidence").value = "current";
      const before = source.log.length;
      host.receive(answer);
      assert.deepEqual({ ...host.log.at(-1) }, {
        op: "review_shown", session: "active", epoch: 0, review: answer.review,
      });
      assert.equal(get("evidence").value, "current");
      // Even if the whole recording is delivered after display, later packets
      // and the editor cannot supply a missing or different onset identity.
      host.receive(onset);
      host.receive({ ...packet, key: "decoding", review: answer.review });
      host.receive({ ...packet, key: "voice", text: "Yes", review: answer.review });
      if (reviewed) {
        assert.equal(get("heardText").value, "Yes");
        get("heardText").value = "Yes, please!";
        get("submitHeard").onclick();
      }
      const decision = host.log.at(-1);
      const expected = atOnset === answer.review ? answer.review : null;
      assert.equal(decision.query, reviewed ? "Yes, please!" : "Yes");
      assert.equal(decision.review, expected);
      host.receive({ op: "ordinary", id: decision.id, local: true });
      const ask = host.log.at(-1);
      assert.equal(ask.review, expected);
      assert.equal(get("evidence").value, "text");
      assert.ok(!("image" in ask || "passage" in ask));
      assert.ok(!source.log.slice(before).some((m) => m.op === "evidence"));
    }
  }
});

test("a hidden preview is acknowledged only if it is still current when shown", () => {
  for (const cancelled of [false, true]) {
    const view = panel(null, { coordination: true });
    const { host, get, document } = view;
    let reveal;
    document.hidden = true;
    document.addEventListener = (name, callback) => {
      assert.equal(name, "visibilitychange");
      reveal = callback;
    };
    showDeletion(view);
    const receipts = () => host.log.filter((m) => m.op === "review_shown");
    assert.equal(receipts().length, 0);
    if (cancelled) get("cancel").onclick();
    document.hidden = false;
    reveal();
    assert.deepEqual(receipts().map((m) => m.review), cancelled ? [] : ["preview"]);
  }
});

function tryWhileDisconnected(view) {
  const { host, get, source, command } = view;
  const before = host.log.length;
  get("evidence").value = "current";
  submit(view, "Forget that note");
  get("cancel").onclick();
  submit(view, "Yes");
  get("play").onclick();
  command("ask", { id: 1 });
  source.receive({ op: "sample", epoch: 0, at: 27, caption: "Private caption" });
  assert.equal(host.log.length, before);
  assert.deepEqual(source.log, []);
  assert.notEqual(get("input").hidden, false);
}

test("no source, evidence, command or audio can leave before the compatibility check", () => {
  for (const failure of [
    { op: "error", text: "Start following first" }, // older native host
    { op: "ready", session: "legacy" }, ready(),
    { op: "hello" }, { op: "hello", reviewAck: "true" }, { op: "hello", reviewAck: true },
    "disconnected", "timeout",
  ]) {
    const view = beforeFollow();
    const { host, source, get, timers } = view;
    get("archive").checked = get("audio").checked = true;
    get("paste").value = "0:00 Private passage";
    get("paste").oninput();
    tryWhileDisconnected(view);
    get("follow").onclick();
    tryWhileDisconnected(view);
    assert.deepEqual(host.log.map((msg) => ({ ...msg })), [hello]);
    if (failure === "disconnected") host.drop();
    else if (failure === "timeout") for (const expire of timers.values()) expire();
    else host.receive(failure);
    assert.equal(source.disconnected, true);
    assert.equal(get("signal").textContent, "Capture off");
    assert.equal(get("paste").value, "");
    assert.equal(get("input").hidden, true);
    const reason = get("status").textContent;
    assert.match(reason, /reload.*extension/i);
    assert.match(reason, /invitation/i);
    host.receive(hello);
    host.receive(ready());
    host.receive({ op: "error", text: "Late error" });
    host.drop();
    get("follow").onclick();
    tryWhileDisconnected(view);
    assert.equal(get("status").textContent, reason);
    assert.deepEqual(host.log.map((msg) => ({ ...msg })), [hello]);
  }
});

test("a greeting alone cannot start capture or accept an unverified session", () => {
  for (const missing of [
    { reviewAck: undefined }, { reviewAck: 1 }, { coordination: false }, { session: "" },
    { bookmarks: null }, { questions: undefined },
  ]) {
    const view = beforeFollow();
    const { host, get } = view;
    get("follow").onclick();
    host.receive(hello);
    assert.deepEqual(host.log.map((msg) => msg.op), ["hello", "open"]);
    tryWhileDisconnected(view);
    host.receive(ready(missing));
    assert.equal(host.disconnected, true);
    assert.match(get("status").textContent, /reload.*extension/i);
    tryWhileDisconnected(view);
  }
});

test("late greetings cannot replace the active invitation or start capture twice", () => {
  const view = panel();
  const { host, get, source } = view;
  get("follow").onclick();
  host.receive(hello);
  host.receive(ready({ session: "replacement" }));
  assert.deepEqual(host.log.map((msg) => msg.op), ["hello", "open"]);
  assert.deepEqual(source.log.map((msg) => msg.op), ["start"]);
  assert.equal(submit(view, "List capabilities").session, "active");
});

test("speech can only confirm a preview visible from onset to submission", () => {
  for (const reviewed of [false, true]) {
    for (const delay of ["late preview", "missing onset", "changed answer"]) {
      const view = panel(null, { coordination: true });
      const { host, get } = view;
      get("reviewSpeech").checked = reviewed;
      if (delay !== "late preview") showDeletion(view);
      const start = arm(view);
      const heard = delay === "missing onset" ? null : start("preview");
      if (delay === "late preview") showDeletion(view);
      if (delay === "changed answer") get("answer").textContent = "Different answer.";
      const before = host.log.length;
      if (heard) heard("Yes");
      else host.receive({ op: "mic", key: "voice", mode: "chat", text: "Yes",
        commandId: host.log.at(-1).commandId, utterance: 1 });
      if (delay !== "changed answer") {
        assert.equal(host.log.length, before, delay);
        assert.ok(!get("heardText").value);
        continue;
      }
      if (reviewed) get("submitHeard").onclick();
      const decision = host.log.at(-1);
      assert.equal(decision.query, "Yes");
      assert.ok(!decision.review, delay);
      host.receive({ op: "ordinary", id: decision.id, local: true });
      assert.ok(!host.log.at(-1).review, delay);
    }
  }
});

test("a superseded decision or empty voice draft cannot submit a late Yes", () => {
  const { host, get } = panel(null, { coordination: true });
  get("question").value = "Yes";
  get("ask").onclick();
  const first = host.log.at(-1);
  get("question").value = "Cancel";
  get("ask").onclick();
  const next = host.log.at(-1);
  host.receive({ op: "ordinary", id: first.id, local: true });
  assert.ok(!host.log.some((m) => m.op === "ask"));
  host.receive({ op: "ordinary", id: next.id, local: true });
  assert.equal(host.log.at(-1).question, "Cancel");
  get("reviewSpeech").checked = true;
  say({ host, get }, "Yes");
  get("heardText").value = " ";
  get("submitHeard").onclick();
  assert.equal(host.log.at(-1).op, "dismiss_review");
});

function openPractice() {
  const view = panel("main", { guidedPractice: true, return_point: {
    id: "p1", location: "0:00:27", question: "Why multiply?", status: "open",
  } });
  const { get, host } = view;
  assert.equal(get("guidedPractice").hidden, false);
  get("guidedPractice").onclick();
  const request = host.log.at(-1);
  assert.equal(request.action, "preview");
  assert.equal(request.point, "p1");
  host.receive({ op: "guided", stage: "preview", key: "key", commandId: request.commandId,
    options: [{ Topic: "Rates", "Prerequisite for": "Chain rule", Gaps: "<text only>" }] });
  assert.match(get("guidedDetails").textContent, /<text only>/);
  assert.equal(get("guidedPreview").hidden, false);
  get("mode").value = "collaborate";
  get("startPractice").onclick();
  const start = host.log.at(-1);
  assert.equal(start.mode, "collaborate");
  assert.equal(start.choice, 0);
  get("startPractice").onclick();
  assert.equal(host.log.at(-1), start);
  host.receive({ op: "answer", id: start.request, text: "Exercise", guided: {
    key: "key", stage: "exercise", topic: "Rates", exercise: "Exercise",
  } });
  assert.equal(get("guidedExercise").hidden, false);
  get("guidedAttempt").value = "My attempt";
  get("checkPractice").onclick();
  assert.equal(host.log.at(-1).answer, "My attempt");
  const feedback = { op: "answer", text: "Feedback", id: host.log.at(-1).request,
    guided: { key: "key", stage: "feedback", receipt: "r1", exercise: "Exercise",
      answer: "My attempt", topic: "Rates" } };
  return { ...view, feedback };
}

test("guided practice requires a fresh explicit assessment and clears drafts after saving", () => {
  const { get, host, feedback } = openPractice();
  host.receive(feedback);
  assert.equal(get("answer").textContent, "Feedback");
  assert.equal(get("guidedFeedback").hidden, false);
  assert.match(get("guidedWork").textContent, /My attempt/);
  get("guidedRating").value = "1";
  get("guidedKind").value = "gap";
  get("guidedObservation").value = "Need to check units";
  get("savePractice").onclick();
  assert.equal(host.log.at(-1).action, "check");
  get("guidedMastery").value = "0";
  get("savePractice").onclick();
  const save = host.log.at(-1);
  assert.equal(save.action, "save");
  assert.equal(save.confirmed, true);
  assert.equal(save.receipt, "r1");
  assert.equal(save.mastery, 0);
  assert.equal(save.observation, "Need to check units");
  get("savePractice").onclick();
  assert.equal(host.log.at(-1), save);
  host.receive({ op: "error", text: "Retry", commandId: save.commandId });
  get("savePractice").onclick();
  const retry = host.log.at(-1);
  assert.ok(retry.commandId > save.commandId);
  assert.equal(retry.receipt, save.receipt);
  get("speak").onchange();
  assert.ok(host.log.at(-1).commandId > retry.commandId);
  host.receive({ op: "guided", stage: "saved", key: "key", review: "wrong", topic: "Rates",
    mastery: 0, due: "2026-12-30T12:00:00Z", commandId: retry.commandId });
  assert.equal(get("guidedFeedback").hidden, false);
  host.receive({ op: "guided", stage: "saved", key: "key", review: "r1", topic: "Rates",
    mastery: 0, due: "2026-12-30T12:00:00Z", commandId: retry.commandId });
  assert.match(get("guidedStatus").textContent, /Next review/);
  assert.equal(get("guidedFeedback").hidden, true);
  assert.equal(get("guidedAttempt").value, "");
  assert.equal(get("guidedWork").textContent, "");
  get("returnLesson").onclick();
  assert.equal(get("guided").hidden, true);
  assert.equal(host.log.at(-1).op, "return");
});

test("late replies, voice, skips and seeks never confirm a practice review", () => {
  for (const action of ["skip", "seek", "voice", "stop"]) {
    const view = openPractice();
    const { host, get, source, feedback } = view;
    if (action === "skip") get("skipPractice").onclick();
    if (action === "seek") source.receive({ op: "seeking" });
    if (action === "stop") get("end").onclick();
    if (action === "voice") {
      host.receive(feedback);
      say(view, "yes, save my review", "once");
      ordinaryReply(host);
    }
    host.receive(feedback);
    assert.equal(get("guided").hidden, true);
    assert.equal(get("guidedAttempt").value, "");
    get("savePractice").onclick();
    assert.ok(!host.log.some((m) => m.op === "guided" && m.action === "save"));
  }
});

test("a new topic is an explicit choice and does not start inference", () => {
  const point = { id: "p", question: "How?", location: "Intro" };
  assert.equal(panel(null, { return_point: point }).get("guidedPractice").hidden, true);
  const { get, host } = panel(null, { guidedPractice: true, return_point: point });
  get("guidedPractice").onclick();
  const preview = (key, options) => host.receive({
    op: "guided", key, stage: "preview", options, commandId: host.log.at(-1).commandId,
  });
  preview("empty", []);
  assert.equal(get("guidedLink").hidden, false);
  get("linkTopic").onclick();
  assert.equal(host.log.at(-1).action, "preview");
  get("guidedTopic").value = "Rates";
  get("linkTopic").onclick();
  assert.equal(host.log.at(-1).action, "link");
  assert.equal(host.log.at(-1).key, "empty");
  preview("linked", [{ Topic: "Rates" }]);
  assert.equal(get("guidedLink").hidden, true);
  assert.equal(get("guidedPreview").hidden, false);
  assert.ok(!host.log.some((msg) => msg.op === "guided" && msg.action === "start"));
});

test("last-session topics are local, and seek, late packets and stop cannot restore future hints", () => {
  const topic = { location: "0:00:20", speaker: "course captions", summary: "Speed — 6 m/s" };
  const { get, source, host } = panel("main", {
    topics: [topic], saved: 20, return_point: {
      id: "p", question: "Why divide?", location: "0:00:19", status: "open",
      at: 19, assistant: "The speed was 6 m/s.",
    },
  });
  assert.equal(get("lessonTopics").open, true);
  assert.match(get("topicDetails").textContent, /course captions/);
  get("question").value = "Where were we?";
  get("ask").onclick();
  ordinaryReply(host);
  assert.equal(host.log.at(-1).op, "recap");
  assert.match(get("answer").textContent, /Why divide/);
  assert.match(get("answer").textContent, /Speed/);
  assert.match(get("pointAnswer").textContent, /6 m/);
  source.receive({ op: "seeking" });
  assert.equal(get("lessonTopics").hidden, true);
  host.receive({ op: "topics", topics: [topic], epoch: 0 });
  assert.equal(get("topicDetails").textContent, "");
  source.receive({ op: "sample", epoch: 1, at: 9, rate: 1 });
  assert.equal(get("pointAnswer").textContent, "");
  assert.equal(get("revisit").hidden, false);
  host.receive({ op: "topics", topics: [topic], epoch: 0 });
  assert.equal(get("topicDetails").textContent, "");
  host.receive({ op: "topics", topics: [{ ...topic, location: "0:00:08", summary: "Mass" }], epoch: 1 });
  assert.match(get("topicDetails").textContent, /Mass/);
  source.receive({ op: "sample", epoch: 2, at: 20, rate: 1 });
  assert.match(get("pointAnswer").textContent, /6 m/);
  get("end").onclick();
  assert.equal(get("topicDetails").textContent, "");
  assert.equal(get("lessonTopics").hidden, true);
});

test("revised article history cannot speak or display a stale explanation in the recap", () => {
  const { get, host } = panel(null, { revised: true, return_point: {
    id: "p", location: "Old heading", question: "Stale question?", assistant: "Stale answer", revised: true,
  } }, { kind: "article" });
  assert.equal(get("pointAnswer").textContent, "");
  get("question").value = "Where were we?";
  get("ask").onclick();
  ordinaryReply(host);
  assert.doesNotMatch(get("answer").textContent, /Stale/);
});

function quickSession() {
  const view = panel("main", {
    quickPractice: true, guidedPractice: true, return_point: {
      id: "p1", location: "0:00:27", question: "Why multiply?", status: "open",
    },
  });
  const start = arm(view);
  const { get, host } = view;
  get("mode").value = "collaborate";
  get("evidence").value = "current";
  start()("Could you quiz me on that?");
  const request = host.log.at(-1);
  assert.equal(request.op, "guided");
  assert.equal(request.action, "quick");
  assert.equal(request.point, "p1");
  assert.equal(request.mode, "collaborate");
  assert.equal(request.image, undefined);
  const deliver = () => host.receive({
    op: "answer", id: request.request, text: "What is the speed?",
    guided: { quick: true, stage: "exercise", key: "session-key" },
  });
  return { ...view, start, deliver };
}

test("a spoken exercise, answer and return use one ungraded detour", () => {
  const { host, start, get, source, deliver } = quickSession();
  deliver();
  assert.match(get("guidedStatus").textContent, /My answer is/);
  const answer = "4.5 m/s, because 9 divided by 2 is 4.5.";
  start()("My answer is: " + answer);
  const sent = host.log.at(-1);
  assert.equal(sent.key, "session-key");
  assert.equal(sent.action, "check");
  assert.equal(sent.answer, answer);
  start()("My answer is: duplicate");
  assert.equal(host.log.at(-1), sent);
  host.receive({ op: "answer", id: sent.request, text: "Correct units.",
    guided: { quick: true, stage: "feedback", key: sent.key, receipt: null } });
  assert.equal(get("guidedFeedback").hidden, true);
  assert.match(get("guidedStatus").textContent, /Back to the lesson/);
  get("savePractice").onclick();
  assert.equal(host.log.some(e => e.action === "save" || e.action === "link"), false);
  assert.equal(source.log.some(e => e.op === "evidence"), false);
  assert.equal(host.log.some(e => e.op === "coordinate"), false);
  start()("Back to the lesson.");
  ordinaryReply(host);
  assert.equal(host.log.at(-1).op, "return");
  assert.equal(get("guided").hidden, true);
  assert.equal(get("guidedAttempt").value, "");
});

test("reviewed speech keeps its exercise and the corrected answer", () => {
  const { start, get, host, deliver } = quickSession();
  deliver();
  get("reviewSpeech").checked = true;
  start()("My answer is 45");
  assert.equal(host.log.some(e => e.action === "check"), false);
  get("heardText").value = "My answer is 4.5 metres per second.";
  get("submitHeard").onclick();
  assert.equal(host.log.at(-1).answer, "4.5 metres per second.");
  assert.equal(host.log.at(-1).key, "session-key");
});

test("a pause after the lead-in preserves decimal answers and long corrections", () => {
  for (const reasoning of [".5 metres per second.", "A step. ".repeat(260) + "I meant to divide."]) {
    const { get, host, deliver } = quickSession();
    deliver();
    get("question").value = "My answer is. " + reasoning;
    get("ask").onclick();
    assert.equal(host.log.at(-1).answer, reasoning);
  }
});

test("an overlong attempt stays editable and sends no partial draft", () => {
  const { get, host, deliver } = quickSession();
  deliver();
  const draft = "x".repeat(12001);
  get("guidedAttempt").value = draft;
  get("checkPractice").onclick();
  assert.equal(get("guidedAttempt").value, draft);
  assert.match(get("guidedStatus").textContent, /Nothing sent/);
  assert.equal(host.log.some(e => e.action === "check"), false);
});

test("speech that predates an exercise cannot be submitted as its answer", () => {
  const { start, deliver, host } = quickSession();
  const voice = start();
  deliver();
  voice("My answer is 9.");
  assert.equal(host.log.some(e => e.action === "check" || e.op === "coordinate"), false);
});

test("quiz me on this part needs no pin, and closing retires the exercise", () => {
  const view = panel("main", { quickPractice: true });
  const { get, host } = view;
  assert.equal(get("quickHere").hidden, false);
  const start = arm(view);
  start()("Quiz me on this part.");
  const request = host.log.at(-1);
  assert.equal(request.action, "quick");
  assert.equal(request.point, null);
  start()("Skip this exercise");
  host.receive({ op: "answer", id: request.request, text: "Late problem",
    guided: { stage: "exercise", key: "late", quick: true } });
  assert.equal(get("guided").hidden, true);
  assert.doesNotMatch(get("answer").textContent, /Late problem/);
});
