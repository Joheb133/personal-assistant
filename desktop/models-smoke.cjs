"use strict";

// Run independently with node desktop/models-smoke.cjs, or await the exported
// function from the room smoke test. All account and network mocks live in the
// disposable Python child, never in the app or the user's configuration.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { _electron } = require("playwright-core");

const fixture = `
import os
from contextlib import nullcontext
from unittest.mock import Mock
import httpx
from brain import plan_auth

data = {"active": None, "accounts": {}}
def signin(client):
    assert client in (None, "fixture")
    data["accounts"]["fixture"] = {"email": "<b>Example</b>", "refresh_token": "fixture"}
    return "fixture"

def select(client=None, model=None, *, quick=None):
    data.update(active=[client, model] if client else None, quick=quick)

def signout(client):
    data["accounts"][client].pop("refresh_token")
    select()
    return False

plan_auth.Accounts = Mock(return_value=Mock(
    locked=Mock(return_value=nullcontext(data)),
    signin=signin, select=select, signout=signout,
    models=Mock(return_value={"main": "Main", "fast": "Fast"}),
    token=Mock(return_value="fixture"),
))
plan_auth.webbrowser.open = Mock(return_value=False)
real = httpx.AsyncClient
replies = iter([429, 200, 200])
def reply(request):
    return httpx.Response(next(replies), text=(
        'data: {"type":"response.output_text.delta","delta":"ready"}\\n\\n'
        'data: {"type":"response.completed"}\\n\\n'
    ))
httpx.AsyncClient = lambda **kwargs: real(transport=httpx.MockTransport(reply), **kwargs)
# Fail closed if fixture setup did not complete.
os.environ.pop("AI_TEACHER_LOCAL_ONLY")
`;

async function modelsSmoke(python) {
  const root = path.dirname(__dirname);
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), "luna-models-"));
  const env = {
    ...process.env,
    LOCALAPPDATA: temp,
    APPDATA: temp,
    PYTHONPATH: [temp, root].join(path.delimiter),
    AI_TEACHER_UI_PYTHON: python || process.env.AI_TEACHER_UI_PYTHON || path.join(root, ".venv", "Scripts", "python.exe"),
    AI_TEACHER_UI_ARGS: "invalid session configuration",
    AI_TEACHER_LOCAL_ONLY: "1",
    AI_TEACHER_MAX_REQUESTS: "3",
    AI_TEACHER_VAULT_PATH: path.join(temp, "vault"),
    AI_TEACHER_DB_PATH: path.join(temp, "unused.db"),
  };
  delete env.AI_TEACHER_PRACTICE;
  delete env.AI_TEACHER_MAX_INPUT_BYTES;
  delete env.AI_TEACHER_MAX_SPEND_CENTS;
  delete env.ELECTRON_RUN_AS_NODE;
  let app;
  try {
    fs.writeFileSync(path.join(temp, "sitecustomize.py"), fixture);
    app = await _electron.launch({
      executablePath: require("electron"),
      cwd: root,
      env,
      args: [__dirname, "--assistant-models", "--user-data-dir=" + path.join(temp, "profile"), "--mute-audio"],
      timeout: 15000,
    });
    const page = await app.firstWindow({ timeout: 12000 });
    page.setDefaultTimeout(7500);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(msg.text());
    });
    const at = (name) => page.locator("#model" + name);
    const status = (text) => at("Status").filter({ hasText: text }).waitFor();
    await at("Settings").waitFor();
    assert.equal(await page.title(), "Athena · Assistant Models");
    assert.equal(await page.locator("#shell").isVisible(), false);
    await status("default browser");
    assert.equal(await at("Enable").isDisabled(), true);
    await at("Signin").click();
    await status("Choose your models");
    assert.match(await at("Account").textContent(), /<b>Example<\/b>/);
    assert.equal(await at("Account").locator("b").count(), 0);
    await at("Quick").selectOption({ index: 2 });
    await at("Enable").click();
    await status("limit reached");
    assert.match(await at("Default").textContent(), /Local/);
    await at("Enable").click();
    await status("Model verified");
    assert.match(await at("Default").textContent(), /main · Quick fast/);
    await at("Load").click();
    await status("Choose your models");
    assert.equal(await at("Quick").evaluate((el) => el.selectedIndex), 2);
    await at("Account").selectOption("");
    assert.equal(await at("Enable").isDisabled(), true);
    await at("Account").selectOption({ index: 0 });
    await at("Load").click();
    await status("Choose your models");
    await at("Enable").click();
    await status("Neither was sent");
    await at("Usage").click();
    await status("Could not open");
    await app.evaluate(({ BrowserWindow }) =>
      BrowserWindow.getAllWindows()[0].setContentSize(850, 620),
    );
    await at("Signout").click();
    await status("Remote revocation unconfirmed");
    await at("Local").click();
    await status("Local Ollama selected");
    assert.equal(await at("Signout").isDisabled(), true);
    assert.ok(await at("Settings").evaluate((el) => el.scrollWidth <= el.clientWidth));
    assert.equal(fs.existsSync(env.AI_TEACHER_VAULT_PATH), false);
    assert.equal(fs.existsSync(env.AI_TEACHER_DB_PATH), false);
    assert.deepEqual(errors, []);
    console.log("Assistant Models passed offline with a simulated account and responses.");
  } finally {
    if (app) await app.close();
    if (path.dirname(temp) === path.resolve(os.tmpdir()) && path.basename(temp).startsWith("luna-models-"))
      fs.rmSync(temp, { recursive: true, force: true, maxRetries: 4 });
  }
}
module.exports = modelsSmoke;
if (require.main === module) modelsSmoke().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
