"use strict";

function installAudioSettings() {
  const dialog = make("dialog");
  dialog.id = "audioSettings";
  dialog.setAttribute("aria-labelledby", "audioTitle");
  // Only static markup here. Device labels and user text go into native fields.
  dialog.innerHTML = `
    <div class="row">
      <h3 id="audioTitle">Audio settings</h3>
      <button id="audioStop" class="quiet" hidden>Stop mic &amp; work</button>
      <button id="audioClose" class="icon" aria-label="Close audio settings" autofocus></button>
    </div>
    <div class="audioViews" role="group" aria-label="Settings section">
      <button id="audioDevices" aria-controls="audioFields">Devices &amp; voice</button>
      <button id="audioConversation" aria-controls="audioSession">Conversation</button>
      <button id="audioCompare" aria-controls="calibration">Compare speech</button>
    </div>
    <div class="audioBody">
      <fieldset id="audioFields" aria-label="Devices and voice">
        <label>Microphone<select id="audioInput"></select></label>
        <label>Input channel<select id="audioChannel">
          <option value="Auto">Auto · louder channel</option>
          <option>1</option><option>2</option>
        </select></label>
        <label>Speech output<select id="audioOutput"></select></label>
        <label>Speaking voice<select id="audioVoice"></select></label>
        <label>Transcription<select id="audioRecognizer" aria-describedby="audioRecognitionHelp"></select>
          <small id="audioRecognitionHelp">Automatic tries Parakeet, then Whisper.</small>
        </label>
        <label>Pause before sending<select id="audioPause">
          <option value="Quick">Quick · 0.42 s</option>
          <option value="Natural">Natural · adaptive</option>
          <option value="Relaxed">Relaxed · 1.6 s</option>
        </select></label>
        <div class="audioWide" id="turboSetup" hidden>
          <button type="button" class="subtle" id="turboAction"></button>
          <small id="turboStatus" role="status"></small>
        </div>
        <div class="audioWide">
          <label for="audioWake">Wake phrase</label>
          <div class="wakeRow">
            <input id="audioWake" type="text" maxlength="32" autocomplete="off"
              placeholder="One to four words" aria-describedby="audioWakeHelp" />
            <button id="audioAthena">Athena</button><button id="audioJarvis">Hey Jarvis</button>
          </div>
          <small id="audioWakeHelp">Use one to four words with English letters and spaces.
            Say the phrase alone and wait for “Yes?”. Custom phrases use local transcription.</small>
        </div>
      </fieldset>
      <fieldset id="audioSession" aria-label="Conversation settings" hidden>
        <label for="audioTerms">Session spellings</label>
        <input id="audioTerms" type="text" maxlength="512" placeholder="e.g. Kepler, Io, Europa"
          autocomplete="off" aria-describedby="audioTermsHelp" />
        <small id="audioTermsHelp">Separate up to eight terms with commas, 32 characters each.
          Spellings use Turbo when selected, otherwise Whisper. Clear and apply to remove them, or press Esc to clear
          the entire session.</small>
        <label class="row">
          <span>Feedback<small>With Read aloud on, play a tone after 1.2 seconds of waiting.</small></span>
          <select id="audioCue"><option>Off</option><option>Tone</option></select>
        </label>
        <label class="row">
          <span>Preload on speech<small id="audioWarmHelp"></small></span>
          <input id="audioPreload" type="checkbox" class="switch" />
        </label>
      </fieldset>
    </div>
    <div class="audioFooter">
      <small id="audioScope"></small>
      <p role="status" id="audioResult"></p>
      <div class="row">
        <button id="audioRetry" class="subtle" hidden>Retry devices</button>
        <button id="audioTest" class="subtle">Save and test output</button>
        <button id="audioSave" class="primary">Save audio</button>
        <button id="audioApply" class="primary" hidden>Apply conversation settings</button>
      </div>
    </div>`;
  document.body.append(dialog);
  const calibration = installCalibration(dialog);
  $("audioClose").append(glyph("x"));
  $("audioDevices").prepend(glyph("headphones"));
  $("audioConversation").prepend(glyph("messages-square"));
  $("audioTest").prepend(glyph("volume-2"));

  const fields = {
    input: $("audioInput"),
    channel: $("audioChannel"),
    output: $("audioOutput"),
    voice: $("audioVoice"),
    recognizer: $("audioRecognizer"),
    pause: $("audioPause"),
    wake: $("audioWake"),
  };
  let request, available, testing, deviceError;
  const isTurbo = () => fields.recognizer.value === "Whisper Large v3 Turbo";
  let turbo;
  function transcription() {
    $("audioRecognitionHelp").textContent = isTurbo()
      ? "Local English · Vulkan GPU. Add session spellings in Conversation."
      : fields.recognizer.value === "Whisper"
        ? "Local English · CPU. Supports session spellings."
        : "Automatic tries Parakeet, then Whisper. Spellings use Whisper.";
    $("turboSetup").hidden = !isTurbo();
    if (!isTurbo()) return;
    const action = $("turboAction");
    const status = $("turboStatus");
    action.hidden = !turbo || !turbo.supported || (turbo.offline && !turbo.installed && !turbo.busy);
    if (!turbo) {
      status.textContent = "Checking local files…";
      return;
    }
    action.textContent = turbo.busy ? "Cancel setup"
      : turbo.offline ? "Check Turbo offline"
      : turbo.installed ? "Check & repair · download up to 1.67 GB" : "Download & set up · 1.67 GB";
    status.textContent = turbo.message || (!turbo.supported ? "Turbo requires Windows x64 with a Vulkan GPU."
      : turbo.installed ? "Files present. Athena checks them and the GPU when you start the mic."
      : turbo.offline ? "Downloads are off here. Set up Turbo from the regular desktop."
      : "Downloads the model from Hugging Face and Vulkan runtime from NuGet. Keep this dialog open.");
  }
  function cancelSetup() {
    if (turbo?.busy) perform("turboSetup", { op: "cancel" });
  }
  function selectRecognizer() {
    if (isTurbo()) {
      turbo = null;
      perform("turboSetup", { op: "status" });
    } else cancelSetup();
    controls();
  }
  function result(text, error = false) {
    $("audioResult").textContent = text;
    $("audioResult").classList.toggle("error", error);
  }
  function controls() {
    const busy = !!request;
    $("audioFields").disabled = $("audioTest").disabled = $("audioSave").disabled = busy || !available;
    transcription();
    if (isTurbo() && (!turbo?.installed || !turbo.supported || turbo.failed)) {
      $("audioTest").disabled = $("audioSave").disabled = true;
    }
    $("audioSession").disabled = $("audioApply").disabled = busy;
    $("audioDevices").disabled = $("audioConversation").disabled = busy;
    $("audioCompare").disabled = busy || !available || !!turbo?.busy;
    $("audioRetry").hidden = busy || available || $("audioFields").hidden;
    $("audioTest").hidden = $("audioSave").hidden = $("audioFields").hidden || !!deviceError;
  }
  function section(conversation, compare = false) {
    calibration.show(compare);
    dialog.querySelector(".audioFooter").hidden = compare;
    $("audioDevices").setAttribute("aria-pressed", String(!conversation && !compare));
    $("audioConversation").setAttribute("aria-pressed", String(conversation));
    $("audioFields").hidden = conversation || compare;
    $("audioSession").hidden = $("audioApply").hidden = !conversation;
    $("audioScope").textContent = conversation
      ? "Feedback and preload reset when you close Athena. Applying clears pending approvals."
      : (host.practice
          ? "Device and voice settings are shared. Your practice wake phrase is temporary."
          : "Shared with Study Along.") +
        " Saving stops the mic and current work and discards any speech draft.";
    dialog.querySelector(".audioBody").scrollTop = 0;
    result(conversation ? "" : deviceError, !!deviceError && !conversation);
    controls();
  }
  function send(action, data = {}) {
    request = ++sequence;
    testing = false;
    controls();
    result(action === "audioOptions" ? "Checking devices…" : "Applying settings…");
    perform(action, { request, ...data });
  }
  function load() {
    available = false;
    deviceError = "";
    section(false);
    send("audioOptions");
  }
  function save(test) {
    const values = Object.fromEntries(Object.entries(fields).map(([key, field]) => [key, field.value]));
    send("audioSave", { ...values, test });
  }
  function mic(packet) {
    $("audioStop").hidden = packet.mode === "off" && !packet.dictating;
  }
  for (const button of all("[data-audio]")) {
    button.onclick = () => {
      if (!ready) return;
      menu(false);
      if (state.displayKind || state.taskReview) {
        notice("Finish the pending review before opening Audio settings.");
        return;
      }
      mic(state);
      dialog.showModal();
      load();
    };
  }
  $("audioStop").onclick = () => perform("microphone", { mode: "off" });
  $("audioClose").onclick = () => dialog.close();
  dialog.onclose = () => {
    if (dialog.open) return;
    calibration.show(false);
    cancelSetup();
    turbo = null;
    request = null;
    $("audioTerms").value = "";
    for (const field of Object.values(fields)) field.value = "";
    for (const key of ["input", "output", "voice", "recognizer"]) fields[key].replaceChildren();
    acknowledgeVisible();
  };
  $("audioDevices").onclick = () => section(false);
  $("audioConversation").onclick = () => section(true);
  $("audioCompare").onclick = () => section(false, true);
  $("audioRetry").onclick = load;
  fields.recognizer.onchange = selectRecognizer;
  $("turboAction").onclick = () => {
    if (turbo?.busy) return cancelSetup();
    turbo = { ...turbo, busy: true, installed: false, message: "Starting setup…" };
    controls();
    perform("turboSetup", { op: "install" });
  };
  $("audioAthena").onclick = () => (fields.wake.value = "Athena");
  $("audioJarvis").onclick = () => (fields.wake.value = "Hey Jarvis");
  $("audioSave").onclick = () => save(false);
  $("audioTest").onclick = () => save(true);
  $("audioApply").onclick = () =>
    send("voiceSession", {
      terms: $("audioTerms").value,
      cue: $("audioCue").value,
      preload: $("audioPreload").checked,
    });

  return (packet) => {
    if (packet.event === "calibration") return calibration.receive(packet);
    if (packet.event === "turbo" && dialog.open) {
      turbo = packet;
      controls();
    }
    if (packet.event === "state") {
      if (dialog.open) mic(packet);
      if (testing && packet.speech && packet.speech !== state.speech) {
        testing = false;
        if (dialog.open) result(packet.speech, true);
        else notice(packet.speech);
      } else if (packet.busy || packet.mode !== "off") testing = false;
    }
    if (packet.event === "reset" || packet.event === "offline") {
      testing = false;
      calibration.show(false);
      dialog.close();
    }
    if (!dialog.open || packet.event !== "audio" || request !== packet.request) return;
    request = null;
    if (packet.session) {
      $("audioTerms").value = packet.session.terms;
      $("audioCue").value = packet.session.cue;
      $("audioPreload").checked = packet.session.preload;
      $("audioPreload").disabled = host.cloud;
      $("audioWarmHelp").textContent = host.cloud
        ? "Available with a local model only."
        : "Prepare the local model after a spoken request. This can use an extra model request.";
      deviceError = packet.error || "";
      available = !!packet.choices;
      if (available) {
        const c = packet.choices;
        const lists = {
          input: c.input.options,
          output: c.output.options,
          voice: c.voices,
          recognizer: c.recognizers,
        };
        for (const [key, names] of Object.entries(lists)) {
          fields[key].replaceChildren(...names.map((name) => new Option(name, name)));
        }
        fields.input.value = c.input.selected;
        fields.output.value = c.output.selected;
        for (const key of ["voice", "recognizer", "channel", "pause", "wake"]) fields[key].value = c[key];
        selectRecognizer();
      }
    }
    controls();
    if (packet.wake) fields.wake.value = packet.wake;
    if (packet.choices || packet.wake) {
      calibration.saved(fields.input.value, fields.channel.value, fields.wake.value);
    }
    if (packet.error) result(packet.error, true);
    else if (packet.wake) {
      testing = packet.test;
      result("Saved · mic off." + (testing ? " Listen for a short spoken message." : ""));
    } else result(packet.text || "");
  };
}
