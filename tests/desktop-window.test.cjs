const test = require("node:test");
const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const path = require("node:path");
const { PassThrough } = require("node:stream");
const vm = require("node:vm");

// Exercise the real startup and acknowledgement paths without opening a native window.
async function launch(...argv) {
  const app = new EventEmitter();
  app.whenReady = async () => {};
  const ipcMain = new EventEmitter();
  const session = Object.assign(new EventEmitter(), {
    protocol: { handle() {} },
    setPermissionCheckHandler() {},
    setPermissionRequestHandler() {},
  });
  const host = Object.assign(new EventEmitter(), {
    stdin: new PassThrough(),
    stdout: new PassThrough(),
  });
  const commands = [];
  host.stdin.on("data", (line) => commands.push(JSON.parse(line).action));
  const contents = Object.assign(new EventEmitter(), {
    mainFrame: {},
    setWindowOpenHandler(handler) { this.open = handler; },
    send() {},
  });
  const win = Object.assign(new EventEmitter(), {
    webContents: contents,
    removeMenu() {},
    loadURL(url) { contents.mainFrame.url = url; },
    show() { this.visible = true; },
    focus() { this.focused = true; },
    isVisible() { return this.visible; },
    isFocused() { return this.focused; },
    isDestroyed() { return false; },
  });
  const electron = {
    app, ipcMain,
    protocol: { registerSchemesAsPrivileged() {} },
    session: { fromPartition: () => session },
    BrowserWindow: class {
      constructor(options) {
        win.options = options;
        win.visible = options.show;
        win.focused = false;
        app.emit("browser-window-created", {}, win);
        return win;
      }
    },
  };
  const desktop = path.join(__dirname, "../desktop");
  vm.runInNewContext(fs.readFileSync(path.join(desktop, "main.cjs"), "utf8"), {
    __dirname: desktop,
    process: Object.assign(new EventEmitter(), { argv, env: {} }),
    require(name) {
      if (name === "electron") return electron;
      if (name === "node:child_process") return { spawn: () => host };
      return require(name);
    },
  });
  await new Promise(setImmediate);
  const event = { sender: contents, senderFrame: contents.mainFrame };
  const send = (action) => ipcMain.emit("room:action", event, { action, data: {} });
  send("ready");
  return { win, send, commands, host };
}

test("regular launches show on ready and require both visibility and focus for shown", async () => {
  const { win, send, commands } = await launch();
  assert.equal(win.options.focusable, true);
  assert.equal(win.options.skipTaskbar, false);
  assert.equal(win.options.webPreferences.offscreen, false);
  assert.equal(win.visible, false);
  win.focus();
  send("shown");
  assert.deepEqual(commands, []);
  win.focused = false;
  win.emit("ready-to-show");
  assert.equal(win.visible, true);
  send("shown");
  assert.deepEqual(commands, []);
  win.focus();
  send("shown");
  assert.deepEqual(commands, ["shown"]);
});

test("a hidden smoke window cannot acknowledge a review or open a popup", async () => {
  const { win, send, commands, host } = await launch("--hidden-smoke-test");
  assert.equal(win.options.focusable, false);
  assert.equal(win.options.skipTaskbar, true);
  assert.equal(win.options.webPreferences.offscreen, true);
  assert.equal(win.options.webPreferences.disableDialogs, true);
  assert.equal(win.webContents.open().action, "deny");
  win.emit("ready-to-show");
  send("shown");
  send("pause");
  assert.deepEqual(commands, ["pause"]);
  host.emit("error", new Error("offline"));
  assert.equal(win.visible, false);
  assert.equal(win.focused, false);
});
