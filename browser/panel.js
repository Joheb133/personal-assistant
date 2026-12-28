const $ = (id) => document.getElementById(id);
const show = (text) => {
  $("status").textContent = text;
};
const clock = (seconds) =>
  [
    Math.floor(seconds / 3600),
    Math.floor(seconds / 60) % 60,
    Math.floor(seconds) % 60,
  ]
    .map((n) => String(n).padStart(2, "0"))
    .join(":");
const tabId = Number(location.hash.slice(1));
const source = chrome.tabs.connect(tabId, { name: "study" });
let info,
  host,
  session,
  saved,
  playing,
  closed = false,
  busy = false,
  request = 0,
  question = "";
let frameOption = "auto",
  pos = 0,
  epoch = 0;
let transcript = [];
let point = null;
let offer = null;
function renderExperiment(value, expand = true) {
  offer = value;
  $("experimentCard").hidden = !offer;
  $("experimentCard").open = !!offer && expand;
  $("experimentTitle").textContent = offer?.title || "";
  $("experimentWhy").textContent = offer?.why || "";
  $("experimentSteps").textContent = offer?.experiment || "";
  $("experimentSources").textContent =
    offer?.sources.map((s) => s.title + " — " + s.excerpt).join("\n") || "";
}
function experimentAction(action) {
  if (!offer) return show("Find an experiment first.");
  if (action === "develop") {
    cancel();
    busy = true;
    if (info.kind === "video") control("pause");
    $("answer").textContent = "";
    $("experimentCard").open = false;
    show("Developing a draft…");
  }
  post({ op: "experiment_action", id: offer.suggestion_id, action });
}
$("experiment").onclick = () => post({ op: "experiment" });
$("develop").onclick = () => experimentAction("develop");
$("accept").onclick = () => experimentAction("accepted");
$("reject").onclick = () => experimentAction("dismissed");
let priorMode = "follow",
  teaching = false;
function renderDetour(pin, mode) {
  $("detour").hidden = !pin;
  if (pin) {
    priorMode = pin.mode;
    if (pin.available || (!pin.anchor && pin.revision === info.revision))
      $("mode").value = "teach";
    $("detourTitle").textContent = "Teaching detour · " + pin.location;
    $("detourQuestion").textContent = pin.reason || pin.question;
    $("returnLesson").hidden = !pin.available;
  } else if (mode) {
    $("mode").value = mode;
    priorMode = mode;
  }
}
$("mode").onchange = () => {
  dismissReview();
  if ($("mode").value !== "teach") priorMode = $("mode").value;
};
function backToLesson() {
  cancel();
  show("Checking the saved lesson…");
  post({ op: "return" });
}
$("returnLesson").onclick = backToLesson;
$("discard").onclick = () => {
  cancel();
  post({ op: "discard_detour" });
};
function renderPoint(value, expand = false) {
  const changed = point?.id !== value?.id;
  point = value;
  $("point").hidden = !point || (!expand && point.ignored_session === session);
  if (!point) return;
  if (changed || expand) $("point").open = expand;
  const pinned = point.status === "open";
  $("pointTitle").textContent =
    (pinned ? "Open question" : "Revisit this question?") +
    " · " +
    point.location;
  $("pointQuestion").textContent = point.question;
  $("pointAnswer").textContent = point.assistant
    ? "Previous explanation · " + point.assistant
    : "";
  $("pin").hidden = pinned;
  $("practice").hidden = !!point.revised;
  $("revisit").hidden =
    point.revised || (info.kind === "article" && !point.anchor);
  $("revisit").textContent = info.kind === "video" ? "Replay" : "Go to section";
}
function questionAction(action) {
  if (!point) return show("No question to revisit.");
  if (action === "practice") {
    cancel();
    busy = true;
    if (info.kind === "video") control("pause");
    $("answer").textContent = "";
    $("point").open = false;
  }
  post({ op: "question_action", action, id: point.id });
}
function revisit() {
  if (!point || $("revisit").hidden)
    return show("No matching position available.");
  cancel();
  source.postMessage({
    op: "control",
    action: "revisit",
    at: Math.max(0, point.at - 5),
    anchor: point.anchor,
    id: point.id,
  });
}
$("revisit").onclick = revisit;
$("pin").onclick = () => questionAction("open");
for (const action of ["practice", "resolve", "dismiss", "ignore"])
  $(action).onclick = () => questionAction(action);
$("paste").oninput = () => {
  transcript = parseTranscript($("paste").value);
  $("parsed").textContent = transcript.length
    ? transcript.length + " timed passages · session only"
    : "No timed passages found";
};
function post(event) {
  if (!closed && session) {
    try {
      host.postMessage({ ...event, session });
    } catch {
      session = null;
      finish("Local session lost · capture off");
    }
  }
}
function finish(text, action = "stop") {
  if (closed) return;
  post({ op: action });
  if (closed) return;
  closed = true;
  clearTasks();
  globalThis.studyHandoff?.clear();
  confirmedMoment = recordingMoment = null;
  clearHeard();
  clearVocabulary();
  source.disconnect();
  $("signal").textContent = "Capture off";
  for (const name of ["active", "input", "end", "invite"])
    $(name).hidden = true;
  $("answer").textContent = "";
  $("question").value = "";
  question = "";
  saved = null;
  renderPoint(null);
  renderExperiment(null);
  $("pointQuestion").textContent = $("pointAnswer").textContent = "";
  transcript = [];
  $("paste").value = "";
  show(text);
}
function cancel({ replace = false, tasks = false } = {}) {
  pendingInterpret = null;
  clearSide();
  if (tasks) clearTasks();
  confirmedMoment = null;
  request++;
  busy = false;
  post({ op: "cancel", replace, tasks });
}
function dismissReview() {
  // Panel-only actions need to retire the prompt without stopping playback.
  pendingInterpret = null;
  post({ op: "dismiss_review" });
}
function control(action, at, anchor) {
  source.postMessage({ op: "control", action, at, anchor });
}
function listMarks() {
  const marks = saved.bookmarks;
  $("marks").hidden = !marks.length;
  $("bookmarks").replaceChildren(
    ...marks.map((m, i) => new Option(m.location + " · " + m.label, i)),
  );
  if (marks.length) $("bookmarks").selectedIndex = marks.length - 1;
}
function setMic(mode) {
  if (mode === "off") $("micInput").hidden = true;
  $("listening").value = mode;
  $("micState").textContent =
    mode === "off" ? "Microphone off" : "Starting local microphone...";
  post({ op: "mic_mode", mode });
}
$("listening").onchange = () => {
  if ($("listening").value === "off") dismissReview();
  setMic($("listening").value);
};
$("audioSettings").ontoggle = () => {
  if ($("audioSettings").open) post({ op: "audio_options" });
};
function saveAudio(test) {
  post({
    op: "save_audio",
    input: $("inputDevice").value,
    output: $("outputDevice").value,
    channel: $("inputChannel").value,
    pause: $("pauseLength").value,
    voice: $("speechVoice").value,
    recognizer: $("recognizer").value,
    test,
  });
}
$("saveAudio").onclick = () => saveAudio(false);
$("testAudio").onclick = () => saveAudio(true);
function playback(text) {
  if (playing && info.kind === "video") control("pause");
  post({ op: "playback", text });
}
$("speechPause").onclick = () => playback("pause speech");
$("speechResume").onclick = () => playback("resume speech");
$("speechAll").onclick = () => playback("read the rest");
$("speechRestart").onclick = () => playback("restart answer");
$("speechLast").onclick = () => playback("repeat last sentence");
$("waitingCue").onchange = () => post({ op: "waiting_cue", mode: $("waitingCue").value });
$("preload").onchange = () =>
  post({ op: "warm_mode", enabled: $("preload").checked });

// Approval is explicit. Candidates from an untrusted page never silently bias
// microphone recognition, which can also trigger player commands.
let chapter = "",
  voiceHints = "",
  hintAt = 0;
const captions = [];
function clearVocabulary() {
  captions.length = 0;
  chapter = voiceHints = "";
  $("terms").value = $("termsStatus").textContent = "";
  $("termChoices").replaceChildren();
  $("termChoices").dataset.words = "";
}
function renderHints() {
  if (!$("options").open || closed) return;
  const text = [
    chapter,
    transcriptAt(transcript, pos).slice(-1200),
    captions.map((c) => c.text).join(" "),
    voiceHints,
    info.title,
  ].join(" ");
  const candidates = new Map();
  for (const word of text.match(/[\p{L}][\p{L}\p{M}'’+#-]*/gu) || []) {
    const key = word.toLowerCase();
    if (word.length > 32 || (word.length < 7 && !/^\p{Lu}.{2,}$/u.test(word)))
      continue;
    if (
      /^(the|this|you|what|here|that|because|therefore|another|youtube|chapter|caption|speech)$/i.test(
        word,
      )
    )
      continue;
    if (!candidates.has(key)) candidates.set(key, word);
  }
  const words = [...candidates.values()].sort((a, b) => b.length - a.length);
  // Avoid replacing a button while the learner is clicking it.
  const choices = $("termChoices");
  const shown = words.slice(0, 6);
  if (shown.join(" ") === choices.dataset.words) return;
  choices.dataset.words = shown.join(" ");
  choices.replaceChildren(
    ...shown.map((word) => {
      const button = document.createElement("button");
      button.textContent = word;
      button.onclick = () => {
        const terms = readTerms();
        if (terms.length >= 8) {
          $("termsStatus").textContent = "Remove a term to add another.";
          return;
        }
        if (!terms.includes(word)) terms.push(word);
        $("terms").value = terms.join(", ");
        $("termsStatus").textContent = "Apply to use these";
      };
      return button;
    }),
  );
}
function readTerms() {
  return [
    ...new Set(
      $("terms")
        .value.split(",")
        .map((s) => s.trim())
        .filter(Boolean),
    ),
  ];
}
function applyTerms() {
  const terms = readTerms();
  if (
    terms.length > 8 ||
    terms.some(
      (s) => !/^[\p{L}\p{N}_ #+.'’\-]{1,32}$/u.test(s) || !/\p{L}/u.test(s),
    )
  ) {
    $("termsStatus").textContent = "Use up to 8 terms, 32 characters each.";
    return;
  }
  post({ op: "mic_terms", terms });
  $("termsStatus").textContent = terms.length ? "Applied locally" : "Cleared";
}
$("options").ontoggle = renderHints;
$("terms").oninput = () => {
  $("termsStatus").textContent = "Apply to use these";
};
$("applyTerms").onclick = applyTerms;
$("clearTerms").onclick = () => {
  $("terms").value = "";
  applyTerms();
};

let reviewMoment = null,
  confirmedMoment = null,
  recordingMoment = null,
  heardTimer;
function clearHeard() {
  if (heardTimer) clearTimeout(heardTimer);
  heardTimer = null;
  reviewMoment = null;
  $("review").hidden = $("heard").hidden = true;
  $("heard").textContent = $("heardAt").textContent = $("heardText").value = "";
  for (const key of ["ask", "mic", "listening"]) $(key).disabled = false;
}
function stopsListening(text) {
  return /^(?:(?:jarvis|please)[, ]+)?(?:stop listening|microphone off)[.!?]*$/i.test(text);
}
function hear(msg) {
  if (reviewMoment) return;
  clearHeard();
  const started = recordingMoment;
  recordingMoment = null;
  const text = msg.text.trim().slice(0, 1600);
  if (!text) return dismissReview();
  if (stopsListening(text)) return ask(text);
  if (started && (started.epoch !== epoch || started.chapter !== chapter)) {
    dismissReview();
    show("The source changed. Please speak again.");
    return;
  }
  voiceHints = (msg.hintText || "").slice(-1000);
  hintAt = pos;
  renderHints();
  if (!$("reviewSpeech").checked) {
    $("heard").hidden = false;
    $("heard").textContent = "I heard “" + text + "”";
    heardTimer = setTimeout(clearHeard, 8000);
    return ask(text);
  }
  setMic("off");
  if (playing) {
    dismissReview();
    return show("Pause the lesson and speak again.");
  }
  reviewMoment = { pos, epoch, chapter };
  $("heardAt").textContent =
    "I heard… · " +
    (info.kind === "video" ? clock(pos) : $("position").textContent);
  $("heardText").value = text;
  $("review").hidden = false;
  for (const key of ["ask", "mic", "listening"]) $(key).disabled = true;
  show("Check the wording before sending.");
  $("heardText").focus();
}
$("submitHeard").onclick = () => {
  const text = $("heardText").value.trim();
  if (!reviewMoment || closed) return;
  if (!text) return dismissReview();
  const moment = reviewMoment;
  clearHeard();
  ask(text, moment);
};
$("heardText").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    $("submitHeard").onclick();
  }
};
$("discardHeard").onclick = () => {
  clearHeard();
  coordinate("empty");
  show("Voice draft discarded · mic off");
};
let pendingInterpret = null, serial = 0;
function coordinate(action, query = "", id = 0) {
  if (reviewMoment || closed) return;
  if (info.kind === "video" && playing && ["side", "read_aloud"].includes(action)) control("pause");
  post({ op: "coordinate", action, query, epoch, id });
}
function clearSide() {
  $("sideCard").hidden = true;
  $("sideText").textContent = "";
}
function clearWork() {
  $("workCard").hidden = true;
  $("workText").textContent = $("workTitle").textContent = "";
  $("workLinks").replaceChildren();
}
function clearTasks() {
  pendingInterpret = null;
  clearSide();
  clearWork();
  $("discardLookup").onclick();
}
function reviewLookup(query) {
  if (!saved?.lookup) return show("Wikipedia unavailable in this session.");
  $("lookupTopic").value = query.replace(/\s+/g, " ").trim();
  $("reviewLookup").hidden = false;
  $("lookupNotice").textContent =
    "Only this topic goes to English Wikipedia. The topic and up to three article introductions go to " +
    (saved.planModel ? "ChatGPT." : "the local model.") + " No lesson, notes or history are attached.";
  $("lookupTopic").focus();
}
$("lookup").onclick = () => {
  dismissReview();
  reviewLookup($("question").value);
};
$("discardLookup").onclick = () => {
  $("reviewLookup").hidden = true;
  $("lookupTopic").value = "";
};
$("sendLookup").onclick = () => {
  const query = $("lookupTopic").value.trim();
  if ($("reviewLookup").hidden || reviewMoment) return;
  if (!query || query.length > 240 || /[\r\n]/.test(query))
    return show("Use one public topic of up to 240 characters.");
  coordinate("research", query);
  $("discardLookup").onclick();
};
$("sideQuestion").onclick = () => coordinate("side", $("question").value.trim());
$("think").onclick = () => coordinate("think", $("question").value.trim());
$("pair").onclick = () => coordinate("pair", $("question").value.trim());
$("backToAnswer").onclick = () => coordinate("continue");
$("readWork").onclick = () => coordinate("read_aloud");
$("cancelWork").onclick = () => coordinate("cancel_work");
function renderTask(msg) {
  if (msg.kind === "side") {
    $("sideCard").hidden = false;
    $("sideText").textContent = msg.text;
    return;
  }
  $("workCard").hidden = false;
  $("workTitle").textContent = msg.done
    ? (msg.success ? "Background result ready" : "Background task failed")
    : (msg.kind === "research" ? "Researching…" : "Thinking in background…");
  $("workText").textContent = msg.text;
  $("workLinks").replaceChildren(...(msg.sources || []).map((s, i) => {
    const link = document.createElement("a");
    link.textContent = "[" + (i + 1) + "] " + s.title;
    link.href = s.url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }));
  $("readWork").hidden = !msg.success;
  $("cancelWork").textContent = msg.done ? "Clear result" : "Cancel task";
}
// Handle common speech controls before requesting any page evidence.
// The native host checks the full command, including less common variants.
function speechControl(phrase) {
  const command = phrase
    .replace(/^(?:(?:can|could|would) you )?(?:please )?/, "")
    .replace(/,? please$/, "");
  return [
    /^(?:pause|resume|continue|restart) (?:the |your )?(?:speech|answer|reading|response)$/,
    /^read (?:all|it all|the rest|the whole answer)$/,
    /^(?:stop speaking|(?:say|read) (?:it|that) again|repeat (?:that|yourself))$/,
    /^(?:repeat|replay) (?:the |your )?(?:whole |last )?(?:answer|response|reply)$/,
    /^(?:repeat|replay|say|read) (?:the |your |that )?last (?:(?:one|two|three|[1-3]) )?(?:sentences?|lines?|part|phrases?)(?: again)?$/,
    /^(?:repeat|replay|read) (?:the )?(?:part|bit|sentence|section) (?:about|on|with) .+$/,
  ].some((pattern) => pattern.test(command));
}
function ask(spoken, origin = null, ordinary = false) {
  if (reviewMoment) return;
  const isVoice = typeof spoken === "string";
  const submitted = (isVoice ? spoken : $("question").value).trim();
  if (closed) return;
  if (!submitted) return dismissReview();
  pendingInterpret = null;
  if (stopsListening(submitted)) {
    // An explicit stop abandons the current review. Ordinary submissions
    // below replace the turn and can still answer a pending confirmation.
    cancel();
    setMic("off");
    if (!isVoice) $("question").value = "";
    return show("Microphone off");
  }
  if ($("listening").value === "off")
    $("micState").textContent = "Microphone off";
  const phrase = submitted
    .toLowerCase()
    .replaceAll("’", "'")
    .replace(/^(jarvis[, ]+|please )/, "")
    .replace(/[.!?]+$/, "");
  if (speechControl(phrase)) {
    if (!isVoice) $("question").value = "";
    return playback(submitted);
  }
  // Let the shared host decide whether this is an aside before interrupting
  // the primary stream, changing its question or requesting page evidence.
  if (!ordinary && saved?.coordination) {
    pendingInterpret = { id: ++serial, submitted, isVoice, origin };
    return coordinate("interpret", submitted, serial);
  }
  question = submitted;
  cancel({ replace: true });
  if (/^(?:take|send) (?:this|that) to t ?(?:3|three)$/.test(phrase)) {
    if (!isVoice) $("question").value = "";
    return $("takeT3").onclick();
  }
  if (
    /^(?:(?:find|suggest|give) (?:me )?(?:a |an )?(?:(?:10|ten)[ -]minute )?experiment|what (?:could|can) i (?:make|build) with this)$/.test(
      phrase,
    )
  ) {
    if (!isVoice) $("question").value = "";
    return post({ op: "experiment" });
  }
  if (
    offer &&
    /^(?:develop|expand on) (?:that|this|the) (?:idea|experiment)$/.test(phrase)
  )
    return experimentAction("develop");
  if (offer && /^dismiss (?:that|this|the) (?:idea|experiment)$/.test(phrase))
    return experimentAction("dismissed");
  if (
    /^(?:(?:ok(?:ay)?|right|thanks)[,. ]+)?(?:(?:let's |can we )?(?:go |get )?back to (?:it|(?:the |our )?(?:video|lesson|lecture|article|course))|resume (?:the |our )?(?:lesson|lecture|course))$/.test(
      phrase,
    )
  ) {
    if (!isVoice) $("question").value = "";
    return backToLesson();
  }
  teaching =
    $("mode").value === "teach" ||
    /^(?:hang on|hold on|wait)[,!. ]+.+|^(?:teach me|can you teach me|let's take a detour|before we (?:continue|move on))\b/.test(
      phrase,
    );
  if (
    /^(where (were we|did we (leave off|get to|stop))|what was my (last |open )?question)$/.test(
      phrase,
    )
  ) {
    if (point) renderPoint(point, true);
    const recap = point
      ? point.location + " · You asked “" + point.question + "”"
      : saved.saved != null
        ? "Last time · " + (saved.heading || clock(saved.saved))
        : "No earlier return point here.";
    $("answer").textContent = recap;
    post({ op: "recap" });
    return;
  }
  if (point) {
    if (
      /^(we|i)(?:'ve| have)? (figured (it|that|this) out|got it now)$|^mark (it|that|this) (as )?resolved$/.test(
        phrase,
      )
    )
      return questionAction("resolve");
    if (/^(keep|leave) (this|it|that|this question) open$/.test(phrase))
      return questionAction("open");
    if (/^(replay|revisit) (it|that|the question|my question)$/.test(phrase))
      return revisit();
    if (
      /^(let's |can we )?(try|do) (a |an )?(tiny |small )?example$/.test(phrase)
    )
      return questionAction("practice");
  }
  if (
    /^(stop following|end (this |the )?session|that's enough for today)$/.test(
      phrase,
    )
  )
    return finish("Session ended");
  if (/^(bookmark|mark) (this|this part|this spot)$/.test(phrase))
    return post({ op: "bookmark", label: "Bookmark" });
  if (info.kind === "video") {
    if (/^(pause|pause the video|stop playback)$/.test(phrase))
      return control("pause");
    if (/^(play|continue|resume|resume the video|keep playing)$/.test(phrase))
      return control("play");
    const back = phrase.match(/^(?:go back|rewind) (\d+) (second|minute)s?$/);
    if (back)
      return control(
        "seek",
        Math.max(0, pos - Number(back[1]) * (back[2] === "minute" ? 60 : 1)),
      );
    const seek = phrase.match(/^(?:go|skip|jump) to ((?:\d+:){1,2}\d{2})$/);
    if (seek)
      return control(
        "seek",
        seek[1].split(":").reduce((n, t) => n * 60 + Number(t), 0),
      );
  }
  busy = true;
  confirmedMoment = origin;
  frameOption = $("evidence").value;
  if (saved?.planModel) {
    if (frameOption === "auto") frameOption = "text";
    $("evidence").value = "text";
  } else if (frameOption === "previous") $("evidence").value = "auto";
  show("Checking the current moment…");
  source.postMessage({
    op: "evidence",
    request,
    previous: frameOption === "previous",
    textOnly: frameOption === "text",
  });
}
function listen() {
  if (!session || closed || reviewMoment) return;
  clearHeard();
  if (info.kind === "video") control("pause");
  setMic("off");
  $("micState").textContent = "Starting microphone for one question...";
  show("Microphone on · speak once · Interrupt to cancel");
  post({ op: "dictate" });
}
source.onMessage.addListener((msg) => {
  if (closed) return;
  switch (msg.op) {
    case "source":
      info = msg.source;
      $("source").textContent = info.title;
      for (const el of document.querySelectorAll(".video"))
        el.hidden = info.kind !== "video";
      $("invite").hidden = false;
      $("signal").textContent =
        info.kind === "video"
          ? "Video · selected player only"
          : "Article · visible text and selections";
      break;
    case "end":
      finish(msg.text);
      break;
    case "seeking":
      if (recordingMoment) recordingMoment.epoch = null;
      clearHeard();
      captions.length = 0;
      voiceHints = "";
      cancel({ tasks: true });
      if ($("listening").value === "off")
        $("micState").textContent = "Microphone off";
      $("answer").textContent = "";
      $("speechStatus").textContent = "";
      $("context").textContent = "";
      $("position").textContent = "Seeking…";
      break;
    case "signal":
      $("signal").textContent = msg.text;
      break;
    case "sample":
      if (epoch !== msg.epoch) {
        epoch = msg.epoch;
        clearHeard();
        captions.length = 0;
        voiceHints = "";
        cancel({ tasks: true });
        show("Position changed · ready");
      }
      pos = msg.at;
      playing = msg.playing;
      const nextChapter = [msg.anchor, msg.heading, msg.text].join("\n");
      if (chapter !== nextChapter || Math.abs(pos - hintAt) > 90)
        voiceHints = "";
      chapter = nextChapter;
      if (msg.caption && msg.caption !== captions.at(-1)?.text)
        captions.push({ at: pos, text: msg.caption.slice(-300) });
      while (captions.length > 10 || pos - captions[0]?.at > 90)
        captions.shift();
      renderHints();
      const moment = reviewMoment || confirmedMoment || pendingInterpret?.origin;
      if (
        moment &&
        (playing ||
          moment.epoch !== epoch ||
          moment.pos !== pos ||
          moment.chapter !== chapter)
      ) {
        clearHeard();
        cancel();
        show("The source changed. Please speak again.");
      }
      $("position").textContent =
        info.kind === "video"
          ? clock(pos) + " · " + msg.rate + "×"
          : msg.heading;
      $("play").textContent = playing ? "Pause" : "Play";
      post(msg);
      break;
    case "audio":
      post(msg);
      break;
    case "control":
      if (msg.action === "detour") {
        post({
          op: "returned",
          id: msg.id,
          at: msg.at,
          rate: msg.rate,
          anchor: msg.anchor,
        });
        return;
      }
      if (msg.action === "revisit" && msg.id === point?.id) {
        questionAction("resume");
        $("point").open = false;
        return;
      }
      if (!busy && !$("status").textContent.startsWith("Microphone"))
        show(msg.text);
      break;
    case "error":
      dismissReview();
      busy = false;
      show(msg.text);
      break;
    case "evidence":
      if (request !== msg.request) break;
      request++;
      confirmedMoment = null;
      if (["current", "previous"].includes(frameOption) && !msg.image) {
        dismissReview();
        busy = false;
        show(
          frameOption === "previous"
            ? "No preceding frame. Scrub back and ask again."
            : "This frame is unavailable. Try text only.",
        );
        break;
      }
      post({
        op: "ask",
        question,
        mode: $("mode").value,
        detour: teaching,
        previousMode: $("mode").value === "teach" ? priorMode : $("mode").value,
        epoch: msg.epoch,
        textOnly: frameOption === "text",
        image: msg.image || "",
        useFrame: ["current", "previous"].includes(frameOption),
        frameAt: msg.frameAt,
        passage: transcriptAt(transcript, pos),
      });
      break;
  }
});
source.onDisconnect.addListener(() => {
  const error = chrome.runtime.lastError;
  if (!closed)
    finish(
      error
        ? "Could not access this page. Invoke Study Along again on the selected page."
        : "Tab disconnected · stopped",
    );
});
$("follow").onclick = () => {
  $("invite").hidden = true;
  show("Connecting to the local assistant…");
  host = chrome.runtime.connectNative("org.personal.study_along");
  host.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError;
    session = null;
    if (!closed)
      finish(
        error
          ? "Local bridge unavailable. Check your Study Along installation."
          : "Local session ended",
      );
  });
  host.onMessage.addListener((msg) => {
    if (msg.op === "ended") {
      session = null;
      if (!closed) finish(msg.text);
      else show(msg.text);
      return;
    }
    if (closed) {
      if (msg.op === "error") show(msg.text);
      return;
    }
    globalThis.studyHandoff?.receive(msg);
    if (msg.op === "interpreted" && pendingInterpret && msg.id === pendingInterpret.id) {
      if (!pendingInterpret.isVoice && $("question").value.trim() === pendingInterpret.submitted)
        $("question").value = "";
      pendingInterpret = null;
    }
    if (msg.op === "ordinary" && pendingInterpret && msg.id === pendingInterpret.id) {
      const { submitted, isVoice, origin } = pendingInterpret;
      if (!isVoice && $("question").value.trim() !== submitted) {
        dismissReview();
      } else if (msg.review != null) {
        // Confirm or decline locally, even if the selected frame is missing.
        question = submitted;
        cancel({ replace: true });
        busy = true;
        post({ op: "ask", question, epoch, review: msg.review });
      } else {
        ask(isVoice ? submitted : undefined, origin, true);
      }
      pendingInterpret = null;
    }
    if (msg.op === "task") renderTask(msg);
    if (msg.op === "review_lookup") reviewLookup(msg.query);
    if (msg.op === "task_error") show(msg.text);
    if (msg.op === "dropped") {
      busy = false;
      clearSide();
      show("Answer stopped.");
    }
    if (msg.op === "task_control") {
      if (msg.action === "cancel_work") clearWork();
      if (msg.clearSide || msg.action === "continue") clearSide();
      if (msg.action === "read_work") $("workCard").open = true;
      $("speechStatus").textContent = msg.text;
    }
    if (msg.op === "audio_options") {
      for (const key of ["input", "output"]) {
        const select = $(key + "Device");
        select.replaceChildren(...msg[key].options.map((name) => new Option(name, name)));
        select.value = msg[key].selected;
      }
      $("inputChannel").value = msg.channel;
      for (const [id, key] of [["speechVoice", "voice"], ["recognizer", "recognizer"]]) {
        const options = msg[key + "s"] || [];
        $(id).replaceChildren(...options.map((name) => new Option(name, name)));
        $(id).value = msg[key] || "";
      }
      $("pauseLength").value = msg.pause || "Natural";
      $("audioStatus").textContent = "Shared with desktop. Saving stops this turn and mic.";
    }
    if (msg.op === "audio_saved") {
      request++;
      busy = false;
      $("listening").value = "off";
      $("micInput").hidden = true;
      $("micState").textContent = "Microphone off";
      $("audioStatus").textContent = "Saved. Select a listening mode to resume.";
      show("Audio saved · mic off");
    }
    if (msg.op === "audio_error") $("audioStatus").textContent = msg.text;
    if (msg.op === "ready") {
      session = msg.session;
      $("lookup").hidden = !msg.lookup;
      $("pair").hidden = !msg.paired;
      $("provider").textContent = msg.planModel
        ? "Using ChatGPT plan · " + msg.planModel + " · Text only unless you select a frame for this turn."
        : "Local discussion";
      $("usage").hidden = !msg.planModel;
      $("preload").disabled = !!msg.planModel;
      if (msg.planModel) {
        $("evidence").value = "text";
        $("evidence").querySelector('[value="auto"]').disabled = true;
        $("develop").textContent = "Send these sources to ChatGPT for a draft";
      }
      $("preload").checked = !!msg.preload;
      saved = msg;
      renderDetour(msg.detour);
      renderPoint(msg.return_point, true);
      listMarks();
      $("active").hidden = $("input").hidden = $("end").hidden = false;
      if (msg.revised)
        $("answer").textContent =
          "This article changed since the previous session. Check the current section.";
      else if (msg.saved != null) {
        $("earlier").hidden = false;
        $("last").textContent =
          "Last time · " + (msg.heading || clock(msg.saved));
        $("resume").hidden = info.kind === "article" && !msg.anchor;
      }
      if (info.kind === "article" && !msg.questions.length && !msg.revised)
        $("answer").textContent =
          "Select a passage or ask about the text currently in view.";
      source.postMessage({ op: "start", audio: $("audio").checked });
      show("Following quietly · mic off");
    }
    if (msg.op === "experiment") {
      renderExperiment(msg.offer, !msg.proactive);
      if (!msg.offer)
        show(
          msg.feedback === "dismissed"
            ? "Experiment dismissed"
            : msg.feedback === "accepted"
              ? "Marked useful"
              : "No relevant experiment found for this source.",
        );
    }
    if (msg.op === "detour") {
      renderDetour(msg.pin, msg.mode);
      if (msg.text) show(msg.text);
    }
    if (msg.op === "return_plan") {
      const pin = msg.pin;
      source.postMessage({
        op: "control",
        action: "detour",
        id: pin.id,
        at: pin.replay_at,
        rate: pin.rate,
        anchor: pin.anchor,
      });
    }
    if (msg.op === "other_lesson") {
      const other = msg.lesson;
      const link = $("lessonLink");
      $("otherLesson").hidden = true;
      if (!other) return show("No unfinished detour found.");
      if (/^https?:\/\//i.test(other.resume_url || "")) {
        link.href = other.resume_url;
        link.textContent = "Open " + other.title + " · " + other.location;
        $("otherLesson").hidden = false;
      }
      show(
        "Reopen " +
          other.title +
          " and choose Follow along. Access stays with this tab.",
      );
    }
    if (msg.op === "point") {
      renderPoint(msg.point);
      if (msg.action === "ignore") $("point").hidden = true;
      if (msg.text) show(msg.text);
    }
    if (msg.op === "token" && busy) {
      $("answer").textContent += msg.text;
      $("answer").scrollTop = $("answer").scrollHeight;
    }
    if (msg.op === "context" && busy) {
      $("answer").textContent = "";
      $("speechStatus").textContent = "";
      $("context").textContent = msg.text;
    }
    if (msg.op === "read_aloud") $("speak").checked = msg.enabled === true;
    if (msg.op === "answer" && busy) {
      busy = false;
      $("answer").textContent = msg.text;
      if ($("question").value.trim() === question) $("question").value = "";
      show(
        msg.preference
          ? (msg.instant ? "Answered locally" : "Conversation settings")
          : msg.draft
            ? saved?.planModel
              ? "ChatGPT draft · session only"
              : "Local draft · session only"
            : "Discussion saved locally",
      );
    }
    if (msg.op === "mic" && !reviewMoment) {
      if (msg.mode === "off") $("micInput").hidden = true;
      if (msg.key === "device") {
        $("micName").textContent = msg.text;
        $("micLevel").value = 0;
        $("micInput").hidden = false;
        return;
      }
      if (msg.key === "level") {
        $("micLevel").value = Number(msg.text);
        return;
      }
      const idle = {
        off: "Microphone off",
        wake: "Mic on - waiting for Hey Jarvis",
        conversation: msg.text === "follow" ? "Mic on · follow-ups (30s)" : "Waiting for Hey Jarvis",
        chat: "Mic on - hands-free",
        once: "Mic on - speak once",
      };
      $("micState").textContent = idle[msg.mode];
      if (msg.mode === "off") $("listening").value = "off";
      if (msg.key === "onset") {
        clearHeard();
        confirmedMoment = null;
        recordingMoment = { epoch, chapter };
        if (pendingInterpret) dismissReview();
        if (info.kind === "video") control("pause");
        $("micState").textContent = "Mic on - listening...";
      }
      if (msg.key === "decoding")
        $("micState").textContent = "Transcribing locally...";
      if (msg.key === "failed") show(msg.text);
      if (msg.key === "voice") {
        hear(msg);
      }
    }
    if (msg.op === "sound_error" || msg.op === "playback") {
      $("speechStatus").textContent = msg.text;
      if (msg.asked) {
        busy = false;
        if ($("question").value.trim() === question) $("question").value = "";
        show(msg.text);
      }
    }
    if (msg.op === "signal") $("signal").textContent = msg.text;
    if (msg.op === "marked") {
      if (msg.jumpable !== false) {
        saved.bookmarks.push(msg.mark);
        listMarks();
      }
      show("Saved bookmark · " + msg.mark.location);
    }
    if (msg.op === "status" || msg.op === "error") {
      show(msg.text);
      if (msg.op === "error") busy = false;
    }
  });
  host.postMessage({ op: "open", source: info, planAware: true, archive: $("archive").checked });
};
$("ask").onclick = ask;
$("mic").onclick = listen;
$("cancel").onclick = () => {
  clearHeard();
  cancel({ tasks: true });
  setMic("off");
  show("Interrupted · mic off");
};
$("play").onclick = () => {
  dismissReview();
  control(playing ? "pause" : "play");
};
$("resume").onclick = () => {
  dismissReview();
  control("seek", saved.saved, saved.anchor);
};
$("jump").onclick = () => {
  dismissReview();
  const mark = saved.bookmarks[$("bookmarks").selectedIndex];
  if (mark) control("seek", mark.at, mark.anchor);
};
$("mark").onclick = () =>
  post({ op: "bookmark", label: $("question").value.trim() || "Bookmark" });
$("end").onclick = () => finish("Stopping…");
$("forget").onclick = () => {
  dismissReview();
  if (
    confirm(
      "Forget this activity, its bookmarks, saved discussions and transcript across sessions? Separate study records will remain.",
    )
  )
    finish("Forgetting…", "forget");
};
$("study").onclick = () => post({ op: "study", topic: $("question").value });
$("speak").onchange = () => {
  post({ op: "read_aloud", enabled: $("speak").checked });
};
$("question").onkeydown = (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    ask();
  }
};
window.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.shiftKey && e.code === "KeyM") {
    e.preventDefault();
    $("cancel").onclick();
  }
  if (e.key === "Escape") finish("Capture off");
});
window.addEventListener("pagehide", () => finish("Closed"));
chrome.commands.onCommand.addListener((command, tab) => {
  if (command === "mute" && tab?.id === tabId) $("cancel").onclick();
  if (command === "ask" && tab?.id === tabId) listen();
});
