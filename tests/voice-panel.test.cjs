const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function panel(planModel = null, capabilities = {}, { kind = "video", invite } = {}) {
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
      disconnect() {},
      onDisconnect: { addListener() {} },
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
      document: {
        getElementById: get,
        querySelectorAll: () => [],
        createElement: () => ({}),
      },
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
  get("follow").onclick();
  host.receive({
    op: "ready",
    planModel,
    ...capabilities,
    session: "active",
    bookmarks: [],
    questions: [],
  });
  return { host, source, get, timers, command };
}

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
  host.receive({ op: "context", text: "Lecture" });
  host.receive({ op: "token", text: "First. " });
  const before = host.log.length;
  host.receive({ op: "mic", key: "onset", mode: "conversation" });
  host.receive({ op: "mic", key: "voice", mode: "conversation", text: "Side question, what is a key?" });
  const side = host.log.at(-1);
  host.receive({ op: "interpreted", id: side.id });
  host.receive({ op: "task", kind: "side", text: "A short answer.", done: true });
  host.receive({ op: "token", text: "Second." });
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

test("the audio panel shares the selected voice and transcriber with the host", () => {
  const { host, get } = panel("model");
  host.receive({
    op: "audio_options",
    input: { options: ["USB"], selected: "USB" },
    output: { options: ["Phones"], selected: "Phones" },
    channel: "1",
    voice: "Heart (US)", voices: ["Heart (US)", "Emma (UK)"],
    recognizer: "Automatic", recognizers: ["Automatic", "Whisper"],
  });
  assert.equal(get("speechVoice").items.length, 2);
  assert.equal(get("recognizer").value, "Automatic");
  get("speechVoice").value = "Emma (UK)";
  get("testAudio").onclick();
  assert.equal(host.log.at(-1).op, "save_audio");
  assert.equal(host.log.at(-1).voice, "Emma (UK)");
  assert.equal(host.log.at(-1).recognizer, "Automatic");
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
  host.receive({ op: "mic", key: "voice", mode: "chat", text: "Repeat the last sentence." });
  assert.equal(host.log.at(-1).op, "playback");
  assert.equal(host.log.at(-1).text, "Repeat the last sentence.");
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
  const request = source.log.at(-1).request;
  assert.equal(get("evidence").value, "text");
  source.receive({ op: "evidence", epoch: 0, request, image: "image" });
  assert.equal(host.log.at(-1).useFrame, true);
  host.receive({ op: "answer", text: "Red." });
  get("question").value = "Explain.";
  get("ask").onclick();
  assert.equal(source.log.at(-1).textOnly, true);
});

test("follow-up state is visible and the source shortcut disarms the mic", () => {
  const { host, get, command } = panel();
  get("listening").value = "conversation";
  get("listening").onchange();
  assert.equal(host.log.at(-1).mode, "conversation");
  host.receive({ op: "mic", key: "ready", text: "follow", mode: "conversation" });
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
  host.receive({
    op: "mic",
    key: "voice",
    mode: "wake",
    text: "Why back propane?",
  });
  assert.equal(get("heardText").value, "Why back propane?");
  assert.equal(get("review").hidden, false);
  assert.match(get("heardAt").textContent, /00:00:27/);
  assert.equal(host.log.at(-1).mode, "off");
  assert.ok(!host.log.some((m) => m.op === "ask"));
  host.receive({ op: "mic", key: "voice", mode: "wake", text: "late" });
  assert.equal(get("heardText").value, "Why back propane?");
  get("heardText").value = "Why backpropagation?";
  get("submitHeard").onclick();
  get("submitHeard").onclick();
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
    host.receive({ op: "mic", key: "voice", mode: "off", text: "Misheard" });
    if (action === "interrupt") get("cancel").onclick();
    if (action === "discard") get("discardHeard").onclick();
    if (action === "seek") source.receive({ op: "seeking" });
    if (action === "play") source.receive({ ...sample, playing: true });
    get("submitHeard").onclick();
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
  host.receive({ op: "mic", key: "onset", mode: "chat" });
  source.receive({ op: "sample", epoch: 0, at: 0, heading: "Second" });
  host.receive({ op: "mic", key: "voice", mode: "chat", text: "Which one?" });
  assert.equal(get("review").hidden, true);
  assert.ok(!host.log.some((m) => m.op === "ask"));
});

test("automatic hearing is temporary and stop listening stays immediate during review mode", () => {
  const { host, get, timers } = panel();
  host.receive({ op: "mic", key: "voice", mode: "chat", text: "How so?" });
  assert.match(get("heard").textContent, /How so/);
  for (const expire of timers.values()) expire();
  assert.equal(get("heard").textContent, "");
  get("reviewSpeech").checked = true;
  host.receive({
    op: "mic",
    key: "voice",
    mode: "chat",
    text: "Stop listening.",
  });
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
  const { host, source } = panel();
  const say = (text) =>
    host.receive({ op: "mic", key: "voice", mode: "wake", text });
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
  host.receive({
    op: "mic",
    key: "voice",
    mode: "wake",
    text: "Where were we?",
  });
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
  get("listening").value = "chat";
  get("listening").onchange();
  assert.equal(host.log.at(-1).mode, "chat");
  host.receive({ op: "mic", key: "onset", mode: "chat" });
  assert.equal(source.log.at(-1).action, "pause");
  get("question").value = "A draft bookmark";
  host.receive({
    op: "mic",
    key: "voice",
    mode: "chat",
    text: "Why did he do that?",
  });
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
  for (const text of ["Microphone off", "Stop listening.", "Jarvis, microphone off!", "Please, stop listening."]) {
    for (const input of ["typed", "spoken", "review"]) {
      const { host, source, get } = panel(null, { coordination: true });
      get("reviewSpeech").checked = input === "review";
      const start = host.log.length;
      if (input === "typed") {
        get("question").value = text;
        get("ask").onclick();
      } else {
        host.receive({ op: "mic", key: "onset", mode: "chat" });
        host.receive({ op: "mic", key: "voice", mode: "chat", text });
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
    host.receive({ op: "mic", key: "onset", mode: "chat" });
    host.receive({ op: "mic", key: "voice", mode: "chat", text: "Yes" });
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
    assert.equal(host.log.at(-1).question, "Yes");
  }
});

test("local review decisions skip frame selection and lesson evidence", () => {
  for (const text of ["Cancel", "No, thanks", "Yes", "Yes, please!"]) {
    for (const input of ["typed", "voice", "reviewed"]) {
      const { host, source, get } = panel(null, { coordination: true });
      get("evidence").value = "previous";
      if (input === "typed") {
        get("question").value = text;
        get("ask").onclick();
      } else {
        get("reviewSpeech").checked = input === "reviewed";
        host.receive({ op: "mic", key: "onset", mode: "chat" });
        host.receive({ op: "mic", key: "voice", mode: "chat", text });
        if (input === "reviewed") get("submitHeard").onclick();
      }
      const turn = host.log.at(-1);
      host.receive({ op: "ordinary", id: turn.id, review: 17 });
      const ask = host.log.at(-1);
      assert.equal(ask.op, "ask");
      assert.equal(ask.review, 17);
      assert.equal(ask.question, text);
      assert.ok(!("image" in ask || "passage" in ask));
      assert.ok(!source.log.some((m) => m.op === "evidence"));
      host.receive({ op: "answer", instant: true, preference: true, text: "Done." });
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
  host.receive({ op: "ordinary", id: host.log.at(-1).id, review: 3 });
  assert.equal(host.log.at(-1).op, "dismiss_review");
  get("evidence").value = "previous";
  get("ask").onclick();
  host.receive({ op: "ordinary", id: host.log.at(-1).id });
  source.receive({ op: "evidence", epoch: 0, request: source.log.at(-1).request });
  assert.equal(host.log.at(-1).op, "dismiss_review");
  assert.ok(!host.log.some((m) => m.op === "ask"));
});

test("a superseded decision or empty voice draft cannot submit a late Yes", () => {
  const { host, get } = panel(null, { coordination: true });
  get("question").value = "Yes";
  get("ask").onclick();
  const first = host.log.at(-1);
  get("question").value = "Cancel";
  get("ask").onclick();
  const next = host.log.at(-1);
  host.receive({ op: "ordinary", id: first.id, review: 3 });
  assert.ok(!host.log.some((m) => m.op === "ask"));
  host.receive({ op: "ordinary", id: next.id, review: 3 });
  assert.equal(host.log.at(-1).question, "Cancel");
  get("reviewSpeech").checked = true;
  host.receive({ op: "mic", key: "voice", mode: "chat", text: "Yes" });
  get("heardText").value = " ";
  get("submitHeard").onclick();
  assert.equal(host.log.at(-1).op, "dismiss_review");
});
