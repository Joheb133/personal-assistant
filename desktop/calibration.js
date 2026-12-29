"use strict";

function installCalibration(dialog) {
  const panel = make("section");
  panel.id = "calibration";
  panel.hidden = true;
  panel.setAttribute("aria-label", "Compare speech");
  panel.innerHTML = `
    <div id="sampleInput"></div>
    <label>Choose a line to read when Recording appears
      <select id="samplePrompt" aria-describedby="sampleHelp"></select>
    </label>
    <small id="sampleHelp"></small>
    <div id="sampleExperiment" hidden>
      <label><input id="sampleRecovery" type="checkbox" aria-describedby="sampleCaution">
        Try experimental recovery if the words don’t match</label>
      <small id="sampleCaution">Offline only. Similar names can give false matches.
        This test can’t activate Athena.</small>
    </div>
    <div class="row">
      <span role="status" id="sampleStatus"></span>
      <button id="sampleCancel" hidden>Cancel</button>
      <button id="sampleRecord" class="primary">Record</button>
    </div>
    <div id="sampleRows"></div>
    <p id="sampleWake" role="status"></p>
    <small id="sampleKey" hidden>Word edits ignore case and punctuation. Times include loading each
      model locally. Applied spellings go to Whisper.</small>
    <small>All models use the same local clip. Audio and transcripts stay out of chat and are never saved.
      Leaving this tab clears the test. Your settings stay the same.</small>`;
  dialog.querySelector(".audioBody").append(panel);
  $("audioCompare").prepend(glyph("audio-lines"));
  const prompt = $("samplePrompt");
  const phrases = ["Athena", "Hey Athena"];
  const wakeTarget = () => phrases.includes(prompt.value) ? prompt.value : null;
  const recovery = $("sampleRecovery");
  const record = $("sampleRecord");
  const cancel = $("sampleCancel");
  const status = $("sampleStatus");
  const rows = $("sampleRows");
  let saved, request, interval, duration;

  function match(text) {
    const words = (value) => value.toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
    const expected = words(prompt.value);
    let distance = Array.from({ length: expected.length + 1 }, (_, i) => i);
    for (const word of words(text)) {
      const next = [distance[0] + 1];
      expected.forEach((target, i) => {
        next.push(Math.min(next[i] + 1, distance[i + 1] + 1, distance[i] + (target !== word)));
      });
      distance = next;
    }
    const edits = distance.at(-1);
    return edits ? edits + (edits === 1 ? " word edit" : " word edits") : "Exact words";
  }
  function finish(message) {
    clearInterval(interval);
    request = null;
    status.textContent = message;
    status.classList.remove("recording");
    prompt.disabled = recovery.disabled = record.disabled = false;
    record.hidden = false;
    record.textContent = message ? "Try again" : "Record";
    cancel.hidden = true;
  }
  function clear(message = "") {
    if (request) perform("calibrate", { op: "cancel", request });
    finish(message);
    rows.replaceChildren();
    $("sampleKey").hidden = true;
    $("sampleWake").textContent = "";
  }
  function leave() {
    if (!panel.hidden && (request || rows.childElementCount)) clear("Test cleared.");
  }
  window.addEventListener("blur", leave);
  window.addEventListener("pagehide", leave);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) leave();
  });
  cancel.onclick = () => clear("Cancelled.");
  recovery.onchange = () => clear();
  prompt.onchange = () => {
    clear();
    const phrase = wakeTarget();
    $("sampleExperiment").hidden = !phrase;
    if (!phrase) recovery.checked = false;
    $("sampleHelp").textContent = phrase
      ? "Up to 3 seconds. Say it alone, then stop. " +
        (phrase === "Athena" ? "The Athena preset also accepts “Hey Athena”." : "This check requires “Hey”.")
      : "Up to 8 seconds. " +
        (prompt.value === saved.wake
          ? "Say it alone. This compares transcripts only."
          : "Speak naturally, then stop to compare.");
  };
  record.onclick = () => {
    if (request) {
      record.disabled = true;
      perform("calibrate", { op: "stop", request });
      return;
    }
    if (!dialog.open || panel.hidden || !ready) return;
    clear();
    if (pending || $("question").value.trim()) return finish("Finish your draft first.");
    request = ++sequence;
    prompt.disabled = recovery.disabled = true;
    record.hidden = true;
    cancel.hidden = false;
    status.textContent = "Opening microphone…";
    perform("calibrate", {
      op: "start",
      request,
      input: saved.input,
      channel: saved.channel,
      wake: wakeTarget(),
      experimental: recovery.checked,
    });
  };
  function receive(packet) {
    if (!dialog.open || panel.hidden || !request || request !== packet.request) return;
    if (packet.error) return clear(packet.error);
    if (packet.stage === "cancelled") return clear("Test cancelled. Keep Athena in focus.");
    if (packet.stage === "recording") {
      status.classList.add("recording");
      const until = performance.now() + packet.seconds * 1000;
      const tick = () => {
        const left = Math.max(0, Math.ceil((until - performance.now()) / 1000));
        const label = left ? "● Recording · " + left + " s left" : "Stopping microphone…";
        if (status.textContent !== label) status.textContent = label;
      };
      tick();
      interval = setInterval(tick, 250);
      record.hidden = false;
      record.textContent = "Stop & compare";
    } else if (packet.stage === "comparing") {
      clearInterval(interval);
      status.classList.remove("recording");
      record.hidden = true;
      duration = packet.seconds.toFixed(1) + " s clip";
      status.textContent = "Mic off · Comparing " + duration + "…";
    } else if (packet.stage === "result") {
      const { name, text, unavailable, ms } = packet.row;
      const row = make("div");
      const head = make("div", "row");
      const summary = unavailable
        ? "Unavailable locally"
        : (text ? match(text) : "No words") + " · " + (ms < 1000 ? ms + " ms" : (ms / 1000).toFixed(2) + " s");
      head.append(make("b", "", name), make("span", "", summary));
      row.append(head);
      if (text) row.append(make("p", "", text));
      rows.append(row);
      $("sampleKey").hidden = false;
    } else if (packet.stage === "wake") {
      const wake = packet.wake;
      const outcome = {
        unavailable: "Experimental check unavailable.",
        skipped: "Transcript ineligible for experimental recovery.",
        recovered: "Experimental check recovered a match.",
        miss: "Experimental check found no match.",
      };
      $("sampleWake").textContent = wake
        ? "Offline wake check · " + wake.model + " · " +
          (wake.exact ? "Exact match." : "No exact match.") +
          (wake.recovery ? " " + outcome[wake.recovery] : "")
        : "Offline wake check unavailable for the selected recogniser.";
    } else if (packet.stage === "done") {
      finish("Mic off · " + duration);
    }
  }
  return {
    receive,
    saved(input, channel, wake) {
      saved = { input, channel, wake };
    },
    show(visible) {
      $("audioCompare").setAttribute("aria-pressed", String(visible));
      if (visible === !panel.hidden) return;
      clear();
      recovery.checked = false;
      panel.hidden = !visible;
      prompt.replaceChildren();
      $("sampleInput").textContent = "";
      if (!visible) return;
      $("sampleInput").textContent = "Saved input · " + saved.input + " · Channel " + saved.channel;
      const current = phrases.find((phrase) => phrase.toLowerCase() === saved.wake.toLowerCase());
      for (const line of [
        current || saved.wake,
        ...phrases.filter((phrase) => phrase !== current),
        "Can you explain why the Moon has phases?",
        "Pause the lesson and quiz me on photosynthesis.",
        "How does angular momentum change when a skater spins faster?",
      ]) prompt.add(new Option(line, line));
      prompt.onchange();
    },
  };
}
