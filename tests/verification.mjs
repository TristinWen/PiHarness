import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { registerRecovery } from "../pi-extensions/recovery.ts";
import { registerFileChecks } from "../pi-extensions/file-checks.ts";

function fixture(t, prompt = "Check the project", review) {
  const cwd = mkdtempSync(join(tmpdir(), "piharness-verify-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const hooks = {}, ctx = { cwd, model: { provider: "piharness" }, hasPendingMessages: () => false,
    getContextUsage: () => ({ tokens: 123, contextWindow: 8192 }) };
  const { checks } = registerRecovery({ on: (name, fn) => hooks[name] = fn }, review);
  const user = prompt => hooks.message_start({ message: { role: "user", content: prompt } });
  const settle = () => hooks.agent_before_settle({ outcome: "completed", entries: [], context: {
    pendingMessages: [], contextMessages: [{ role: "assistant", stopReason: "stop", content: [{ type: "text", text: "Done" }] }],
  } }, ctx)?.entries.at(-1)?.content;
  const tool = (toolName, input, details, extra) => hooks.tool_result({ toolName, input, details, ...extra }, ctx);
  const save = (path, piHarnessCheck, extra) => {
    writeFileSync(join(cwd, path), "{}");
    return tool("edit", { path }, { piHarnessCheck }, extra);
  };
  user(prompt);
  return { checks, hooks, ctx, user, settle, tool, save };
}

test("nested saves preserve each latest result, even on a parent error; git and file review share one continuation", t => {
  const { checks, settle, tool, save } = fixture(t, "Edit and run tests", () => "Git review");
  const child = { parentToolCallId: "batch" };
  save("one.json", "syntax failed", child);
  save("two.json", "syntax failed", child);
  save("./two.json", "syntax passed", child);
  tool("edit", { path: "../outside.json" }, {}, child);
  tool("exec_command", { cmd: "echo private" }, { exit_code: 0 }, child);
  const parent = tool("codemode", {}, { calls: [1] }, { toolCallId: "batch", isError: true });
  assert.deepEqual(parent.details, { calls: [1], piHarnessCheck: "syntax failed", piHarnessFiles: [
    { path: "one.json", piHarnessCheck: "syntax failed" }, { path: "two.json", piHarnessCheck: "syntax passed" },
  ] });
  assert.match(checks.summary(), /syntax failed/);
  const note = settle();
  assert.match(note, /one\.json.*syntax failed.*Requested tests unverified.*Git review/);
  assert.doesNotMatch(note, /two\.json|private|outside/);
  assert.equal(settle(), undefined);
});

test("failed edits cannot erase a known failure; current saves replace it and external changes invalidate success", t => {
  const { checks, ctx, save, tool, user, settle } = fixture(t);
  save("broken.py", "syntax failed");
  save("other.py", "syntax passed");
  tool("edit", { path: "broken.py" }, {}, { isError: true });
  assert.match(checks.summary(), /failed/);
  save("./broken.py", "syntax passed");
  assert.equal(settle(), undefined);
  writeFileSync(join(ctx.cwd, "broken.py"), "invalid++");
  assert.match(settle(), /broken\.py.*changed since check/);
  user("Next task");
  assert.deepEqual(checks.lines(), []);
  assert.equal(settle(), undefined);
});

test("a file changing during a check cannot receive a passing receipt", async t => {
  const { ctx } = fixture(t);
  const file = join(ctx.cwd, "file.py");
  writeFileSync(file, "x=1");
  const handlers = {};
  registerFileChecks({ on: (key, fn) => handlers[key] = fn }, async () => {
    writeFileSync(file, "x=( ");
    return "Syntax PASS";
  });
  const result = await handlers.tool_result({ toolName: "edit", input: { path: "file.py" }, content: [] }, ctx);
  assert.equal(result.details.piHarnessCheck, "changed since check");
  assert.doesNotMatch(result.content[0].text, /PASS/);
});

test("background results need collection; same-suite reruns clear only their own failures", t => {
  const { checks, hooks, save, tool, settle } = fixture(t, "全面测试，不要打包");
  const cmd = 'py -3.11 -B -X utf8 -m unittest discover -s secret-path';
  tool("exec_command", { cmd }, { session_id: 1, running: true });
  hooks.before_agent_start({ messageType: "custom" });
  hooks.message_start({ message: { role: "custom", customType: "shell-jobs-completed", details: { sessions: [{ sessionId: 1 }] } } });
  assert.match(checks.summary(), /awaiting result/);
  tool("write_stdin", { session_id: 1 }, { running: false, exit_code: 2 });
  tool("exec_command", { cmd: "node --test" }, { exit_code: 0 });
  assert.match(checks.summary(), /failed/);
  assert.doesNotMatch(checks.lines().join("\n"), /secret-path/);
  tool("exec_command", { cmd }, { exit_code: 0 });
  assert.equal(settle(), undefined);
  save("another.py", "syntax passed");
  assert.match(settle(), /Requested tests changed since check/);
});

test("overlapping copies of the same suite keep both outcomes until a later retry", t => {
  for (const first of [12, 13]) {
    const { checks, tool } = fixture(t, "Run the tests");
    const start = id => tool("exec_command", { cmd: "npm test" }, { session_id: id, running: true });
    const finish = (id, exit_code) => tool("write_stdin", { session_id: id }, { running: false, exit_code });
    start(12);
    start(13);
    finish(first, 0);
    const other = first === 12 ? 13 : 12;
    assert.equal(checks.lines().length, 2);
    assert.ok(checks.review().includes("running #" + other));
    finish(other, 1);
    assert.ok(checks.review().includes("failed #" + other));
    start(14);
    finish(14, 0);
    assert.deepEqual(checks.lines(), ["Tests #14 · passed"]);
    assert.equal(checks.review(), "");
  }
});

test("a new foreground success cannot mask an uncollected background result", t => {
  const { checks, tool } = fixture(t, "Run all tests");
  const input = { cmd: "node --test" };
  tool("exec_command", input, { session_id: 5, running: true });
  checks.wake({ sessions: [{ sessionId: 5 }] });
  tool("exec_command", input, { running: false, exit_code: 0 });
  assert.match(checks.review(), /awaiting result #5/);
  tool("write_stdin", { session_id: 5 }, { running: false, exit_code: 0 });
  assert.equal(checks.review(), "");
});

test("test coverage starts after prior manual edits and expires on changes during or after the run", t => {
  for (const when of ["before", "during", "after"]) {
    const { ctx, checks, save, tool, hooks } = fixture(t, "Run all tests");
    save("src.ts");
    const change = () => writeFileSync(join(ctx.cwd, "src.ts"), "export const x = 42;");
    const call = { toolName: "exec_command", input: { cmd: "npm test" }, toolCallId: "batch/1", parentToolCallId: "batch" };
    if (when === "before") change();
    hooks.tool_call(call, ctx);
    if (when === "during") change();
    tool(call.toolName, call.input, { exit_code: 0 }, call);
    if (when === "after") change();
    assert.equal(checks.lines().at(-1), when === "before" ? "Tests · passed" : "Tests · changed since check");
  }
});

test("foreground tests retain their launch revision and overlapping runs; denied calls never count", t => {
  const { ctx, checks, save, tool, hooks } = fixture(t, "Run all tests");
  const start = toolCallId => hooks.tool_call({ toolName: "powershell", input: { command: "dotnet test" }, toolCallId }, ctx);
  const finish = (toolCallId, isError = false) =>
    tool("powershell", { command: "dotnet test" }, {}, { toolCallId, isError });
  start("deny");
  hooks.tool_execution_end({ toolCallId: "deny", isError: true }, ctx);
  assert.deepEqual(checks.lines(), []);
  start("first");
  start("second");
  finish("first", true);
  finish("second");
  assert.match(checks.review(), /tests failed/);
  start("retry");
  save("during.ts");
  finish("retry");
  assert.match(checks.review(), /changed since check/);
  start("final");
  finish("final");
  assert.equal(checks.review(), "");
});

test("explicit test requests distinguish unfinished, cancelled, unverified and waived work", t => {
  const { checks, user, settle, tool } = fixture(t, "Run all tests");
  tool("exec_command", { cmd: "npm test" }, { running: true, session_id: 42 });
  assert.match(settle(), /running #42/);
  tool("list_sessions", {}, { sessions: [{ session_id: 42, running: false, exit_code: 0 }] });
  assert.match(checks.summary(), /awaiting result/);
  tool("write_stdin", { session_id: 42 }, { exit_code: 0 });
  assert.match(checks.summary(), /Tests passed/);
  user("运行测试");
  tool("exec_command", { cmd: "dotnet test" }, { running: true, session_id: 2 });
  tool("kill_session", { session_id: 2 }, { killed: true });
  assert.match(settle(), /cancelled/);
  user("Run the tests");
  for (const cmd of ["echo npm test", "node --test; echo done"]) tool("exec_command", { cmd }, { exit_code: 0 });
  assert.match(settle(), /unverified/);
  for (const prompt of ["暂时不要运行测试", "Don't run any tests", "Only review this code"]) {
    user(prompt);
    assert.equal(settle(), undefined);
  }
});
