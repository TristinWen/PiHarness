import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";

registerHooks({
  resolve(name, context, next) {
    if (!name.startsWith("@earendil-works/pi-")) return next(name, context);
    const stub = "export const Type = new Proxy({}, { get: () => () => ({}) }); export const defineTool = t => t;";
    return { url: "data:text/javascript," + encodeURIComponent(stub), shortCircuit: true };
  },
});
const { registerBrowser } = await import("../pi-extensions/browser.ts");

function fixture() {
  const hooks = {}, commands = [];
  let tool;
  registerBrowser({
    registerTool(t) { tool = t; }, on(name, callback) { hooks[name] = callback; },
  }, async (script, args) => {
    commands.push([script, ...args]);
    return { text: "Finished", blocked: 1 };
  });
  assert.equal(tool.exposure, "deferred");
  const run = (input, confirm) => tool.execute("browser", input, new AbortController().signal, undefined,
    { hasUI: !!confirm, ui: { confirm } });
  return { hooks, commands, run };
}

test("browser permissions come from the exact unexpanded interactive or RPC URL for one request", async () => {
  const { hooks, commands, run } = fixture();
  const url = "http://localhost:1234/";
  for (const source of ["interactive", "rpc"]) {
    hooks.input({ source, text: "检查 " + url + "，读取标题" });
    await assert.rejects(run({ url: url + "admin" }), /exact URLs/);
    await assert.rejects(run({ url: "http://other.local/" }), /exact URLs/);
    assert.match((await run({ url, target: "h1" })).content[0].text, /Finished/);
    hooks.agent_settled({});
    await assert.rejects(run({ url }), /exact URLs/);
  }
  hooks.input({ source: "extension", text: url });
  await assert.rejects(run({ url }), /exact URLs/);
  assert.equal(commands.length, 2);
});

test("page actions require separate approval and recheck scope after an interrupted dialog", async () => {
  const { hooks, commands, run } = fixture();
  const url = "https://example.org/";
  const request = { url, click: ["button"], fill: [{ selector: "#field", value: "demo" }] };
  hooks.input({ source: "interactive", text: "Test " + url });
  await assert.rejects(run(request), /not approved/);
  await assert.rejects(run(request, async () => false), /not approved/);
  await assert.rejects(run(request, async () => { hooks.session_tree(); return true; }), /cancelled/);
  assert.equal(commands.length, 0);
  hooks.input({ source: "interactive", text: "Test " + url });
  await run(request, async (_, message) => message.includes("button") && message.includes("demo"));
  assert.deepEqual(commands[0], ["browser_check.py", "--json", "--fill", "#field", "demo", "--click", "button", "--", url]);
});
