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
const routes = new Map([
  ["index.html", "text/html"],
  ["room.css", "text/css"],
  ["room.js", "text/javascript"],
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
  closing = false,
  started = false,
  classic = false;
function publish(packet) {
  if (!closing && window && !window.isDestroyed()) window.webContents.send("room:event", packet);
}
function command(packet) {
  if (host?.stdin.writable) host.stdin.write(JSON.stringify(packet) + "\n");
}
function disconnected() {
  if (closing) return;
  if (classic && !hiddenSmoke) window.show();
  publish({ event: "offline" });
}
function startHost() {
  if (started || closing) return;
  started = true;
  const env = { ...process.env, PYTHONUTF8: "1", PYTHONUNBUFFERED: "1" };
  const python = env.AI_TEACHER_UI_PYTHON || path.join(root, ".venv", "Scripts", "python.exe");
  const flags = JSON.parse(env.AI_TEACHER_UI_ARGS || "[]");
  delete env.AI_TEACHER_UI_PYTHON;
  delete env.AI_TEACHER_UI_ARGS;
  host = spawn(python, ["-m", "brain.live", "--workspace", ...flags], {
    cwd: root,
    env,
    windowsHide: true,
    stdio: ["pipe", "pipe", "inherit"],
  });
  host.once("error", disconnected);
  host.once("exit", disconnected);
  host.stdin.on("error", disconnected);
  const channel = readline.createInterface({ input: host.stdout, crlfDelay: Infinity });
  channel.on("line", (line) => {
    if (closing) return;
    let packet;
    try {
      packet = JSON.parse(line);
    } catch {
      return;
    }
    if (packet.event === "classic") {
      classic = packet.visible;
      if (classic) window.hide();
      else {
        if (!hiddenSmoke) {
          window.show();
          window.focus();
        }
        publish({ event: "returned" });
      }
    } else publish(packet);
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
      title: "Luna · Study room",
      width: 1376,
      height: 900,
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
    const contents = window.webContents;
    contents.setWindowOpenHandler(() => ({ action: "deny" }));
    contents.on("will-navigate", (event) => event.preventDefault());
    contents.on("will-attach-webview", (event) => event.preventDefault());
    contents.on("render-process-gone", () => window.close());
    ipcMain.on("room:action", (event, packet) => {
      if (
        closing ||
        classic ||
        event.sender !== contents ||
        !event.senderFrame ||
        event.senderFrame !== contents.mainFrame ||
        event.senderFrame.url !== home
      )
        return;
      if (typeof packet?.action !== "string") return;
      if (hiddenSmoke && packet.action === "classic") return;
      if (JSON.stringify(packet).length > 100000) {
        publish({ event: "error", text: "Shorten the message and try again." });
        return;
      }
      if (packet.action === "ready") return startHost();
      if (packet.action === "shown" && (!window.isVisible() || !window.isFocused())) return;
      command(packet);
    });
    if (!hiddenSmoke) window.once("ready-to-show", () => window.show());
    window.on("closed", finish);
    await window.loadURL(home);
  })
  .catch(() => {
    if (window) window.destroy();
    finish();
  });
app.on("window-all-closed", finish);
