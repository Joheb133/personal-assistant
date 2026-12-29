"use strict";

const modelSettings = (() => {
  const field = (name) => document.getElementById("model" + name);
  const dialog = field("Settings");
  const account = field("Account");
  const main = field("Main");
  const quick = field("Quick");
  const status = field("Status");
  const pendingText = {
    refresh: "Reading saved accounts…",
    signin: "Complete sign-in in your browser within five minutes.",
    load: "Loading models for this account…",
    enable: "Testing access with a short prompt…",
    local: "Selecting local Ollama…",
    signout: "Signing out…",
    usage: "Opening ChatGPT usage…",
  };
  let pending = "";
  let disconnected = false;
  let dismissed = false;

  function message(text, error = false) {
    status.textContent = text;
    status.classList.toggle("problem", error);
  }
  function update() {
    const busy = disconnected || !!pending;
    const connected = account.selectedOptions[0]?.dataset.connected === "true";
    const loaded = !!main.value;
    dialog.classList.toggle("busy", !!pending);
    dialog.querySelector(".modelScroll").setAttribute("aria-busy", String(!!pending));
    field("Billing").hidden = !loaded;
    field("Done").textContent = pending && !window.room.modelsOnly ? "Hide" : "Done";
    for (const id of ["Refresh", "Local", "Usage"]) field(id).disabled = busy;
    account.disabled = field("Signin").disabled = busy || !account.length;
    field("Signout").disabled = field("Load").disabled = busy || !connected;
    field("Enable").disabled = main.disabled = quick.disabled = busy || !loaded;
    field("Signin").className = connected ? "subtle" : "primary";
  }
  function clearChoices() {
    main.replaceChildren(new Option("Load models first", ""));
    quick.replaceChildren(new Option("Use main model", ""));
  }
  function request(command) {
    if (pending || disconnected) return;
    const data = { command };
    if (["signin", "load", "enable", "signout"].includes(command)) data.account = account.value;
    if (command === "enable") Object.assign(data, { main: main.value, quick: quick.value });
    if (["refresh", "load", "signin", "signout"].includes(command)) clearChoices();
    pending = command;
    message(pendingText[command]);
    update();
    window.room.perform("models", data);
  }
  function hint() {
    return account.selectedOptions[0]?.dataset.connected === "true"
      ? "Load models to review or change your selection."
      : "Continue with ChatGPT to sign in using your default browser.";
  }
  function clearAccounts() {
    account.replaceChildren();
    field("Default").textContent = "Reading settings…";
    clearChoices();
  }
  function receive(packet) {
    if (!pending) return;
    const completed = pending;
    pending = "";
    if (dismissed && dialog.open) {
      dismissed = false;
      return request("refresh");
    }
    if (!dialog.open) {
      if (packet.error || packet.message) notice(packet.error || packet.message);
      return;
    }
    if (packet.error) {
      if (completed === "refresh") field("Default").textContent = "Settings unavailable";
      message(packet.error, true);
    } else if (packet.accounts) {
      clearAccounts();
      for (const item of packet.accounts) {
        const option = new Option(item.label + (item.connected ? "" : " (signed out)"), item.id);
        option.dataset.connected = String(item.connected);
        account.add(option);
      }
      account.add(new Option("Add a ChatGPT account", ""));
      account.value = packet.selected;
      field("Default").textContent = packet.default;
      if (completed === "signin") return request("load");
      message(packet.message || hint());
    } else if (packet.models) {
      main.replaceChildren();
      for (const { id, label } of packet.models) {
        main.add(new Option(label, id));
        quick.add(new Option(label, id));
      }
      if (packet.main) main.value = packet.main;
      quick.value = packet.quick;
      message("Choose your models, then select Test and use.");
    } else {
      message(packet.message);
    }
    update();
  }
  function open() {
    if (dialog.open) return;
    if (window.room.modelsOnly) {
      document.title = "Athena · Assistant Models";
      document.getElementById("shell").hidden = true;
      field("WindowBar").hidden = false;
      document.body.classList.add("modelsOnly");
      dialog.show();
    } else {
      dialog.showModal();
    }
    if (!pending) {
      dismissed = false;
      clearAccounts();
      request("refresh");
    }
  }
  function offline() {
    disconnected = true;
    pending = "";
    clearAccounts();
    field("Default").textContent = "Settings unavailable";
    message("Athena disconnected. Reopen Assistant Models to try again.", true);
    update();
  }
  account.onchange = () => {
    clearChoices();
    message(hint());
    update();
  };
  for (const name of ["Refresh", "Signin", "Load", "Enable", "Local", "Signout", "Usage"]) {
    field(name).onclick = () => request(name.toLowerCase());
  }
  field("Done").onclick = () => (window.room.modelsOnly ? window.close() : dialog.close());
  dialog.onclose = () => {
    dismissed = !!pending;
    clearAccounts();
    acknowledgeVisible();
  };
  return { open, receive, offline };
})();
