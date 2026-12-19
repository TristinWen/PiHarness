import { registerHooks } from "node:module";
import test from "node:test";
import assert from "node:assert/strict";

registerHooks({
  resolve(name, context, next) {
    if (!name.startsWith("@earendil-works/pi-")) return next(name, context);
    const stub = "export const Type = new Proxy({}, { get: () => () => ({}) }); export const defineTool = t => t;";
    return { url: "data:text/javascript," + encodeURIComponent(stub), shortCircuit: true };
  },
});
const { default: extension } = await import("../pi-extensions/piharness-tools.ts");
const hooks = {};
extension({ registerTool() {}, on(name, callback) { hooks[name] = callback; } });

test("aggregate nested edits and reset failure guards after reading", () => {
  const edit = { toolName: "edit", input: { path: "demo", edits: [{ newText: "x".repeat(6001) }, { oldText: "x".repeat(6000) }] } };
  assert.ok(hooks.tool_call(edit).block);
  for (let n = 0; n < 3; n++) {
    edit.input.edits = [{ newText: String(n) }];
    hooks.tool_result({ ...edit, isError: true });
  }
  assert.ok(hooks.tool_call(edit).block);
  hooks.tool_result({ ...edit, toolName: "read", isError: false });
  assert.equal(hooks.tool_call(edit), undefined);
});
