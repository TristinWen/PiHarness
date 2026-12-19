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
const tools = new Map();
extension({ registerTool(tool) { tools.set(tool.name, tool); }, on(name, callback) { hooks[name] = callback; } });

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

test("keep the original goal and failed steps across repeated compaction", () => {
  let previousSummary = "";
  for (let i = 0; i < 8; i++) {
    const preparation = { previousSummary, turnPrefixMessages: [], messagesToSummarize: [
      { role: "user", content: i ? "next" : "Original goal" },
      { role: "assistant", content: "work".repeat(2000) },
      { role: "toolResult", isError: true, content: "failed step" },
    ] };
    const { compaction } = hooks.session_before_compact({ preparation }, { model: { contextWindow: 4096 } });
    assert.equal(compaction.details.goal, "Original goal");
    assert.deepEqual(compaction.details.failures, ["failed step"]);
    assert.ok(compaction.summary.length < 1600);
    previousSummary = compaction.summary;
  }
});

test("register local retrieval without index mutation tools", () => {
  assert.equal(typeof tools.get("knowledge_search").execute, "function");
  assert.deepEqual([...tools.keys()].filter(name => name.startsWith("knowledge_")), ["knowledge_search"]);
});
