"use strict";

const assert = require("node:assert/strict");
const path = require("node:path");
const { _electron } = require("playwright-core");

function smokeEnvironment(temp) {
  const env = {};
  for (const key of ["SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "PROCESSOR_ARCHITECTURE"]) {
    if (process.env[key]) env[key] = process.env[key];
  }
  for (const key of ["HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "TMPDIR"]) {
    env[key] = temp;
  }
  return {
    ...env,
    PYTHONDONTWRITEBYTECODE: "1",
    AI_TEACHER_UI_PYTHON:
      process.env.AI_TEACHER_UI_PYTHON || path.resolve(__dirname, "../.venv/Scripts/python.exe"),
    AI_TEACHER_EMBEDDINGS: "off",
    AI_TEACHER_LOCAL_ONLY: "1",
    AI_TEACHER_DB_PATH: path.join(temp, "test.db"),
    AI_TEACHER_VAULT_PATH: path.join(temp, "vault"),
    AI_TEACHER_LEGACY_VAULTS: "{}",
  };
}

function launchHidden(temp, env, ...args) {
  return _electron.launch({
    executablePath: require("electron"),
    cwd: path.dirname(__dirname),
    env,
    args: [
      __dirname,
      "--hidden-smoke-test",
      ...args,
      "--user-data-dir=" + path.join(temp, "profile"),
      "--mute-audio",
    ],
    timeout: 15000,
  });
}

async function assertHidden(app) {
  // Playwright can focus DOM controls even when the native window has never been shown.
  const windows = await app.evaluate(({ BrowserWindow }) =>
    BrowserWindow.getAllWindows().map((win) => ({
      visible: win.isVisible(),
      focused: win.isFocused(),
      focusable: win.isFocusable(),
      offscreen: win.webContents.isOffscreen(),
    })),
  );
  assert.deepEqual(windows, [{ visible: false, focused: false, focusable: false, offscreen: true }]);
}

module.exports = { smokeEnvironment, launchHidden, assertHidden };
