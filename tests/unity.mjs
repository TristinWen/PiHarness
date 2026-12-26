import test from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { registerUnity } from "../pi-extensions/unity.ts";

function setup(t, output = () => "Unity C# quick check FAIL CS0246") {
  const cwd = mkdtempSync(join(tmpdir(), "unity-test-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  for (const dir of ["Assets", "ProjectSettings"]) mkdirSync(join(cwd, dir));
  writeFileSync(join(cwd, "ProjectSettings", "ProjectVersion.txt"), "m_EditorVersion: 2022.3.62f3");
  writeFileSync(join(cwd, "Assets", "Game.cs"), "class Game {}");
  writeFileSync(join(cwd, "Outside.cs"), "");
  const hooks = {}, commands = {}, calls = [], notices = [];
  const ctx = { cwd, model: { provider: "piharness" }, ui: { notify: msg => notices.push(msg) } };
  const event = { toolName: "edit", input: { path: "Assets/Game.cs" }, content: [{ type: "text", text: "saved" }] };
  registerUnity({ on: (n, f) => hooks[n] = f, registerCommand: (n, c) => commands[n] = c }, cwd,
    async (...args) => { calls.push(args); return output(args[2]); });
  return { hooks, ctx, event, commands, calls, notices };
}

test("append compiler diagnostics to a successful local Unity edit only", async t => {
  const { hooks, ctx, event, commands, calls, notices } = setup(t);
  for (const patch of [{ toolName: "read" }, { isError: true }, { input: { path: "Outside.cs" } },
    { input: { path: "Assets/scene.unity" } }]) {
    assert.equal(await hooks.tool_result({ ...event, ...patch }, ctx), undefined);
  }
  assert.equal(await hooks.tool_result(event, { ...ctx, model: { provider: "openai" } }), undefined);
  assert.equal(calls.length, 0);
  const result = await hooks.tool_result(event, ctx);
  assert.equal(result.content[0].text, "saved");
  assert.match(result.content[1].text, /CS0246/);
  assert.equal(calls[0][2], "check");
  await commands["unity-check"].handler("Assets/Game.cs", ctx);
  assert.match(notices[0], /CS0246/);
});

test("EditMode execution requires a trusted session and a passing quick check", async t => {
  let pass = true;
  const { hooks, event, ctx, commands, calls } = setup(t, action => action === "test"
    ? "Unity EditMode FAIL ShopTests" : "Unity C# quick check " + (pass ? "PASS" : "FAIL"));
  const cmd = action => commands["unity-tests"].handler(action, ctx);
  await hooks.tool_result(event, ctx);
  await cmd("");
  assert.equal(calls.length, 1);
  await cmd("on");
  const result = await hooks.tool_result(event, ctx);
  assert.match(result.content.at(-1).text, /FAIL ShopTests/);
  pass = false;
  await hooks.tool_result(event, ctx);
  pass = true;
  hooks.session_shutdown();
  await hooks.tool_result(event, ctx);
  await cmd("on");
  await cmd("off");
  await hooks.tool_result(event, ctx);
  await cmd("run");
  assert.deepEqual(calls.map(c => c[2]), ["check", "check", "test", "check", "check", "check", "test"]);
});
