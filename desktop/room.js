"use strict";

const $ = (id) => document.getElementById(id);
const all = (selector) => document.querySelectorAll(selector);
const { perform } = window.room;
const pages = {
  home: "Study room",
  lessons: "My lessons",
  usage: "Usage",
  course: "Study Along",
  settings: "Settings",
};
let page = "home",
  mode = "Discuss",
  host,
  state = {},
  ready = false;
let timer,
  pending,
  typedReview,
  dictationId,
  sequence = 0,
  lastDraft,
  usage,
  currentAnswer;

function make(tag, className = "", text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}
function glyph(name) {
  const icon = make("span", "glyph");
  icon.style.setProperty("--icon", 'url("icon/' + name + '.svg")');
  icon.setAttribute("aria-hidden", "true");
  return icon;
}
for (const el of all("[data-icon]")) el.prepend(glyph(el.dataset.icon));
function notice(text, permanent = false) {
  clearTimeout(timer);
  $("status").hidden = !text;
  $("status").textContent = text;
  if (!permanent) timer = setTimeout(() => ($("status").hidden = true), 6000);
}
function menu(show) {
  $("actionList").hidden = !show;
  $("actions").setAttribute("aria-expanded", String(show));
}
function visit(name) {
  if (name !== "home") closeTools();
  menu(false);
  document.body.classList.remove("panel");
  if (page === "lessons" && name !== page) forgetLessons();
  page = name;
  $("pageTitle").textContent = pages[name];
  for (const section of all(".page")) section.hidden = section.id !== name;
  for (const button of all("button[data-page]")) {
    if (button.dataset.page === name) button.setAttribute("aria-current", "page");
    else button.removeAttribute("aria-current");
  }
  if (name === "lessons") library();
  if (name === "home") {
    fit();
    acknowledgeVisible();
  }
}
function search() {
  visit("lessons");
  $("query").focus();
}
function newSession() {
  if ($("welcome").hidden || $("question").value || state.draft || state.mode !== "off" || state.work) {
    $("fresh").showModal();
  } else {
    perform("pause");
  }
}
function reset() {
  for (const dialog of all("dialog[open]")) dialog.close();
  $("taskPreview").textContent = "";
  $("reconciliation").textContent = "";
  $("reconciliation").hidden = true;
  forgetLessons();
  clearMessages();
  for (const id of ["question", "draft", "query"]) $(id).value = "";
  $("kind").value = "note";
  category = "task";
  pending = null;
  typedReview = null;
  dictationId = null;
  lastDraft = null;
  notice("");
  selectMode("Discuss");
}
function selectMode(name) {
  visit("home");
  mode = name;
  $("modeBar").hidden = mode === "Discuss";
  $("kind").hidden = mode !== "Save";
  $("modeTitle").textContent = mode === "Save" ? "Save to vault" : "Find in vault";
  updateComposer();
  $("question").focus();
}
function updateComposer() {
  const discuss = mode === "Discuss";
  $("question").placeholder = {
    Discuss: host && !host.model ? "Try “What can you do?”" : "Ask Athena anything…",
    Save: "Write something to remember…",
    Find: "Search your vault…",
  }[mode];
  $("quickVoice").hidden = !discuss && !state.dictating;
  const blocked = state.private || state.memoryPaused;
  $("related").disabled = !!blocked;
  $("include").disabled = !!blocked;
  $("include").replaceChildren(
    glyph("notebook"),
    state.related ? "Remove related notes" : "Include related notes",
  );
  $("withNotes").hidden = !discuss || !state.related;
  $("model").hidden = !discuss;
  $("dictate").disabled = !ready || !!pending || !!state.dictating;
  $("send").disabled = !ready || !!pending || !!state.dictating || !$("question").value.trim();
  $("send").title = mode === "Discuss" ? "Send (Enter)" : mode + " (Enter)";
  $("disclosure").textContent = !host
    ? ""
    : !discuss && !state.draft
      ? host.cloud
        ? "Typed text stays local. Voice discussion uses ChatGPT."
        : "Local vault only"
      : !host.model
        ? "No tutor model · You can save topics and preview lessons."
        : !host.cloud
          ? "Local session"
          : state.related
            ? "ChatGPT receives your question, context and related notes."
            : "ChatGPT receives your question and recent context.";
}
function fit() {
  const field = $("question");
  if (!field.offsetWidth) return;
  field.style.height = "auto";
  field.style.height = field.scrollHeight + "px";
  updateComposer();
}
function submit() {
  if ($("send").disabled || state.draft) return;
  pending = { id: ++sequence, text: $("question").value, mode, kind: $("kind").value, reviewId: typedReview };
  perform("send", pending);
  updateComposer();
}
function setMic() {
  if (!ready) return;
  visit("home");
  perform("microphone", {
    mode: state.mode === "off" && !state.dictating ? $("voiceMode").value : "off",
  });
}

const starters = [
  [
    "Space",
    [
      "Why does gravity slow down time?",
      "How do we know how old a star is?",
      "What would a sunset on Mars look like?",
      "Why can we see the Moon in daylight?",
    ],
  ],
  [
    "Neuroscience",
    [
      "How does a thought become a memory?",
      "Why do we dream when we sleep?",
      "How does the brain recognise a face?",
      "Why is it so hard to break a habit?",
    ],
  ],
  [
    "Music",
    [
      "Why does music give us chills?",
      "Why do some chords sound sad?",
      "What makes a rhythm feel like swing?",
      "How does a record player make sound?",
    ],
  ],
];
let round = 0;
function shuffle() {
  $("topics").replaceChildren();
  for (const [title, questions] of starters) {
    const prompt = questions[round % questions.length];
    const button = make("button", "topic");
    button.append(
      make("span", "topicArt"),
      make("strong", "", title),
      make("p", "", prompt),
      glyph("arrow-up-right"),
    );
    button.onclick = () => {
      if (host && !host.model) $("kind").value = "task";
      selectMode(host && !host.model ? "Save" : "Discuss");
      const field = $("question");
      typedReview = null;
      field.setRangeText(prompt, field.selectionStart, field.selectionEnd, "end");
      fit();
    };
    $("topics").append(button);
  }
  round++;
}

function clearMessages() {
  currentAnswer = null;
  $("messages").replaceChildren();
  $("timelineItems").replaceChildren();
  $("timeline").hidden = $("waiting").hidden = true;
  $("welcome").hidden = false;
}
function message({ event, text, clear, native }) {
  if (clear) clearMessages();
  if (!text) return;
  const question = event === "question";
  const scroll = $("scroll");
  const follow = question || clear || scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop < 80;
  $("welcome").hidden = true;
  $("waiting").hidden = !question;
  const log = $("messages");
  if (question || !currentAnswer) {
    const entry = make("article", question ? "message user" : "message assistant");
    const content = make("p");
    log.append(entry);
    if (question) {
      currentAnswer = null;
      content.textContent = text;
      const jump = make("button", "", text.slice(0, 80));
      jump.onclick = () => {
        visit("home");
        entry.scrollIntoView({ block: "start" });
      };
      $("timeline").hidden = false;
      $("timelineItems").prepend(jump);
      if ($("timelineItems").childElementCount > 5) $("timelineItems").lastChild.remove();
    } else {
      const by = make("div", "who");
      const mark = make("img");
      mark.src = "mark.svg";
      mark.alt = "";
      by.append(mark, "Athena");
      entry.append(by);
      currentAnswer = content;
    }
    entry.append(content);
    while (log.childElementCount > 100) log.firstChild.remove();
  }
  if (!question) {
    if (native) {
      const excerpt = make("span", "nativeReply", text);
      currentAnswer.append(excerpt);
    } else currentAnswer.append(text);
  }
  if (follow) scroll.scrollTop = scroll.scrollHeight;
  acknowledgeVisible();
}

// A spoken approval is valid only after the learner could see the proposal.
let checking = false,
  shownAnswer,
  hiddenAnswer;
function answerVisible() {
  if (
    !currentAnswer ||
    page !== "home" ||
    document.hidden ||
    !document.hasFocus() ||
    document.querySelector("dialog[open]") ||
    document.body.classList.contains("panel")
  )
    return false;
  const text = currentAnswer.getBoundingClientRect();
  const viewport = $("scroll").getBoundingClientRect();
  return text.height && text.bottom > viewport.top && text.bottom <= viewport.bottom + 1;
}
function acknowledgeVisible() {
  // The host may still be processing "shown" when a panel covers the answer.
  const answerId = state.reviewId || state.display;
  if (
    state.displayKind === "answer" &&
    answerId &&
    hiddenAnswer !== answerId &&
    (state.reviewId || shownAnswer === answerId) &&
    !answerVisible()
  ) {
    hiddenAnswer = answerId;
    perform("answerHidden", { id: answerId });
  }
  if (!state.display) return;
  if (state.displayKind === "native") {
    const id = state.display;
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        if (
          id === state.display &&
          state.displayKind === "native" &&
          id === state.taskReview?.id &&
          $("taskReview").matches(":modal") &&
          $("taskReview").contains(document.activeElement) &&
          document.hasFocus() &&
          !document.hidden
        )
          perform("shown", { id, kind: "native" });
      }),
    );
    return;
  }
  if (checking || state.displayKind !== "answer" || !currentAnswer) return;
  checking = true;
  const id = state.display;
  requestAnimationFrame(() =>
    requestAnimationFrame(() => {
      checking = false;
      if (id !== state.display || state.displayKind !== "answer") return acknowledgeVisible();
      if (!answerVisible() || hiddenAnswer === id) return;
      shownAnswer = id;
      perform("shown", { id, kind: "answer" });
    }),
  );
}
window.addEventListener("focus", acknowledgeVisible);
document.addEventListener("visibilitychange", acknowledgeVisible);
const surfaces = new MutationObserver(acknowledgeVisible);
for (const el of [document.body, $("home"), ...all("dialog")])
  surfaces.observe(el, { attributeFilter: ["class", "open", "hidden"] });
new ResizeObserver(acknowledgeVisible).observe($("scroll"));
$("scroll").onscroll = acknowledgeVisible;
window.onresize = () => {
  fit();
  acknowledgeVisible();
};

const lessonHistory = setupLessonHistory();
let category = "task",
  debounce,
  libraryRequest;
function forgetLessons() {
  clearTimeout(debounce);
  libraryRequest = null;
  lessonHistory.dismiss();
  $("subjects").replaceChildren();
  perform("forgetPreview");
}
function library() {
  forgetLessons();
  if (!ready || page !== "lessons") return;
  for (const button of all("[data-kind]"))
    button.setAttribute("aria-pressed", String(button.dataset.kind === category));
  libraryRequest = ++sequence;
  perform("library", { query: $("query").value, kind: category, request: libraryRequest });
}
function subjects(packet) {
  if (page !== "lessons" || packet.request !== libraryRequest) return;
  const list = $("subjects");
  list.replaceChildren();
  if (!packet.items.length) {
    list.append(
      make(
        "p",
        "empty",
        $("query").value
          ? "No matching subjects. Try a different search."
          : "Nothing here yet. Use Save a note to add your first subject.",
      ),
    );
    return;
  }
  const group = make("div", "group");
  for (const item of packet.items) {
    const row = make("button", "setting");
    const title = make("span", "", item.title);
    const date = new Date(item.until || item.date);
    const label = isNaN(date) ? "" : date.toLocaleDateString(undefined, { dateStyle: "medium" });
    const details = [item.until ? "Due " + label : label, item.suffix].filter(Boolean).join(" · ");
    title.append(make("small", "", details));
    row.append(glyph("book-open"), title, glyph("chevron-right"));
    row.onclick = () => lessonHistory.open(item.id);
    group.append(row);
  }
  list.append(group);
}
$("query").oninput = () => {
  forgetLessons();
  debounce = setTimeout(library, 200);
};
const number = (n) => (Number.isFinite(n) ? n.toLocaleString("en-US") : "—");
function renderUsage(packet) {
  usage = packet;
  const calls = packet?.calls || [];
  const count = (key) => {
    const reported = calls.map((call) => call[key]).filter(Number.isFinite);
    return {
      total: !packet || (calls.length && !reported.length) ? null : reported.reduce((a, b) => a + b, 0),
      partial: reported.length < calls.length,
      reported: reported.length,
    };
  };
  const input = count("input_tokens"),
    output = count("output_tokens"),
    cached = count("cached_tokens");
  const total = input.total === null && output.total === null ? null : input.total + output.total;
  const windows = Object.entries(packet?.last_quota || {}).map(([name, value]) => {
    const minutes = value.minutes;
    const period = !minutes
      ? name
      : minutes % 1440 === 0
        ? minutes / 1440 + "d"
        : minutes % 60 === 0
          ? minutes / 60 + "h"
          : minutes + " min";
    return period + " · " + value.used_percent + "% used";
  });
  const partial = input.partial || output.partial;
  $("tokens").textContent = number(total) + (total !== null && partial ? "+" : "");
  for (const [id, counter] of Object.entries({ input, output, cached })) {
    $(id).textContent = number(counter.total) + (counter.total !== null && counter.partial ? "+" : "");
  }
  $("split").firstElementChild.style.width = (total ? (100 * input.total) / total : 0) + "%";
  $("split").lastElementChild.style.width = (total ? (100 * output.total) / total : 0) + "%";
  $("limits").textContent = !packet
    ? "No ChatGPT plan connected"
    : [calls.length + " of " + packet.session_limit + " requests", windows[0]]
        .filter(Boolean)
        .join("  ·  ");
  $("usageHelp").textContent = packet
    ? "ChatGPT calls from this desktop session. Input includes cached tokens. A plus sign marks a partial count."
    : "This session is local. Live token counters are available for ChatGPT plan requests.";
  $("quota").textContent = !packet
    ? ""
    : windows.length
      ? "Last reported plan quota · " + windows.join("   /   ")
      : "No plan quota reported yet. The session request limit is separate.";
  $("totals").replaceChildren();
  for (const [key, label] of [
    ["input_tokens", "Input"],
    ["output_tokens", "Output"],
    ["cached_tokens", "Cached input"],
    ["reasoning_tokens", "Reasoning"],
  ]) {
    const value = count(key);
    const item = make("div", "", label);
    item.append(make("strong", "", number(value.total)));
    if (value.partial) item.append(make("small", "", value.reported + "/" + calls.length + " reported"));
    $("totals").append(item);
  }
  $("copyUsage").disabled = !packet;
  $("usageNative").hidden = !packet;
  const list = $("requests");
  list.replaceChildren();
  if (!calls.length) {
    list.append(make("p", "empty", "No model requests yet."));
    return;
  }
  const table = make("table");
  const head = table.createTHead().insertRow();
  for (const title of ["Model / branch", "Input", "Cached", "Output", "Reasoning", "Time"])
    head.append(make("th", "", title));
  const body = table.createTBody();
  for (const call of calls.toReversed()) {
    const row = body.insertRow();
    const model = row.insertCell();
    model.append(call.model, make("small", "", call.branch));
    for (const key of ["input_tokens", "cached_tokens", "output_tokens", "reasoning_tokens"])
      row.insertCell().textContent = number(call[key]);
    row.insertCell().textContent = call.running ? "Running" : number(call.elapsed_ms) + " ms";
  }
  list.append(table);
}
$("copyUsage").onclick = async () => {
  if (!usage) return;
  try {
    await navigator.clipboard.writeText(JSON.stringify(usage, null, 2));
    notice("Usage counters copied");
  } catch {
    notice("Couldn’t copy counters. Select the table to copy it manually.");
  }
};

function renderTaskReview(task) {
  const dialog = $("taskReview");
  if (!task) {
    if (dialog.open) dialog.close();
    $("taskPreview").textContent = "";
    return;
  }
  if (task.id !== state.taskReview?.id) {
    $("taskPreview").textContent = task.text;
    $("taskPreview").scrollTop = 0;
    const id = task.id;
    for (const button of dialog.querySelectorAll("[data-decision]")) {
      button.onclick = () => perform("taskDecision", { id, choice: button.dataset.decision });
    }
    if (!dialog.open) dialog.showModal();
    dialog.querySelector("[autofocus]").focus();
  }
}

function showMicName(name) {
  const label = $("micName");
  label.textContent = label.title = name || "";
  label.hidden = !name;
}

function renderState(packet) {
  const prior = state;
  renderTaskReview(packet.taskReview);
  state = packet;
  $("reconciliation").hidden = !packet.reconciliation;
  $("reconciliation").textContent = packet.reconciliation || "";
  $("taskReview").querySelector('[data-decision="yes"]').disabled = !!packet.display;
  lessonHistory.status(packet);
  if (packet.wakePhrase && packet.wakePhrase !== prior.wakePhrase) {
    const phrase = packet.wakePhrase;
    $("wakeCurrent").textContent = (host?.practice ? "This practice session only · " : "Current · ") + phrase;
    $("wakePhrase").value = phrase;
    $("voiceMode").querySelector('[value="wake"]').textContent = phrase;
    $("voiceMode").querySelector('[value="conversation"]').textContent = phrase + " + follow-ups";
    if (prior.wakePhrase || phrase !== "Hey Jarvis") $("voiceMode").value = "wake";
  }
  const listening = packet.mode !== "off" || !!packet.dictating;
  if (packet.mode !== "off") $("voiceMode").value = packet.mode;
  $("orb").setAttribute("aria-pressed", String(listening));
  $("orb").setAttribute("aria-label", listening ? "Stop listening" : "Start listening");
  $("orb").style.setProperty("--halo", Math.min(20, packet.level / 4) + "px");
  $("quickVoice").classList.toggle("active", listening);
  $("quickVoice").title = listening ? "Stop microphone" : "Start listening";
  $("quickVoice").setAttribute("aria-label", $("quickVoice").title);
  $("micStatus").textContent = packet.mic;
  showMicName(listening ? packet.micName : "");
  $("speak").checked = packet.read;
  $("review").checked = packet.review;
  $("related").checked = packet.related;
  $("connection").textContent = packet.private
    ? "Private session"
    : packet.memoryPaused
      ? "Memory paused"
      : host?.model
        ? "Connected"
        : "Local tools ready";
  $("playback").hidden = !(packet.playing || packet.canReplay);
  $("playStatus").textContent = packet.playing ? "Reading aloud" : packet.speech || "Replay answer";
  $("work").hidden = !packet.work;
  $("work").querySelector("span").textContent = packet.work;
  $("side").hidden = !packet.side;
  $("side").querySelector("p").textContent = packet.side;
  $("weekly").hidden = !packet.weekly;
  $("weekly").querySelector("span").textContent = packet.weekly;
  $("offer").hidden = !packet.offer;
  $("spoken").hidden = !packet.draft;
  $("composer").hidden = !!packet.draft;
  $("orb").disabled = !!packet.draft && !listening;
  if (packet.draft && lastDraft !== packet.draftId) {
    lastDraft = packet.draftId;
    $("draft").value = packet.draft;
    visit("home");
  }
  if (!packet.draft) {
    lastDraft = null;
    $("draft").value = "";
    if (prior.draft) fit();
  }
  $("stop").hidden = !(packet.busy || packet.playing);
  if (!packet.busy) $("waiting").hidden = true;
  if (packet.status !== prior.status && !packet.busy && !["Ready", "Stopped"].includes(packet.status))
    notice(packet.status);
  updateComposer();
  acknowledgeVisible();
}

function connected(packet) {
  ready = true;
  host = packet;
  document.body.classList.add("connected");
  $("question").maxLength = packet.maxChars;
  $("practice").hidden = !packet.practice;
  document.querySelector("#welcome h3").textContent = packet.model
    ? "Explore a topic"
    : "Save a topic to study";
  $("models").disabled = !!packet.practice;
  $("modelName").textContent =
    packet.model ||
    (packet.practice
      ? "Local Ollama unavailable in this practice session"
      : "Choose a model, then reopen Athena");
  $("model").querySelector("span:not(.glyph)").textContent = packet.model
    ? packet.model.replace(
        /^gpt-([\d.]+)(-luna)?$/,
        (_, version, luna) => "GPT-" + version + (luna ? " Luna" : ""),
      )
    : "Local tools";
  $("memoryHelp").textContent = packet.cloud
    ? "Send related vault excerpts to ChatGPT with discussion questions"
    : "Include related vault excerpts with local discussion questions";
  renderUsage(null);
  updateComposer();
  if (page === "lessons") library();
}
const updateAudio = installAudioSettings();
window.room.onEvent((packet) => {
  updateAudio(packet);
  switch (packet.event) {
    case "models":
      modelSettings.receive(packet);
      break;
    case "ready":
      connected(packet);
      break;
    case "retireNative":
      for (const excerpt of all(".nativeReply")) {
        const content = excerpt.parentElement;
        excerpt.remove();
        if (!content.textContent) {
          content.parentElement.remove();
          if (currentAnswer === content) currentAnswer = null;
        }
      }
      break;
    case "state":
      renderState(packet);
      break;
    case "question":
    case "answer":
      message(packet);
      break;
    case "usage":
      renderUsage(packet);
      break;
    case "reset":
      reset();
      break;
    case "library":
      subjects(packet);
      break;
    case "preview":
    case "lessonClosed":
    case "lessonError":
      lessonHistory.receive(packet);
      break;
    case "dictated": {
      const field = $("question");
      if (!field.value.trim()) typedReview = state.reviewId;
      dictationId = packet.id;
      field.value = [field.value.trim(), packet.text].filter(Boolean).join(" ");
      visit("home");
      field.focus();
      fit();
      break;
    }
    case "submitted":
      if (pending && pending.id === packet.id) {
        if (pending.text === $("question").value && pending.mode === mode) {
          $("question").value = "";
          typedReview = null;
          dictationId = null;
          if (page === "home") selectMode("Discuss");
        }
        pending = null;
        fit();
      }
      break;
    case "error":
      pending = null;
      updateComposer();
      notice(packet.text);
      break;
    case "offline":
      if (window.room.modelsOnly) return modelSettings.offline();
      ready = false;
      reset();
      document.body.classList.remove("connected");
      $("connection").textContent = "Disconnected";
      $("micStatus").textContent = "Disconnected";
      showMicName("");
      for (const control of all("button,textarea,select,input")) control.disabled = true;
      notice("Athena disconnected. Check the launcher for errors, then reopen Start Assistant.", true);
      break;
  }
});

for (const el of all("[data-page]")) el.onclick = () => visit(el.dataset.page);
for (const el of all("[data-mode]")) el.onclick = () => selectMode(el.dataset.mode);
$("dictate").onclick = () => {
  menu(false);
  perform("dictate", { text: $("question").value });
};
$("usageNative").onclick = () => perform("usage");
for (const el of all("[data-kind]"))
  el.onclick = () => {
    category = el.dataset.kind;
    library();
  };
for (const el of all("[data-close]")) el.onclick = () => $(el.dataset.close).close();
for (const el of all("[data-play]"))
  el.onclick = () => perform("playback", { command: el.dataset.play });
for (const name of ["feedback", "weekly"]) {
  for (const el of all("[data-" + name + "]"))
    el.onclick = () => perform(name, { choice: el.dataset[name] });
}
for (const [id, choice] of [
  ["discard", "discard"],
  ["append", "append"],
  ["submitDraft", "send"],
]) {
  $(id).onclick = () => perform("draft", { id: lastDraft, text: $("draft").value, choice });
}
for (const id of ["pause", "privacy", "confirmNew"]) $(id).onclick = () => perform("pause");
for (const name of ["speak", "review"]) $(name).onchange = () => perform(name, { on: $(name).checked });
$("related").onchange = () => perform("notes", { on: $("related").checked });
$("include").onclick = $("withNotes").onclick = () => {
  menu(false);
  if (!state.related && host?.cloud) {
    visit("settings");
    $("related").focus();
  } else perform("notes", { on: !state.related });
};
$("briefing").onclick = () => {
  visit("home");
  perform("briefing");
};
$("cancelWork").onclick = () => perform("background", { choice: "cancel_work" });
$("backAnswer").onclick = () => perform("background", { choice: "continue" });
$("dismissSide").onclick = () => perform("dismissSide");
$("models").onclick = () => modelSettings.open();
$("model").onclick = () => (ready && !host.practice ? modelSettings.open() : visit("settings"));
$("stop").onclick = () => perform("interrupt");
$("quickVoice").onclick = $("orb").onclick = setMic;
function saveWake(phrase) {
  $("wakePhrase").value = phrase;
  if (state.wakePhrase === phrase) $("voiceMode").value = "wake";
  perform("wakePhrase", { phrase });
}
$("saveWake").onclick = () => saveWake($("wakePhrase").value);
$("useAthena").onclick = () => saveWake("Athena");
$("useJarvis").onclick = () => saveWake("Hey Jarvis");
$("wakePhrase").onkeydown = (event) => {
  if (event.key === "Enter" && !event.isComposing) $("saveWake").click();
};
$("voiceMode").onchange = () => {
  if (state.mode !== "off") perform("microphone", { mode: $("voiceMode").value });
};
$("shuffle").onclick = shuffle;
$("searchTop").onclick = search;
$("collapse").onclick = () => document.body.classList.toggle("folded");
$("tools").onclick = () => {
  document.body.classList.toggle("panel");
  acknowledgeVisible();
};
$("actions").onclick = () => menu($("actionList").hidden);
$("new").onclick = newSession;
$("send").onclick = submit;
// Capture the receipt at the start of a reply. Only clearing the field or
// explicitly replacing all its words starts another reply. Undo can restore
// text from an older display, so it never supplies a fresh receipt.
const question = $("question");
let newReply = false;
question.onbeforeinput = ({ inputType }) => {
  const { value, selectionStart, selectionEnd } = question;
  newReply =
    !value.trim() ||
    ((inputType === "insertText" || inputType === "insertFromPaste") &&
      !value.slice(0, selectionStart).trim() &&
      !value.slice(selectionEnd).trim());
};
question.oninput = ({ inputType }) => {
  const empty = !question.value.trim();
  const history = inputType === "historyUndo" || inputType === "historyRedo";
  if (empty || history) typedReview = null;
  else if (newReply) typedReview = state.reviewId;
  if (dictationId && (empty || (newReply && !history))) {
    perform("discardDictation", { id: dictationId });
    dictationId = null;
  }
  newReply = false;
  fit();
};
question.onkeydown = (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    submit();
  }
};
document.addEventListener("pointerdown", (event) => {
  if (!event.target.closest("#actionList,#actions")) menu(false);
  if (!event.target.closest("#session,#tools")) document.body.classList.remove("panel");
});
document.addEventListener("keydown", (event) => {
  if (window.room.modelsOnly) {
    if (event.key === "Escape") window.close();
    return;
  }
  if (event.key === "Escape") {
    event.preventDefault();
    perform("pause");
  } else if (event.ctrlKey && event.shiftKey && event.code === "KeyM") {
    perform("microphone", { mode: "off" });
  } else if (event.ctrlKey && !document.querySelector("dialog[open]")) {
    if (event.code === "KeyK") search();
    else if (event.code === "KeyN") newSession();
  }
});
installTools();
shuffle();
fit();
perform("ready");
if (window.room.modelsOnly) modelSettings.open();
