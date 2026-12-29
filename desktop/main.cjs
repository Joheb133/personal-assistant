"use strict";

const { app, BrowserWindow, ipcMain, protocol, session } = require("electron");
const { spawn } = require("node:child_process");
const { readFile } = require("node:fs/promises");
const path = require("node:path");
const readline = require("node:readline");

const hiddenSmoke = process.argv.includes("--hidden-smoke-test");
if (hiddenSmoke) {
  // Electron's default uncaught exception handler opens a native error dialog.
  const fail = (error) => {
    console.error(error);
    app.exit(1);
  };
  process.on("uncaughtException", fail);
  app.on("browser-window-created", (_event, win) => {
    win.once("show", () => fail("A smoke test window was shown."));
    win.once("focus", () => fail("A smoke test window took focus."));
  });
}

const home = "luna://room/index.html";
const root = path.dirname(__dirname);
const modelsOnly = process.argv.includes("--assistant-models");
const routes = new Map([
  ["index.html", "text/html"],
  ["room.css", "text/css"],
  ["room.js", "text/javascript"],
  ["models.css", "text/css"],
  ["models.js", "text/javascript"],
  ["history.js", "text/javascript"],
  ["history.css", "text/css"],
  ["audio.css", "text/css"],
  ["audio.js", "text/javascript"],
  ["calibration.css", "text/css"],
  ["calibration.js", "text/javascript"],
  ["tools.js", "text/javascript"],
  ["tools.css", "text/css"],
  ["night.svg", "image/svg+xml"],
  ["mark.svg", "image/svg+xml"],
  ["base.css", "text/css"],
  ["topics.svg", "image/svg+xml"],
]);
const csp =
  "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; " +
  "font-src 'self'; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";
protocol.registerSchemesAsPrivileged([{ scheme: "luna", privileges: { standard: true, secure: true } }]);

async function asset(request) {
  const url = new URL(request.url);
  if (url.host !== "room" || request.method !== "GET") return new Response(null, { status: 403 });
  let name = url.pathname.slice(1);
  let type = routes.get(name);
  if (/^icon\/[a-z0-9-]+\.svg$/.test(name)) {
    name = "node_modules/lucide-static/icons/" + name.slice(5);
    type = "image/svg+xml";
  } else if (name === "inter.woff2") {
    name = "node_modules/@fontsource-variable/inter/files/inter-latin-wght-normal.woff2";
    type = "font/woff2";
  } else if (!type) return new Response(null, { status: 404 });
  try {
    const data = await readFile(path.join(__dirname, name));
    return new Response(data, {
      headers: {
        "Content-Type": type,
        "Content-Security-Policy": csp,
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "no-store",
      },
    });
  } catch {
    return new Response(null, { status: 404 });
  }
}

let window,
  host,
  offline = false,
  closing = false,
  started = false;
function publish(packet) {
  if (closing) return;
  const destroyed = !window || window.isDestroyed();
  if (packet.event === "tools" && packet.active && (destroyed || !window.isVisible() || window.isMinimized())) {
    command({ action: "tools", data: { op: "close" } });
    return;
  }
  if (!destroyed) window.webContents.send("room:event", packet);
}
function command(packet) {
  if (host?.stdin.writable) host.stdin.write(JSON.stringify(packet) + "\n");
}
function disconnected() {
  if (closing || offline) return;
  offline = true;
  host?.stdin.destroy();
  publish({ event: "offline" });
}
function startHost() {
  if (started || closing) return;
  started = true;
  const env = { ...process.env, PYTHONUTF8: "1", PYTHONUNBUFFERED: "1" };
  const python = env.AI_TEACHER_UI_PYTHON || path.join(root, ".venv", "Scripts", "python.exe");
  const args = modelsOnly
    ? ["-m", "brain.model_settings", "--host"]
    : ["-m", "brain.live", "--workspace", ...JSON.parse(env.AI_TEACHER_UI_ARGS || "[]")];
  delete env.AI_TEACHER_UI_PYTHON;
  delete env.AI_TEACHER_UI_ARGS;
  host = spawn(python, args, {
    cwd: root,
    env,
    windowsHide: true,
    stdio: ["pipe", "pipe", "inherit"],
  });
  host.once("error", disconnected);
  host.once("exit", disconnected);
  host.stdin.on("error", disconnected);
  const channel = readline.createInterface({ input: host.stdout, crlfDelay: Infinity });
  channel.once("error", disconnected);
  channel.once("close", disconnected);
  channel.on("line", (line) => {
    if (closing || offline) return;
    let packet;
    try {
      packet = JSON.parse(line);
    } catch {
      return;
    }
    publish(packet);
  });
}
function finish() {
  if (closing) return;
  closing = true;
  if (!host || host.exitCode != null || !host.pid) return app.quit();
  // Closing the pipe also stops Python if the renderer or the Electron process dies.
  host.once("exit", () => app.quit());
  if (host.stdin.writable) host.stdin.end();
  setTimeout(() => {
    if (host.exitCode == null) host.kill();
    app.quit();
  }, 5000).unref();
}

app
  .whenReady()
  .then(async () => {
    const isolated = session.fromPartition("study-room", { cache: false });
    isolated.protocol.handle("luna", asset);
    isolated.setPermissionCheckHandler(() => false);
    isolated.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
    isolated.on("will-download", (event) => event.preventDefault());
    window = new BrowserWindow({
      title: modelsOnly ? "Athena · Assistant Models" : "Athena · Study room",
      width: modelsOnly ? 900 : 1376,
      height: modelsOnly ? 820 : 900,
      minWidth: 840,
      minHeight: 610,
      show: false,
      focusable: !hiddenSmoke,
      skipTaskbar: hiddenSmoke,
      backgroundColor: "#151422",
      autoHideMenuBar: true,
      titleBarStyle: "hidden",
      titleBarOverlay: { color: "#191827", symbolColor: "#c5c3db", height: 52 },
      webPreferences: {
        session: isolated,
        preload: path.join(__dirname, "preload.cjs"),
        additionalArguments: modelsOnly ? ["--assistant-models"] : [],
        contextIsolation: true,
        sandbox: true,
        nodeIntegration: false,
        webSecurity: true,
        webviewTag: false,
        spellcheck: false,
        devTools: false,
        disableDialogs: hiddenSmoke,
        offscreen: hiddenSmoke,
      },
    });
    window.removeMenu();
    if (!modelsOnly) {
      const revoke = () => command({ action: "toolsBlur", data: {} });
      window.on("blur", revoke);
      window.on("unresponsive", revoke);
      window.webContents.on("did-start-loading", revoke);
      const stopCapture = () => {
        revoke();
        command({ action: "tools", data: { op: "close" } });
      };
      window.on("minimize", stopCapture);
      window.on("hide", stopCapture);
    }
    const contents = window.webContents;
    contents.setWindowOpenHandler(() => ({ action: "deny" }));
    contents.on("will-navigate", (event) => event.preventDefault());
    contents.on("will-attach-webview", (event) => event.preventDefault());
    contents.on("render-process-gone", () => window.close());
    ipcMain.on("room:action", (event, packet) => {
      if (
        closing ||
        window.isDestroyed() ||
        event.sender !== contents ||
        !event.senderFrame ||
        event.senderFrame !== contents.mainFrame ||
        event.senderFrame.url !== home
      )
        return;
      if (typeof packet?.action !== "string") return;
      if (JSON.stringify(packet).length > 100000) {
        publish({ event: "error", text: "Shorten the message and try again." });
        return;
      }
      if (packet.action === "ready") return startHost();
      if (modelsOnly && packet.action !== "models") return;
      if (packet.action === "calibrate") {
        if (!host?.stdin.writable) return disconnected();
        if (packet.data?.op === "start" && (!window.isVisible() || window.isMinimized() || !window.isFocused())) {
          publish({ event: "calibration", request: packet.data.request, stage: "cancelled" });
          return;
        }
      }
      const guardedTool =
        packet.action === "tools" && !["open", "close", "cancel", "stop", "dismiss"].includes(packet.data?.op);
      if (!modelsOnly && (!window.isVisible() || window.isMinimized() || !window.isFocused())) {
        if (packet.action === "shown" || packet.action === "taskDecision" || guardedTool) return;
        // Keep local stops and ordinary text available. Revoke before any
        // possible approval even if the native blur notification is late.
        if (
          (packet.action === "send" && packet.data?.reviewId != null) ||
          (packet.action === "draft" && packet.data?.choice === "send")
        )
          command({ action: "toolsBlur", data: {} });
      }
      command(packet);
    });
    if (!hiddenSmoke) window.once("ready-to-show", () => window.show());
    window.on("closed", finish);
    await window.loadURL(home);
  })
  .catch(() => {
    console.error("Could not load Athena. Run npm ci --prefix desktop in the project folder and retry.");
    process.exitCode = 1;
    if (window) window.destroy();
    finish();
  });
app.on("window-all-closed", finish);
