"use strict";

// The renderer holds only the visible page. Every transition uses the Python
// view ID, so a response from a closed review cannot populate a new one.
function setupLessonHistory() {
  const panel = $("lesson");
  const content = $("lessonContent");
  const actions = $("lessonActions");
  const confirm = $("lessonConfirm");
  const modes = {
    manual: "Saved subjects only",
    pilot: "Review new tasks",
    private: "Private · no excerpts",
  };
  let request, token;

  function button(label, icon, click, style = "subtle") {
    const control = make("button", style, label);
    if (icon) control.prepend(glyph(icon));
    control.onclick = click;
    return control;
  }
  function status(packet) {
    const pending = packet.lessonReminder;
    $("reminderBadge").hidden = !pending;
    $("lessonMode").textContent = pending
      ? "Review tomorrow’s task"
      : packet.memoryPaused
        ? "Discussion memory paused"
        : modes[packet.lessonMode] || modes.manual;
    $("manageEvidence").classList.toggle("pending", !!pending);
    $("lessonInterrupt").hidden = !(packet.busy || packet.display);
  }
  function clear() {
    confirm.close();
    $("applyLessonChange").onclick = null;
    content.replaceChildren();
    actions.replaceChildren();
    $("material").textContent = "";
    $("share").checked = $("questions").checked = false;
    $("share").onchange = $("begin").onclick = null;
    $("lessonPreview").hidden = true;
    $("lessonNotice").textContent = "";
    panel.removeAttribute("aria-busy");
  }
  function dismiss() {
    token = request = null;
    clear();
    panel.close();
  }
  function open(id) {
    if (!ready) return;
    dismiss();
    request = ++sequence;
    perform("preview", { request, ...(id ? { id } : { options: true }) });
  }
  function send(action, fields = {}) {
    if (!token || panel.hasAttribute("aria-busy")) return;
    panel.setAttribute("aria-busy", "true");
    perform("evidence", { id: token, action, ...fields });
  }
  function ask(title, scope, label, apply) {
    $("confirmHeading").textContent = title;
    $("confirmScope").textContent = scope;
    $("applyLessonChange").textContent = label;
    $("applyLessonChange").onclick = () => {
      confirm.close();
      apply();
    };
    confirm.showModal();
  }
  function unavailable(data) {
    if (data.paused)
      return "Discussion memory is paused for this vault. Say “resume memory” to allow selection.";
    if (data.mode === "private")
      return "Private mode blocks new excerpts. You can still review saved lessons.";
    return "To add excerpts, submit a discussion without attachments or related notes. Review voice drafts before sending.";
  }
  function options(data) {
    $("lessonHeading").textContent = "Lesson evidence";
    if (data.reminder) {
      content.append(button("Review tomorrow’s task", "calendar-days", () => send("review"), "primary"));
    }
    content.append(
      make("p", "", "Choose what you can review in this session. Nothing is saved automatically."),
    );
    const group = make("div", "modeChoices");
    group.setAttribute("role", "group");
    group.setAttribute("aria-label", "Discussion excerpts");
    for (const [mode, label] of Object.entries(modes)) {
      const current = mode === data.mode;
      const choice = button(
        label,
        current ? "circle-check" : "circle",
        () => {
          if (current) return;
          if ([mode, data.mode].includes("private")) {
            ask(
              "Start a fresh session?",
              "Switching clears the current chat and drafts and turns off the microphone. Private mode blocks new discussion excerpts. Explicit saves and model requests still work.",
              "Start fresh",
              () => send("mode", { mode, confirmed: true }),
            );
          } else send("mode", { mode });
        },
        "modeChoice",
      );
      choice.setAttribute("aria-pressed", String(current));
      choice.disabled = mode === "pilot" && data.paused;
      group.append(choice);
    }
    content.append(
      group,
      make(
        "p",
        "",
        data.paused || data.mode === "private"
          ? unavailable(data)
          : data.mode === "pilot"
            ? "After your explanation, try “I want to learn about caching tomorrow, can you add that to my vault?” Then return here to review the task and excerpts."
            : "Choose a saved subject to inspect its history or attach words from your last discussion.",
      ),
      button("Choose a saved subject", "book-open", () => {
        library();
        $("query").focus();
      }),
    );
  }
  function preview(data) {
    $("lessonHeading").textContent = "Review lesson";
    $("lessonPreview").hidden = false;
    content.append(make("span", "lessonMeta", data.caption));
    $("material").textContent = data.text;
    $("material").scrollTop = 0;
    const tools = make("div", "lessonTools");
    if (data.history) tools.append(button("History", "history", () => send("history")));
    if (data.attach) tools.append(button("Use last discussion", "text-select", () => send("review")));
    actions.append(tools);
    if (!data.attach) actions.append(make("p", "", unavailable(data)));
    if (data.history) {
      const edit = make("details", "withdraw");
      edit.append(make("summary", "", "Resolve or remove evidence"));
      const choices = make("div", "lessonTools");
      for (const [action, label, scope, enabled] of [
        [
          "resolve",
          "Mark resolved",
          "Remove all saved questions and feedback and record that the question is resolved.",
          data.question || data.feedback,
        ],
        [
          "forget_feedback",
          "Remove feedback",
          "Remove tutor feedback from every saved discussion.",
          data.feedback,
        ],
        [
          "forget_question",
          "Remove questions",
          "Remove questions and associated feedback from every saved discussion.",
          data.question,
        ],
        ["remove", "Remove context", "Remove the entire lesson history for this subject.", true],
      ]) {
        if (enabled)
          choices.append(
            button(label, null, () =>
              ask(
                label + "?",
                scope +
                  " Dependent summaries and queued work will be retired. The note, reminder and formal reviews stay.",
                label,
                () => send(action, { confirmed: true }),
              ),
            ),
          );
      }
      edit.append(choices);
      actions.append(edit);
    }
    $("opening").hidden = !data.available;
    if (!data.available) {
      actions.append(make("p", "", "Attach an explanation to start a lesson from this note."));
      return;
    }
    $("sharing").hidden = !data.model;
    $("localOpening").hidden = !data.model;
    $("sharing").querySelector("span").textContent =
      "Send only this preview once to " + (data.cloud ? "ChatGPT · " + data.model : "the local model");
    const questions = $("questions");
    questions.checked = !!data.questions;
    questions.parentElement.hidden = true;
    $("share").onchange = () => {
      questions.parentElement.hidden = !$("share").checked || !data.questions;
    };
    $("begin").onclick = () => {
      if (panel.hasAttribute("aria-busy")) return;
      const share = !!data.model && $("share").checked;
      perform("begin", { id: token, share, questions: share && questions.checked });
      visit("home");
    };
  }
  function history(data) {
    $("lessonHeading").textContent = "Local history";
    content.append(
      make("strong", "lessonTarget", data.title),
      make("p", "", "Analysis · " + data.status + ". Only the lesson preview can be shared."),
    );
    const list = make("ol", "evidenceList");
    for (const entry of data.entries) {
      const [heading, ...lines] = entry.split("\n");
      const row = make("li");
      row.append(make("strong", "lessonMeta", heading), make("div", "", lines.join("\n")));
      list.append(row);
    }
    content.append(
      list,
      button("Back to preview", "arrow-left", () => send("back")),
    );
  }
  function excerpts(data) {
    $("lessonHeading").textContent = data.reminder ? "Review tomorrow’s task" : "Review excerpts";
    content.append(
      make("strong", "lessonTarget", data.title),
      make(
        "p",
        "",
        "Highlight a passage, then choose its role below. Only your selections will be saved locally.",
      ),
    );
    const selection = {};
    const chosen = make("div", "chosen");
    chosen.setAttribute("aria-live", "polite");
    const labels = {
      reasoning: "My explanation",
      question: "My open question",
      feedback: "Tutor feedback",
    };
    const update = make("select", "updateChoice");
    const footer = make("div", "lessonTools");
    const save = button(
      data.reminder ? "Save task and excerpts" : "Save selection",
      "check",
      () => {
        const fields = { selection, update: update.value || "save" };
        if (data.updating && ["save", "correct"].includes(fields.update)) {
          ask(
            "Replace all context?",
            "Remove every earlier selection, its analysis and dependent summaries. The note, reminder and formal reviews stay.",
            "Replace context",
            () => send("save", { ...fields, confirmed: true }),
          );
        } else send("save", fields);
      },
      "primary",
    );
    function refresh() {
      chosen.replaceChildren();
      for (const [field, label] of Object.entries(labels)) {
        if (!selection[field]) continue;
        const row = make("div");
        row.append(make("strong", "lessonMeta", label), make("div", "", selection[field]));
        chosen.append(row);
      }
      save.disabled = !selection.reasoning;
      $("lessonNotice").textContent = selection.reasoning ? "" : "Select your explanation to continue.";
    }
    function source(label, text, fields) {
      const box = make("textarea", "passage");
      box.readOnly = true;
      box.rows = 4;
      box.value = text;
      box.setAttribute("aria-label", label);
      const picks = make("div", "lessonTools");
      for (const field of fields) {
        picks.append(
          button(labels[field], "plus", () => {
            const value = box.value.slice(box.selectionStart, box.selectionEnd).trim();
            if (!value || Array.from(value).length > data.limits[field]) {
              $("lessonNotice").textContent =
                "Highlight up to " + data.limits[field] + " characters in " + label.toLowerCase() + ".";
              box.focus();
              return;
            }
            selection[field] = value;
            refresh();
          }),
        );
      }
      content.append(make("strong", "lessonMeta", label), box, picks);
    }
    source("Your discussion", data.words, ["reasoning", "question"]);
    if (data.tutor) source("Completed tutor reply", data.tutor, ["feedback"]);
    else content.append(make("p", "", "No completed tutor answer."));
    const bar = make("div", "row");
    bar.append(
      make("h4", "", "Selected excerpts"),
      button(
        "Clear selection",
        "x",
        () => {
          for (const key of Object.keys(selection)) delete selection[key];
          refresh();
        },
        "",
      ),
    );
    content.append(bar, chosen);
    if (data.updating) {
      const hint = make("p");
      const descriptions = {
        append: ["Add to history", "Keep earlier discussions and add your selection."],
        reconsider: [
          "I changed my mind",
          "Keep dated history. Your new view takes precedence. Earlier questions and feedback become historical.",
        ],
        correct: [
          "Correct an earlier explanation",
          "Replace all earlier selections and analysis with this correction.",
        ],
        save: [
          "Replace all context",
          "Remove all earlier selections and analysis. Keep this selection only.",
        ],
      };
      update.setAttribute("aria-label", "How to update this subject");
      for (const [key, [label]] of Object.entries(descriptions)) update.add(new Option(label, key));
      update.onchange = () => (hint.textContent = descriptions[update.value][1]);
      update.onchange();
      content.append(update, hint);
    }
    footer.append(
      button("Back", "arrow-left", () => send("back")),
      save,
    );
    content.append(footer);
    refresh();
  }
  function receive(packet) {
    if (page !== "lessons") return;
    if (packet.event === "lessonClosed") {
      if (request && packet.request === request) library();
      return;
    }
    if (packet.event === "lessonError") {
      if (!token || packet.id !== token) return;
      panel.removeAttribute("aria-busy");
      $("lessonNotice").textContent = packet.text;
      return;
    }
    if (!request || (token ? packet.previous !== token : packet.request !== request)) return;
    token = packet.id;
    clear();
    $("lessonNotice").textContent = packet.message || "";
    ({ options, preview, history, excerpts })[packet.view](packet);
    if (!panel.open) panel.showModal();
    $("lessonScroll").scrollTop = 0;
    $("lessonHeading").focus();
  }
  $("closeLesson").onclick = () => {
    library();
    $("query").focus();
  };
  $("cancelLessonChange").onclick = () => confirm.close();
  for (const link of all("[data-evidence]"))
    link.onclick = () => {
      if (page !== "lessons") visit("lessons");
      clearTimeout(debounce);
      open();
    };
  return { receive, open, status, dismiss };
}
