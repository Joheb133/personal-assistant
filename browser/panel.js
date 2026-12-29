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
const upgradeNotice = "Update the local Study Along host, reload the extension and start a fresh invitation.";
let info,
  host,
  connectTimer,
  session,
  saved,
  playing,
  closed = false,
  serial = 0,
  commandId = 0,
  audioSaveId = null,
  playerRequest = null,
  submission = null,
  visibleReview = null,
  answerId = null,
  question = "";
let pos = 0,
  epoch = 0,
  seeking = false;
let transcript = [];
let point = null;
let guided = null;
const practiceSections = ["guidedLink", "guidedPreview", "guidedExercise", "guidedFeedback"];
function clearGuided() {
  if (!guided) return;
  if (guided.started) $("answer").textContent = $("context").textContent = "";
  guided = null;
  $("quickHere").hidden = !saved?.quickPractice;
  $("guided").hidden = true;
  $("guidedChoice").replaceChildren();
  for (const id of ["guidedWork", "guidedDetails", "guidedTitle", "guidedStatus"])
    $(id).textContent = "";
  for (const id of ["guidedTopic", "guidedAttempt", "guidedRating", "guidedMastery", "guidedKind", "guidedObservation"])
    $(id).value = "";
}
function practiceStage(section, title, status = "") {
  $("guided").hidden = false;
  $("quickHere").hidden = true;
  $("guidedTitle").textContent = title;
  $("guidedStatus").textContent = status;
  $("skipPractice").textContent = section ? "Skip" : "Close";
  for (const name of practiceSections) $(name).hidden = name !== section;
  $("guided").scrollIntoView?.({ block: "nearest" });
}
function practicePending(action, text) {
  guided.pending = action;
  guided.commandId = null;
  $("guidedStatus").textContent = text;
  for (const id of ["linkTopic", "startPractice", "checkPractice", "savePractice", "guidedChoice", "guidedAttempt"])
    $(id).disabled = !!action;
}
$("guidedPractice").onclick = () => {
  if (!point || point.revised || !saved?.guidedPractice) return;
  cancel();
  if (info.kind === "video") control("pause");
  $("point").open = false;
  guided = {};
  practiceStage(null, "Guided practice");
  practicePending("preview", "Checking linked topics…");
  post({ op: "guided", action: "preview", epoch, point: point.id });
};
$("guidedChoice").onchange = () => {
  const item = guided?.options?.[$("guidedChoice").value];
  if (!item) return;
  $("guidedDetails").textContent = Object.entries(item)
    .map(([name, value]) => name + " · " + value).join("\n");
};
function previewPractice(msg) {
  if (!guided || !["preview", "link"].includes(guided.pending)) return;
  guided = { key: msg.key, options: msg.options };
  practicePending(null, "");
  $("guidedTopic").value = "";
  if (!msg.options.length) {
    practiceStage("guidedLink", "Link a topic");
    return $("guidedTopic").focus();
  }
  $("guidedChoice").replaceChildren(...msg.options.map((item, i) =>
    new Option(item.Topic + (item["Prerequisite for"] ? " → " + item["Prerequisite for"] : ""), String(i))));
  $("guidedChoice").value = "0";
  $("guidedChoice").onchange();
  practiceStage("guidedPreview", "Guided practice");
}
$("linkTopic").onclick = () => {
  if (!guided?.key || guided.pending || guided.options.length) return;
  const topic = $("guidedTopic").value.trim();
  if (!topic) return $("guidedTopic").focus();
  practicePending("link", "Adding to the study agenda…");
  post({ op: "guided", action: "link", key: guided.key, epoch, topic });
};
function practiceTurn(action, fields) {
  if (!guided || (!guided.key && action !== "quick") || guided.pending || answerId != null) return;
  guided.started = true;
  answerId = ++serial;
  $("answer").textContent = "";
  practicePending(action, action === "check" ? "Checking your reasoning…" : "Preparing an exercise…");
  post({ op: "guided", action, key: guided.key, epoch, request: answerId, ...fields });
}
function quickPractice(here, origin = null) {
  if (!saved?.quickPractice) return show(upgradeNotice);
  if (closed || !session || reviewMoment || seeking) return;
  if (!here && (!point || point.revised || point.ignored_session === session))
    return show("Choose a current question or say “Quiz me on this part”.");
  cancel();
  if (info.kind === "video") control("pause");
  $("point").open = false;
  guided = { quick: true };
  practiceStage(null, "Quick practice");
  practiceTurn("quick", {
    point: here ? null : point.id, mode: $("mode").value || "follow",
    ...(origin && { voiceAt: origin.at }),
  });
}
$("quickPractice").onclick = () => quickPractice(false);
$("quizHere").onclick = () => quickPractice(true);
$("startPractice").onclick = () => practiceTurn("start", {
  choice: Number($("guidedChoice").value), mode: $("mode").value || "follow",
});
function checkPractice(origin = null) {
  const answer = $("guidedAttempt").value.trim();
  if (!answer) return $("guidedAttempt").focus();
  if (tooLong(answer)) {
    $("guidedStatus").textContent = "Shorten your answer to " + saved.questionChars + " characters. Nothing sent.";
    return $("guidedAttempt").focus();
  }
  practiceTurn("check", { answer, ...(origin && { voiceAt: origin.at }) });
}
$("checkPractice").onclick = () => checkPractice();
function showPracticeReply(msg) {
  const turn = msg.guided;
  if (!guided || !turn.key || !!guided.quick !== !!turn.quick) return;
  if (guided.pending === "quick" && turn.stage === "exercise") guided.key = turn.key;
  if (turn.key !== guided.key) return;
  practicePending(null, "");
  guided.stage = turn.stage;
  $("answer").textContent = msg.text;
  $("answer").scrollTop = 0;
  if (turn.stage === "exercise") {
    practiceStage("guidedExercise", "Your turn", "Say “My answer is…” or type your reasoning.");
    $("guidedAttempt").focus();
    show("Practice · session only");
  } else if (turn.stage === "feedback") {
    if (guided.quick) {
      practiceStage(null, "Feedback · no grade saved", "Say “Back to the lesson” to continue.");
      show("Practice complete");
      $("answer").scrollIntoView?.({ block: "start" });
      return;
    }
    guided.receipt = turn.receipt;
    $("guidedWork").textContent = turn.exercise + "\n\nYour answer\n" + turn.answer;
    practiceStage("guidedFeedback", "Review · " + turn.topic);
    show("Feedback · no review saved");
  }
  $("answer").scrollIntoView?.({ block: "start" });
}
// Only an explicit attempt for this exercise bypasses ordinary conversation.
// Capture the original words, including punctuation, after the spoken lead-in.
function practiceCommand(submitted, phrase, isVoice, origin) {
  const command = phrase.replace(/^(?:can|could|would) you (?:please )?/, "");
  if (/^(?:quiz me(?: on (?:that|this|this part|this question))?|give me a practice question|another practice question)$/.test(command)) {
    if (!isVoice) $("question").value = "";
    if (guided?.pending) return true;
    const here = command.endsWith("this part") || (!point && !command.endsWith("this question"));
    quickPractice(here, origin);
    return true;
  }
  if (guided && /^(?:skip|cancel|close) (?:this |the )?(?:exercise|practice)$/.test(command)) {
    if (!isVoice) $("question").value = "";
    $("skipPractice").onclick();
    return true;
  }
  const answer = withoutAddress(submitted).match(/^my (?:answer|reasoning) is\b(?:[.!?…]+(?=\s|$))?[:,\s]*([\s\S]*)$/i);
  if (!answer || (!guided && !origin?.exercise)) return false;
  if (guided?.stage !== "exercise" || guided.pending || (isVoice && origin?.exercise !== guided.key)) {
    show("Wait for the current exercise, then give your answer.");
    return true;
  }
  const text = answer[1].trim();
  if (!text) {
    $("guidedStatus").textContent = "Include your reasoning after “My answer is…”. Nothing sent.";
    return true;
  }
  if (!isVoice) $("question").value = "";
  $("guidedAttempt").value = text;
  checkPractice(origin);
  return true;
}
$("savePractice").onclick = () => {
  if (!guided?.receipt || guided.pending) return;
  for (const id of ["guidedRating", "guidedMastery", "guidedKind", "guidedObservation"]) {
    if (!$(id).value.trim()) {
      $("guidedStatus").textContent = "Choose both ratings and describe one gap or strength.";
      return $(id).focus();
    }
  }
  practicePending("save", "Saving your review…");
  post({
    op: "guided", action: "save", key: guided.key, epoch, receipt: guided.receipt, confirmed: true,
    rating: Number($("guidedRating").value), mastery: Number($("guidedMastery").value),
    kind: $("guidedKind").value, observation: $("guidedObservation").value.trim(),
  });
};
$("skipPractice").onclick = () => {
  const saving = guided?.pending === "save";
  cancel();
  show(saving ? "Check the study agenda for the submitted review." : "Practice closed");
};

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
function generateFromCard(event, card) {
  cancel();
  answerId = ++serial;
  if (info.kind === "video") control("pause");
  $("answer").textContent = "";
  $(card).open = false;
  post({ ...event, request: answerId, epoch });
}
function experimentAction(action) {
  if (!offer) return show("Find an experiment first.");
  const event = { op: "experiment_action", id: offer.suggestion_id, action };
  if (action === "develop") {
    show("Developing a draft…");
    return generateFromCard(event, "experimentCard");
  }
  post(event);
}
$("experiment").onclick = () => post({ op: "experiment" });
$("develop").onclick = () => experimentAction("develop");
$("accept").onclick = () => experimentAction("accepted");
$("reject").onclick = () => experimentAction("dismissed");
let priorMode = "follow";
function renderDetour(pin, mode) {
  $("detour").hidden = !pin;
  if (pin) {
    priorMode = pin.mode;
    if (pin.available || (!pin.unverified && !pin.anchor && pin.revision === info.revision))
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
function renderTopics(topics = [], previous = false) {
  const card = $("lessonTopics");
  card.hidden = !topics.length;
  if (previous || card.hidden) card.open = !card.hidden;
  $("topicTitle").textContent = previous ? "Last session · Topic summary" : "Topic summary";
  $("topicDetails").textContent = topics.map((topic) =>
    topic.location + " · " + topic.speaker + "\n" + topic.summary).join("\n\n");
}
function renderExplanation() {
  // Keep the Replay control available without revealing a later answer.
  const ahead = info?.kind === "video" && epoch > 0 && point?.at > pos;
  const text = point?.assistant && !point.revised && !seeking && !ahead
    ? "Previous explanation · " + point.assistant
    : "";
  if ($("pointAnswer").textContent !== text) $("pointAnswer").textContent = text;
}
function renderPoint(value, expand = false) {
  const changed = point?.id !== value?.id;
  if (guided && (changed || value?.revised)) cancel();
  point = value;
  renderExplanation();
  $("point").hidden = !point || (!expand && point.ignored_session === session);
  if (!point) return;
  if (changed || expand) $("point").open = expand;
  const pinned = point.status === "open";
  $("pointTitle").textContent =
    (point.revised ? "Earlier version" : pinned ? "Open question" : "Revisit this question?") +
    " · " +
    point.location;
  $("pointQuestion").textContent = point.question;
  $("pin").hidden = pinned;
  $("practice").hidden = !!point.revised;
  $("guidedPractice").hidden = !saved?.guidedPractice || !!point.revised;
  $("quickPractice").hidden = !saved?.quickPractice || !!point.revised || point.ignored_session === session;
  $("revisit").hidden =
    point.revised || (info.kind === "article" && !point.anchor);
  $("revisit").textContent = info.kind === "video" ? "Replay" : "Go to section";
}
function questionAction(action) {
  if (!point) return show("No question to revisit.");
  if (guided) cancel();
  const event = { op: "question_action", action, id: point.id };
  if (action === "practice") return generateFromCard(event, "point");
  post(event);
}
function revisit() {
  if (!point || $("revisit").hidden)
    return show("No matching position available.");
  cancel();
  control("revisit", Math.max(0, point.at - 5), point.anchor, { id: point.id });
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
function takeFrame() {
  const choice = $("evidence").value || "auto";
  if (saved?.planModel) {
    $("evidence").value = "text";
    return choice === "auto" ? "text" : choice;
  }
  if (choice === "previous") $("evidence").value = "auto";
  return choice;
}
function retireSubmission() {
  submission = visibleReview = null;
}
function post(event) {
  if (!closed && session) {
    // Supersede queued recognition immediately, including an onset that
    // hasn't reached this panel yet. Samples and display receipts are passive.
    if (!["sample", "audio", "review_shown"].includes(event.op)) {
      // A seek caused by a return to the lesson cancels the answer while
      // the matching player command is still waiting for its destination.
      if (event.op !== "cancel") playerRequest = null;
      event = { ...event, commandId: ++commandId };
      if (event.op === "save_audio") audioSaveId = commandId;
      if (event.op === "guided") guided.commandId = event.commandId;
      if (event.op === "mic_mode" || event.op === "dictate") {
        listenerId = commandId;
        lastMicSignal = 0;
      } else if (micMode === "once") micOff();
      else if (recordingMoment) {
        // Only the listener knows whether recognition opened a follow-up
        // window. Don't promise wake-only listening while it is finishing.
        if (micMode === "conversation" && !recordingMoment.follow)
          $("micState").textContent = "Mic on";
        else showMicIdle(recordingMoment.follow);
      }
      recordingMoment = null;
      appendMoment = null;
      if (reviewMoment) clearHeard();
      // Arming the microphone can accompany an answer to a prompt. A
      // separate panel command replaces the prompt, even on failure.
      if (!["mic_mode", "dictate", "ask", "cancel"].includes(event.op) &&
          !(event.op === "coordinate" && event.action === "interpret")) {
        retireSubmission();
        takeFrame();
      }
    }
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
  clearTimeout(connectTimer);
  if (!session) host?.disconnect();
  clearTasks();
  globalThis.studyHandoff?.clear();
  recordingMoment = null;
  appendMoment = null;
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
  clearGuided();
  renderPoint(null);
  renderTopics();
  renderExperiment(null);
  $("pointQuestion").textContent = $("pointAnswer").textContent = "";
  transcript = [];
  $("paste").value = "";
  show(text);
}
function cancel({ replace = false, tasks = false, id } = {}) {
  clearGuided();
  retireSubmission();
  if (!replace) takeFrame();
  clearSide();
  if (tasks) clearTasks();
  answerId = null;
  post({ op: "cancel", replace, tasks, id });
}
function dismissReview() {
  // Panel-only actions need to retire the prompt without stopping playback.
  post({ op: "dismiss_review" });
}
function control(action, at, anchor, fields = {}) {
  if (closed || !session) return;
  playerRequest = ++serial;
  source.postMessage({ op: "control", action, at, anchor, ...fields, controlId: playerRequest });
}
function listMarks() {
  const marks = saved.bookmarks;
  $("marks").hidden = !marks.length;
  $("bookmarks").replaceChildren(
    ...marks.map((m, i) => new Option(m.location + " · " + m.label, i)),
  );
  if (marks.length) $("bookmarks").selectedIndex = marks.length - 1;
}
const dictatePrompt = "Microphone on · speak once · Interrupt to cancel";
function micOff() {
  micMode = "off";
  $("listening").value = "off";
  $("micInput").hidden = true;
  $("micState").textContent = "Microphone off";
  if ($("status").textContent === dictatePrompt) show("Microphone off");
}
function applyMicState(msg) {
  // A status can cross a new request on the native port. Only update the
  // same listener's indicator. Never consume a frame, review or transcript.
  if (micMode === "off" || recordingMoment || msg.listenerId !== listenerId ||
      !Number.isSafeInteger(msg.commandId) || msg.commandId < listenerId ||
      msg.commandId > commandId) return;
  if (msg.op === "audio_saved") return micOff();
  if (!Number.isSafeInteger(msg.utterance) ||
      (msg.utterance !== 0 && msg.utterance < lastUtterance)) return;
  if (["failed", "parked"].includes(msg.key) && msg.mode === "off") micOff();
  if (msg.key === "ready" && msg.mode === micMode &&
      (msg.text === micMode || (micMode === "conversation" && msg.text === "follow")))
    showMicIdle(msg.text === "follow");
}
let wakePhrase = "Hey Jarvis";
function setWakePhrase(phrase) {
  if (!phrase) return;
  wakePhrase = phrase;
  $("listening").querySelector('[value="wake"]').textContent = phrase + " · mic on";
  $("listening").querySelector('[value="conversation"]').textContent = phrase + " + follow-ups";
}
function showMicIdle(follow) {
  $("micState").textContent = {
    wake: "Mic on - waiting for " + wakePhrase,
    conversation: follow ? "Mic on · follow-ups (30s)" : "Waiting for " + wakePhrase,
    chat: "Mic on - hands-free",
    once: "Mic on - speak once",
  }[micMode];
}
function setMic(mode) {
  if (closed || !session) return;
  if (recordingMoment) takeFrame();
  lastUtterance = 0;
  if (mode === "off") micOff();
  else {
    if ($("status").textContent === dictatePrompt) show("Following");
    micMode = mode;
    $("listening").value = mode;
    $("micState").textContent = "Starting local microphone...";
  }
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
    ...(!$("wakePhrase").disabled && { wake: $("wakePhrase").value }),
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
  appendMoment = null,
  recordingMoment = null,
  micMode = "off",
  listenerId = 0,
  lastMicSignal = 0,
  lastUtterance = 0,
  heardTimer;
function clearHeard() {
  if (heardTimer) clearTimeout(heardTimer);
  heardTimer = null;
  reviewMoment = null;
  $("review").hidden = $("heard").hidden = true;
  $("heard").textContent = $("heardAt").textContent = $("heardText").value = "";
  for (const key of ["ask", "mic", "listening"]) $(key).disabled = false;
}
function withoutAddress(text) {
  return text.replace(/^(?:hey[, ]+)?(?:athena|jarvis)[, ]+/i, "");
}
function stopsListening(text) {
  return /^(?:please[, ]+)?(?:(?:can|could|would|will) you (?:please )?)?(?:stop listening|microphone off)(?:,? please)?[.!?]*$/i.test(withoutAddress(text));
}
function privacyPause(text) {
  return /^(?:please[, ]+)?(?:(?:can|could|would|will) you (?:please )?)?(?:pause all|privacy pause|clear (?:the|this|our) session)(?:,? please)?[.!?]*$/i.test(withoutAddress(text));
}
function tooLong(text) {
  // Match Python code points, including supplementary-plane characters.
  return Array.from(text).length > saved.questionChars;
}
function reviewVoice(text, moment, reason) {
  clearHeard();
  setMic("off");
  reviewMoment = moment;
  $("heardAt").textContent =
    "I heard… · " +
    (info.kind === "video" ? clock(moment.at) : $("position").textContent);
  $("heardText").value = text;
  $("review").hidden = false;
  for (const key of ["ask", "mic", "listening"]) $(key).disabled = true;
  show(reason);
  $("heardText").focus();
}
function hear(msg) {
  if (!recordingMoment || reviewMoment) return;
  clearHeard();
  const started = recordingMoment;
  const preview = started.preview;
  recordingMoment = null;
  const words = msg.text.trim();
  if (!words) return dismissReview();
  if (stopsListening(words) || privacyPause(words)) return ask(words);
  if (playing || started.pos !== pos || started.epoch !== epoch || started.chapter !== chapter) {
    dismissReview();
    show("The source changed. Please speak again.");
    return;
  }
  const text = started.prefix ? started.prefix + " " + words : words;
  delete started.prefix;
  if (Array.from(text).length > 2 * saved.questionChars) {
    setMic("off");
    return show("Speech too long to recover. Nothing sent. Please start again.");
  }
  if (msg.key === "parked" || tooLong(text)) {
    started.preview = null;
    return reviewVoice(text, started, tooLong(text)
      ? "Draft too long. Shorten it to " + saved.questionChars + " characters. Nothing sent."
      : "Draft paused · mic off. Continue speaking, edit, send or discard.");
  }
  voiceHints = (msg.hintText || "").slice(-1000);
  hintAt = pos;
  renderHints();
  if (!$("reviewSpeech").checked && !started.review) {
    $("heard").hidden = false;
    $("heard").textContent = "I heard “" + text + "”";
    heardTimer = setTimeout(clearHeard, 8000);
    return ask(text, started, preview);
  }
  reviewVoice(text, started, "Check the wording before sending.");
}
$("appendHeard").onclick = () => {
  if (!reviewMoment || closed) return;
  const prefix = $("heardText").value.trim();
  if (tooLong(prefix)) return show("Shorten the draft before continuing.");
  const next = { ...reviewMoment, preview: null, review: true, prefix };
  clearHeard();
  listen(next);
};
$("submitHeard").onclick = () => {
  const text = $("heardText").value.trim();
  if (!reviewMoment || closed) return;
  if (!text) return dismissReview();
  if (tooLong(text)) return show("Shorten the draft to " + saved.questionChars + " characters. Nothing sent.");
  const moment = reviewMoment;
  clearHeard();
  ask(text, moment, moment.preview);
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
function coordinate(action, query = "") {
  if (reviewMoment || closed) return;
  if (info.kind === "video" && playing && ["side", "read_aloud"].includes(action)) control("pause");
  post({ op: "coordinate", action, query, epoch });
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
  retireSubmission();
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
    /^(?:resume|continue) (?:the |your )?(?:speech|answer|response|reply|speaking|reading|read[ -]aloud),? yeah$/,
    /^read (?:all|it all|the rest|the whole answer)$/,
    /^(?:stop speaking|(?:say|read) (?:it|that) again|repeat (?:that|yourself))$/,
    /^(?:repeat|replay) (?:the |your )?(?:whole |last )?(?:answer|response|reply)$/,
    /^(?:repeat|replay|say|read) (?:the |your |that )?last (?:(?:one|two|three|[1-3]) )?(?:sentences?|lines?|part|phrases?)(?: again)?$/,
    /^(?:repeat|replay|read) (?:the )?(?:part|bit|sentence|section) (?:about|on|with) .+$/,
  ].some((pattern) => pattern.test(command));
}
function displayedReview() {
  return !document.hidden && visibleReview && visibleReview.text === $("answer").textContent
    ? visibleReview : null;
}
function acknowledgeReview() {
  const shown = displayedReview();
  if (shown) post({ op: "review_shown", epoch, review: shown.id });
}
function ask(spoken, origin = null, preview = null) {
  if (closed || !session || reviewMoment) return;
  const isVoice = typeof spoken === "string";
  const submitted = (isVoice ? spoken : $("question").value).trim();
  if (!submitted) return dismissReview();
  if (privacyPause(submitted)) return finish("Invitation ended · capture off");
  if (tooLong(submitted)) return show("Shorten the question to " + saved.questionChars + " characters. Nothing sent.");
  const shown = displayedReview();
  const review = shown && (!isVoice || preview === shown) ? shown.id : null;
  retireSubmission();
  const frame = takeFrame();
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
  const phrase = withoutAddress(submitted)
    .toLowerCase()
    .replaceAll("’", "'")
    .replace(/^please /, "")
    .replace(/[.!?]+$/, "");
  if (speechControl(phrase)) {
    if (!isVoice) $("question").value = "";
    return playback(submitted);
  }
  if (practiceCommand(submitted, phrase, isVoice, origin)) return;
  // Let the shared host decide whether this is an aside before interrupting
  // the primary stream, changing its question or requesting page evidence.
  const id = ++serial;
  const mode = $("mode").value || "follow";
  submission = {
    id, submitted, isVoice, origin, phrase, review, epoch, mode, frame,
    previousMode: mode === "teach" ? priorMode : mode, phase: "interpret",
  };
  post({ op: "coordinate", action: "interpret", query: submitted, epoch, id, mode, review,
    ...(origin && { voiceAt: origin.at }) });
}
function sendQuestion(turn, details) {
  answerId = turn.id;
  submission = { ...turn, phase: "answer" };
  post({
    op: "ask", id: turn.id, question: turn.submitted,
    ...(turn.origin && { voiceAt: turn.origin.at }),
    mode: turn.mode, epoch: turn.epoch, ...details,
  });
}
function ordinary(turn, local = false) {
  const { id, submitted, isVoice, phrase, frame } = turn;
  if (!isVoice && $("question").value.trim() !== submitted) {
    answerId = null;
    return dismissReview();
  }
  question = submitted;
  cancel({ replace: true, id });
  if (local) return sendQuestion(turn, { review: turn.review });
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
  const teaching =
    turn.mode === "teach" ||
    /^(?:hang on|hold on|wait)[,!. ]+.+|^(?:teach me|can you teach me|let's take a detour|before we (?:continue|move on))\b/.test(
      phrase,
    );
  if (
    /^(where (were we|did we (leave off|get to|stop))|what was my (last |open )?question)$/.test(
      phrase,
    )
  ) {
    if (point) renderPoint(point, true);
    const recap = point && !point.revised
      ? point.location + " · You asked “" + point.question + "”"
      : saved.saved != null
        ? "Last time · " + (saved.heading || clock(saved.saved))
        : "No earlier return point here.";
    const summary = $("topicDetails").textContent;
    $("answer").textContent = summary ? recap + "\n\nLocal summary\n" + summary : recap;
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
  submission = { ...turn, phase: "evidence", teaching };
  show("Checking the current moment…");
  source.postMessage({
    op: "evidence",
    request: id,
    previous: frame === "previous",
    textOnly: frame === "text",
  });
}
function listen(append = null) {
  if (!session || closed || reviewMoment) return;
  clearHeard();
  if (info.kind === "video") control("pause");
  setMic("off");
  micMode = "once";
  $("micState").textContent = "Starting microphone for one question...";
  show(dictatePrompt);
  post({ op: "dictate", ...(append?.review && { voiceAt: append.at }) });
  if (append?.review && !closed) appendMoment = append;
}
source.onMessage.addListener((msg) => {
  if (closed) return;
  if (!session && msg.op !== "source" && msg.op !== "end") return;
  if (msg.op === "control" || (msg.op === "error" && msg.request == null)) {
    if (playerRequest === null || msg.controlId !== playerRequest) return;
    playerRequest = null;
  }
  switch (msg.op) {
    case "source":
      if (host) return;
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
      if (recordingMoment || appendMoment) setMic("off");
      seeking = true;
      renderTopics();
      $("pointAnswer").textContent = "";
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
      seeking = false;
      if (epoch !== msg.epoch) {
        if (recordingMoment || appendMoment) setMic("off");
        epoch = msg.epoch;
        renderTopics();
        clearHeard();
        captions.length = 0;
        voiceHints = "";
        cancel({ tasks: true });
        show("Position changed · ready");
      }
      pos = msg.at;
      if (point) renderExplanation();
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
      const moment = recordingMoment || appendMoment || reviewMoment || submission?.origin;
      // Permit only the short advance needed for the automatic pause.
      // Keep the earlier sampled position for evidence and the return point.
      if (moment?.pausing && pos >= moment.at && pos - moment.at <= 2 * (msg.rate || 1)) {
        moment.pos = pos;
        moment.pausing = playing;
      }
      if (
        moment &&
        ((playing && !moment.pausing) ||
          moment.epoch !== epoch ||
          moment.pos !== pos ||
          moment.chapter !== chapter)
      ) {
        if (recordingMoment || appendMoment) setMic("off");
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
      if (!submission && answerId === null && !$("status").textContent.startsWith("Microphone"))
        show(msg.text);
      break;
    case "error":
      if (msg.request != null &&
          (submission?.phase !== "evidence" || msg.request !== submission.id)) break;
      if (msg.request != null || recordingMoment) dismissReview();
      show(msg.text);
      break;
    case "evidence": {
      if (submission?.phase !== "evidence" || submission.id !== msg.request) break;
      const { frame, teaching, previousMode } = submission;
      if (msg.epoch !== submission.epoch) {
        dismissReview();
        show("The source changed. Please ask again.");
        break;
      }
      const at = submission.origin?.at ?? pos;
      const newer = submission.origin && msg.image &&
        (!Number.isFinite(msg.frameAt) || Math.round(msg.frameAt * 1000) > Math.round(at * 1000));
      if (["current", "previous"].includes(frame) && (!msg.image || newer)) {
        dismissReview();
        show(
          frame === "previous"
            ? "No preceding frame. Scrub back and ask again."
            : "This frame is unavailable. Try text only.",
        );
        break;
      }
      sendQuestion(submission, {
        detour: teaching,
        previousMode,
        textOnly: frame === "text",
        image: frame === "text" || newer ? "" : msg.image || "",
        useFrame: ["current", "previous"].includes(frame),
        frameAt: msg.frameAt,
        passage: transcriptAt(transcript, at),
      });
      break;
    }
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
function startSession(msg) {
  if (
    msg?.op !== "ready" || msg.reviewAck !== true || msg.coordination !== true ||
    !Number.isSafeInteger(msg.questionChars) || msg.questionChars <= 0 ||
    typeof msg.session !== "string" || !msg.session.trim() ||
    !Array.isArray(msg.bookmarks) || !Array.isArray(msg.questions)
  ) return finish(upgradeNotice);
  clearTimeout(connectTimer);
  session = msg.session;
  setWakePhrase(msg.wakePhrase);
  $("lookup").hidden = !msg.lookup;
  $("pair").hidden = !msg.paired;
  $("provider").textContent = msg.planModel
    ? "Using ChatGPT plan · " + msg.planModel + " · Text only unless you select a frame for this turn."
    : "Local discussion";
  $("usage").hidden = !msg.planModel;
  $("planUsage").hidden = true;
  $("preload").disabled = !!msg.planModel;
  if (msg.planModel) {
    $("evidence").value = "text";
    $("evidence").querySelector('[value="auto"]').disabled = true;
    $("develop").textContent = "Send these sources to ChatGPT for a draft";
  }
  $("preload").checked = !!msg.preload;
  saved = msg;
  $("quickHere").hidden = !msg.quickPractice;
  renderDetour(msg.detour);
  renderPoint(msg.return_point, true);
  renderTopics(msg.topics, true);
  listMarks();
  $("active").hidden = $("input").hidden = $("end").hidden = false;
  if (msg.revised)
    $("answer").textContent =
      info.kind === "article"
        ? "The article changed or its version could not be verified. Check the current section."
        : "The video version changed. Check the current position.";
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
$("follow").onclick = () => {
  if (closed || host || !info) return;
  $("invite").hidden = true;
  show("Connecting to the local assistant…");
  try {
    host = chrome.runtime.connectNative("org.personal.study_along");
  } catch {
    return finish(upgradeNotice);
  }
  // Check compatibility before disclosing the source or invitation choices.
  let awaitingHost = true;
  connectTimer = setTimeout(() => {
    if (!session) finish(upgradeNotice);
  }, 45000);
  function sendHandshake(message) {
    try {
      host.postMessage(message);
    } catch {
      finish(upgradeNotice);
    }
  }
  host.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError;
    const connected = !!session;
    host = null;
    session = null;
    if (closed) return;
    if (!connected) return finish(upgradeNotice);
    finish(error
      ? "Local bridge unavailable. Check your Study Along installation."
      : "Local session ended");
  });
  host.onMessage.addListener(function receive(msg) {
    if (!session) {
      if (closed) return;
      if (awaitingHost) {
        if (msg?.op !== "hello" || msg.reviewAck !== true || msg.spokenDraft !== true)
          return finish(upgradeNotice);
        awaitingHost = false;
        return sendHandshake({ op: "open", source: info, planAware: true, archive: $("archive").checked });
      }
      if (msg?.op === "error" || msg?.op === "ended") return finish(msg.text || upgradeNotice);
      return startSession(msg);
    }
    if (msg.op === "hello" || msg.op === "ready") return;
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
    if (msg.op === "usage") {
      $("usageSummary").textContent = msg.summary;
      $("usageRows").textContent = msg.details;
      $("planUsage").hidden = false;
      return;
    }
    // Saving can cross a new mic command. The new listener uses the saved
    // phrase, but only its own command may change the listening indicator.
    if (msg.op === "audio_saved" && audioSaveId && msg.commandId === audioSaveId) {
      setWakePhrase(msg.wakePhrase);
      audioSaveId = null;
    }
    if (msg.op === "mic" || msg.op === "audio_saved") {
      if (msg.listenerId != null && msg.listenerId !== listenerId) return;
      if (msg.signalId != null && (msg.key === "ready" || msg.key === "onset")) {
        if (!Number.isSafeInteger(msg.signalId) || msg.signalId <= lastMicSignal ||
            !Number.isSafeInteger(msg.commandId) || msg.commandId < listenerId ||
            msg.commandId > commandId) return;
        lastMicSignal = msg.signalId;
      }
      if (msg.stateOnly || msg.commandId !== commandId) return applyMicState(msg);
    }
    if (msg.op === "ordinary" || msg.op === "interpreted") {
      if (submission?.phase !== "interpret" || msg.id !== submission.id) return;
      const deferred = submission.deferred || [];
      delete submission.deferred;
      if (msg.op === "ordinary") return ordinary(submission, msg.local === true);
      if (!submission.isVoice && $("question").value.trim() === submission.submitted)
        $("question").value = "";
      retireSubmission();
      for (const reply of deferred) receive(reply);
      return;
    }
    if (msg.op === "error" && submission?.phase === "interpret" && msg.id === submission.id) {
      retireSubmission();
      return show(msg.text);
    }
    // A playback or mic command can cross a local preview or save acknowledgement.
    // Only the matching practice command can update that card.
    const practiceReply = msg.commandId != null && msg.commandId === guided?.commandId &&
      (msg.op === "guided" || msg.op === "error");
    if (msg.id != null || ["answer", "token", "context"].includes(msg.op) || msg.asked) {
      if (answerId === null || msg.id !== answerId) return;
      // The new words may be a side question. Hold primary output until we
      // know whether to keep that stream or discard it for a replacement.
      if (submission?.phase === "interpret") {
        (submission.deferred ??= []).push(msg);
        return;
      }
    } else if (msg.commandId != null) {
      if (msg.commandId !== commandId && !practiceReply) return;
    } else if (session && commandId && ["status", "error", "dropped", "audio_saved"].includes(msg.op)) return;
    globalThis.studyHandoff?.receive(msg);
    if (msg.op === "guided" && practiceReply) {
      if (msg.stage === "preview") return previewPractice(msg);
      if (msg.stage === "saved" && guided?.key === msg.key && guided.receipt === msg.review) {
        clearGuided();
        guided = {};
        practiceStage(null, "Review saved · " + msg.topic,
          "Mastery " + msg.mastery + "/5 · Next review " + new Date(msg.due).toLocaleString());
        show("Review saved · choose Back to lesson to resume");
      }
      return;
    }
    if (msg.op === "task") renderTask(msg);
    if (msg.op === "review_lookup") reviewLookup(msg.query);
    if (msg.op === "task_error") show(msg.text);
    if (msg.op === "dropped") {
      clearGuided();
      answerId = null;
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
      $("wakePhrase").disabled = !msg.wake;
      $("wakePhrase").value = msg.wake || wakePhrase;
      $("audioStatus").textContent = "Shared with desktop. Saving stops this turn and mic.";
    }
    if (msg.op === "audio_saved") {
      $("wakePhrase").value = wakePhrase;
      clearGuided();
      micOff();
      retireSubmission();
      answerId = null;
      $("audioStatus").textContent = "Saved. Select a listening mode to resume.";
      show("Audio saved · mic off");
    }
    if (msg.op === "audio_error") $("audioStatus").textContent = msg.text;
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
      control("detour", pin.replay_at, pin.anchor, { id: pin.id, rate: pin.rate });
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
    if (msg.op === "topics" && !seeking && msg.epoch === epoch) renderTopics(msg.topics);
    if (msg.op === "point") {
      renderPoint(msg.point);
      if (msg.action === "ignore") $("point").hidden = true;
      if (msg.text) show(msg.text);
    }
    if (msg.op === "token") {
      $("answer").textContent += msg.text;
      $("answer").scrollTop = $("answer").scrollHeight;
    }
    if (msg.op === "context") {
      $("answer").textContent = "";
      $("speechStatus").textContent = "";
      $("context").textContent = msg.text;
    }
    if (msg.op === "read_aloud") $("speak").checked = msg.enabled === true;
    if (msg.op === "answer") {
      const current = submission?.phase === "answer" && submission.id === msg.id;
      answerId = null;
      if (msg.guided) return showPracticeReply(msg);
      if (msg.review && !current) return;
      $("answer").textContent = msg.text;
      // Only a preview actually displayed for this submission can supply a
      // decision token. Interpretation never supplies or changes that token.
      visibleReview = current && msg.review ? { id: msg.review, text: msg.text } : null;
      if (current) submission = null;
      if (!submission && $("question").value.trim() === question) $("question").value = "";
      show(
        msg.guide
          ? "Athena guide · session only"
          : msg.preference
          ? (msg.instant ? "Answered locally" : "Conversation settings")
          : msg.draft
            ? saved?.planModel
              ? "ChatGPT draft · session only"
              : "Local draft · session only"
            : "Discussion saved locally",
      );
      if (visibleReview) {
        if (document.hidden)
          document.addEventListener("visibilitychange", acknowledgeReview, { once: true });
        else acknowledgeReview();
      }
    }
    if (msg.op === "mic" && !reviewMoment) {
      if (micMode === "off" || msg.commandId !== commandId ||
          !Number.isSafeInteger(msg.utterance)) return;
      if (msg.key === "onset" && msg.utterance <= lastUtterance) return;
      if (["voice", "decoding", "empty", "resumed", "holding", "discarded", "parked"].includes(msg.key) &&
          msg.utterance !== recordingMoment?.utterance) return;
      if (["failed", "ready"].includes(msg.key) &&
          msg.utterance !== (recordingMoment?.utterance ?? 0)) return;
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
      if (msg.mode === "off") micOff();
      else showMicIdle(msg.key === "voice" || msg.text === "follow");
      if (msg.key === "onset") {
        clearHeard();
        if (recordingMoment) takeFrame();
        lastUtterance = msg.utterance;
        // The listener stamps the preview at onset, before either message
        // queue. A later display or a corrected draft cannot add permission.
        const shown = displayedReview();
        const preview = shown && msg.review === shown.id ? shown : null;
        recordingMoment = {
          epoch, chapter, preview, pos, at: msg.at ?? pos, pausing: !!playing,
          exercise: guided?.stage === "exercise" && !guided.pending ? guided.key : null,
          review: $("reviewSpeech").checked, ...appendMoment,
          utterance: msg.utterance, follow: msg.text === "follow",
        };
        appendMoment = null;
        if (submission && submission.phase !== "answer") retireSubmission();
        if (info.kind === "video") control("pause");
        $("micState").textContent = "Mic on - listening...";
      }
      if (msg.key === "decoding")
        $("micState").textContent = "Transcribing locally...";
      if (msg.key === "holding" || msg.key === "resumed")
        $("micState").textContent = "Still listening · say “I'm done, go ahead” to send";
      if (msg.key === "ready") recordingMoment = null;
      if (["failed", "empty", "discarded"].includes(msg.key)) {
        recordingMoment = null;
        appendMoment = null;
        retireSubmission();
        takeFrame();
        if (msg.key === "failed") show(msg.text);
        if (msg.key === "discarded") show(msg.text || "Voice draft discarded");
      }
      if (msg.key === "voice" || msg.key === "parked") {
        hear(msg);
      }
    }
    if (msg.op === "sound_error" || msg.op === "playback") {
      $("speechStatus").textContent = msg.text;
      if (msg.asked) {
        answerId = null;
        retireSubmission();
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
      if (msg.op === "error") {
        if (guided?.pending && (msg.id != null || practiceReply)) practicePending(null, msg.text);
        if (msg.id != null) {
          answerId = null;
          const recover = msg.recover && submission?.origin && submission.id === msg.id;
          const turn = submission;
          retireSubmission();
          if (recover && !recordingMoment)
            reviewVoice(turn.submitted, { ...turn.origin, preview: null }, msg.text);
        } else dismissReview();
      }
    }
  });
  sendHandshake({ op: "hello", reviewAck: true, spokenDraft: true });
};
$("ask").onclick = ask;
$("mic").onclick = listen;
$("cancel").onclick = () => {
  if (closed || !session) return;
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
