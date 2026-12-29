"use strict";
const { contextBridge, ipcRenderer } = require("electron");

// No process, arbitrary IPC, filesystem, device or URL access in the renderer.
const commands = new Set([
  "ready",
  "send",
  "pause",
  "interrupt",
  "microphone",
  "dictate",
  "discardDictation",
  "audioOptions",
  "calibrate",
  "audioSave",
  "turboSetup",
  "voiceSession",
  "wakePhrase",
  "speak",
  "review",
  "notes",
  "draft",
  "playback",
  "library",
  "preview",
  "evidence",
  "begin",
  "usage",
  "taskDecision",
  "models",
  "shown",
  "answerHidden",
  "briefing",
  "dismissSide",
  "feedback",
  "weekly",
  "tools",
  "background",
  "forgetPreview",
]);
contextBridge.exposeInMainWorld("room", {
  modelsOnly: process.argv.includes("--assistant-models"),
  onEvent: (receive) => {
    ipcRenderer.on("room:event", (_, packet) => receive(packet));
  },
  perform: (action, data = {}) => {
    if (commands.has(action)) ipcRenderer.send("room:action", { action, data });
  },
});
