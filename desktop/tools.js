"use strict";

// Keep the composer available while a window is invited. Leaving this panel
// must also release shortcuts, pending samples, frame IDs and local previews.
function closeTools(notify = true) {
  if ($("toolPanel").hidden) return;
  if (notify) perform("tools", { op: "close" });
  $("toolPanel").hidden = true;
  $("advanced").setAttribute("aria-expanded", "false");
  $("targetWindow").replaceChildren();
  $("screenFrame").replaceChildren();
}

function installTools() {
  let tools = {},
    review,
    decoded = false,
    work,
    editing = false;
  const send = (op, data = {}) => perform("tools", { op, ...data });
  const capture = (op, data = {}) => send(op, { panel: tools.panel, ...data });
  const decide = (op, data = {}) => send(op, { id: review.id, ...data });
  const modal = $("toolReview");
  const content = $("reviewContent");
  const image = $("reviewImage");
  const accept = $("acceptReview");
  const topic = $("lookupTopic");

  function panel(windowMode) {
    visit("home");
    $("toolPanel").hidden = false;
    $("advanced").setAttribute("aria-expanded", "true");
    $("taskTab").setAttribute("aria-pressed", String(!windowMode));
    $("captureTab").setAttribute("aria-pressed", String(windowMode));
    $("captureTools").hidden = !windowMode;
    $("taskTools").hidden = windowMode;
  }
  $("advanced").onclick = () => {
    if (!$("toolPanel").hidden) return closeTools();
    panel(false);
    $("taskTab").focus();
  };
  $("closeTools").onclick = () => {
    closeTools();
    $("advanced").focus();
  };
  $("taskTab").onclick = () => {
    if (tools.panel) send("close");
    panel(false);
  };
  $("captureTab").onclick = () => send("open");
  $("listWindows").onclick = () => capture("list");
  $("targetWindow").onchange = () => {
    capture("deselect");
    updateButtons();
  };
  $("clearScreen").onclick = () => capture("stop");
  $("screenKeys").onchange = () => capture("shortcuts", { on: $("screenKeys").checked });
  $("screenFrame").onchange = () => capture("frame", { id: $("screenFrame").value });
  for (const id of ["watch", "snapshot"])
    $(id).onclick = () => capture(id, { id: $("targetWindow").value });
  for (const id of ["watchFrames", "watchAudio", "watchText", "watchSeconds"]) {
    $(id).onchange = () => {
      updateButtons();
      capture("options", {
        frames: $("watchFrames").checked,
        audio: $("watchAudio").checked,
        transcript: $("watchText").checked,
        seconds: Number($("watchSeconds").value),
      });
    };
  }
  function updateButtons() {
    $("snapshot").disabled = !$("targetWindow").value;
    $("watch").disabled =
      $("snapshot").disabled || !["watchFrames", "watchAudio", "watchText"].some((id) => $(id).checked);
  }
  function choices(select, items, placeholder, selected = select.value) {
    select.replaceChildren(new Option(placeholder, ""));
    for (const item of items) select.add(new Option(item.label, item.id));
    if (items.some((item) => item.id === selected)) select.value = selected;
  }
  function render(packet) {
    const prior = tools;
    tools = packet;
    if (packet.panel && packet.panel !== prior.panel) {
      panel(true);
      $("toolPanel").scrollTop = 0;
    }
    if (!packet.panel && prior.panel && !$("captureTools").hidden) closeTools(false);
    $("captureInputs").hidden = !packet.enabled;
    $("noCapture").hidden = packet.enabled;
    $("clearScreen").hidden = !packet.active;
    $("captureStatus").hidden = !packet.active;
    $("captureStatus").textContent = [
      packet.screen,
      packet.selected ? "Frame selected" : "",
      packet.shortcuts ? "Shortcuts on" : "",
    ]
      .filter(Boolean)
      .join(" · ");
    $("watchFrames").checked = packet.frames;
    $("watchAudio").checked = packet.audio;
    $("watchText").checked = packet.transcript;
    $("watchSeconds").value = String(packet.seconds);
    $("screenKeys").checked = packet.shortcuts;
    if (packet.panel !== prior.panel || JSON.stringify(prior.windows) !== JSON.stringify(packet.windows))
      choices($("targetWindow"), packet.windows, "Choose a window");
    if (
      packet.selected !== prior.selected ||
      JSON.stringify(prior.attachments) !== JSON.stringify(packet.attachments)
    )
      choices($("screenFrame"), packet.attachments, "No attachment", packet.selected);
    updateButtons();
    document.querySelector('[data-task="pair"]').hidden = !packet.pair;
    document.querySelector('[data-task="review"]').hidden = !packet.research;
    renderWork(packet.work);
    if (review && !editing) enableReview();
  }

  for (const button of all("[data-task]"))
    button.onclick = () => send(button.dataset.task, { text: $("question").value });
  $("results").onclick = $("workDetails").onclick = () => send("results");
  $("dismissResult").onclick = () => send("dismiss", { id: work.id });
  $("readResult").onclick = () => send("read", { id: work.id });
  function renderWork(result) {
    if (JSON.stringify(work) === JSON.stringify(result)) return;
    work = result;
    $("resultText").textContent = result?.text || "";
    $("articles").replaceChildren();
    if (!result) return $("workResult").close();
    $("readResult").hidden = !result.readable;
    for (const [index, title] of result.sources.entries()) {
      const open = make("button", "", "Open [" + (index + 1) + "] " + title);
      open.onclick = () => send("article", { id: result.id, index });
      $("articles").append(open);
    }
    if (!$("workResult").open) $("workResult").showModal();
  }

  function enableReview() {
    const lookup = review.kind === "lookup";
    const allowed =
      decoded &&
      modal.matches(":modal") &&
      modal.contains(document.activeElement) &&
      document.hasFocus() &&
      !document.hidden &&
      tools.reviewed === review.id &&
      (!lookup || review.topic.length <= review.limit);
    accept.disabled = !allowed;
    if (allowed)
      $("reviewHint").textContent = lookup
        ? "You can also say “approve this search”."
        : "You can also say “use this once”.";
  }
  function acknowledgeTool() {
    if (!review || editing || !decoded) return;
    const id = review.id;
    requestAnimationFrame(() =>
      requestAnimationFrame(() => {
        if (
          review?.id !== id ||
          !modal.matches(":modal") ||
          !modal.contains(document.activeElement) ||
          document.hidden ||
          !document.hasFocus()
        ) return;
        const rect = content.getBoundingClientRect();
        if (
          !rect.height ||
          rect.bottom > innerHeight ||
          rect.top < 0 ||
          content.scrollTop + content.clientHeight < content.scrollHeight - 1 ||
          !modal.contains(document.elementFromPoint(rect.left + 5, rect.top + 5))
        )
          return;
        if (tools.reviewed !== id) {
          if (state.display === id && state.displayKind === review.kind) perform("shown", { id, kind: review.kind });
        } else enableReview();
      }),
    );
  }
  window.addEventListener("focus", acknowledgeTool);
  window.addEventListener("blur", () => {
    if (!editing) accept.disabled = true;
  });
  document.addEventListener("visibilitychange", acknowledgeTool);
  window.addEventListener("resize", acknowledgeTool);
  modal.onscroll = content.onscroll = acknowledgeTool;
  modal.onclose = () => {
    if (review && !modal.open) decide("cancel");
  };

  async function renderReview(packet) {
    decoded = false;
    accept.disabled = true;
    image.hidden = true;
    image.width = image.height = 0;
    $("reviewText").textContent = "";
    review = packet?.kind ? packet : null;
    editing = review?.kind === "lookup" && !review.topic;
    if (!editing) topic.value = "";
    if (!review) return modal.close();
    const lookup = review.kind === "lookup";
    $("reviewTitle").textContent = lookup ? "Review Wikipedia search" : "Review selected evidence";
    $("reviewScope").textContent = lookup
      ? "Only the public topic goes to English Wikipedia. The topic and up to three introductions go to " +
        review.recipient +
        ". No notes, frames or history."
      : "Only this question and excerpt go to " + review.recipient + ". No notes or history.";
    $("topicEditor").hidden = !editing;
    content.hidden = editing;
    $("editTopic").hidden = !lookup || editing;
    accept.textContent = editing ? "Review changes" : lookup ? "Search Wikipedia" : "Use this once";
    $("reviewText").textContent = lookup ? review.topic : review.question + "\n\n" + review.label;
    $("reviewHint").textContent =
      lookup && (editing || review.topic.length > review.limit)
        ? "Use a public topic up to " + review.limit + " characters."
        : "Check the full preview before approving.";
    if (!modal.open) modal.showModal();
    $("cancelReview").focus();
    content.scrollTop = 0;
    if (editing) {
      topic.maxLength = review.limit;
      topic.focus();
      topic.oninput();
      return;
    }
    if (packet.image) {
      try {
        const bitmap = await createImageBitmap(new Blob([Uint8Array.fromBase64(packet.image)]));
        try {
          if (review !== packet) return;
          image.width = bitmap.width;
          image.height = bitmap.height;
          image.getContext("2d").drawImage(bitmap, 0, 0);
          image.hidden = false;
        } finally {
          bitmap.close();
        }
      } catch {
        if (review === packet)
          $("reviewHint").textContent = "Couldn’t display the excerpt. Cancel and try again.";
        return;
      }
    }
    decoded = true;
    if (content.scrollHeight > content.clientHeight + 1)
      $("reviewHint").textContent = "Scroll to the end of the preview to enable approval.";
    acknowledgeTool();
  }
  $("cancelReview").onclick = () => decide("cancel");
  $("editTopic").onclick = () => {
    accept.disabled = true;
    topic.value = review.topic;
    decide("edit", { text: "" });
  };
  topic.oninput = () => {
    accept.disabled = !topic.value.trim() || topic.value.length > review.limit;
  };
  accept.onclick = () => {
    accept.disabled = true;
    if (editing) decide("edit", { text: topic.value });
    else decide(review.kind === "lookup" ? "search" : "use");
  };
  window.room.onEvent((packet) => {
    if (packet.event === "tools") render(packet);
    if (packet.event === "state" && packet.display === review?.id) acknowledgeTool();
    if (packet.event === "toolReview") renderReview(packet);
    if (packet.event === "reset" || packet.event === "offline") {
      tools = {};
      closeTools(false);
      renderReview(null);
      renderWork(null);
    }
  });
}
