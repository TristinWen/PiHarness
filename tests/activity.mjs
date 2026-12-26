import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import test from "node:test";
import { registerRecovery } from "../pi-extensions/recovery.ts";

registerHooks({
  resolve(name, context, next) {
    if (!name.startsWith("@earendil-works/pi-")) return next(name, context);
    const stub = "export const Type = new Proxy({}, { get: () => () => ({}) }); export const defineTool = t => t;";
    return { url: "data:text/javascript," + encodeURIComponent(stub), shortCircuit: true };
  },
});
const { registerActivity } = await import("../pi-extensions/activity.ts");

function fixture() {
  const tools = {}, commands = {}, hooks = {}, widgets = {}, notices = [];
  const pi = {
    on(name, handler) {
      const earlier = hooks[name];
      hooks[name] = (...args) => { earlier?.(...args); return handler(...args); };
    },
    registerTool(tool) { tools[tool.name] = tool; },
    registerCommand(name, cmd) { commands[name] = cmd.handler; },
  };
  const ctx = {
    cwd: process.cwd(), hasUI: true, model: { provider: "piharness" },
    ui: {
      setWidget(key, value) { widgets[key] = value; },
      notify(text) { notices.push(text); },
    },
    getContextUsage() { return { tokens: 123, contextWindow: 65536 }; },
  };
  const recovery = registerRecovery(pi);
  registerActivity(pi, () => "loop counters", recovery.checks);
  hooks.before_agent_start({ messageType: "user", prompt: "Review the project" }, ctx);
  const run = (name, args, signal) => tools[name].execute("id", args, signal, undefined, ctx);
  return { commands, hooks, ctx, run, notices, panel: () => widgets["piharness-activity"]?.join("\n") };
}

test("show real tool and file counts without printing arguments or mistaking failed edits for changes", async () => {
  const { commands, hooks, ctx, notices, panel } = fixture();
  const start = (toolCallId, toolName, path = "private.json") =>
    hooks.tool_execution_start({ toolCallId, toolName, args: { path, command: "private" } }, ctx);
  const end = (toolCallId, isError = false, details) =>
    hooks.tool_execution_end({ toolCallId, isError, result: { details } }, ctx);
  hooks.turn_start({}, ctx);
  start("one", "read");
  start("two", "powershell");
  assert.match(panel(), /powershell \+1/);
  assert.doesNotMatch(panel(), /private/);
  end("two");
  end("one");
  start("three", "read", "./private.json");
  end("three");
  start("four", "edit");
  end("four", true);
  assert.match(panel(), /Calls 4 .*Errors 1 .*Files read 1 .*Changed 0/);
  start("five", "edit");
  hooks.tool_result({ toolName: "edit", input: { path: "private.json" }, details: { piHarnessCheck: "syntax failed" } }, ctx);
  end("five", false, { piHarnessCheck: "syntax failed" });
  assert.match(panel(), /Changed 1 .*syntax failed .*123\/65536/);
  hooks.agent_settled({}, ctx);
  assert.equal(panel(), undefined);
  await commands.progress("", ctx);
  assert.match(notices.at(-1), /syntax failed.*\nloop counters/);
  assert.match(notices.at(-1), /private.json · syntax failed/);
  hooks.session_tree({}, ctx);
  await commands.progress("", ctx);
  assert.match(notices.at(-1), /Calls 0/);
  assert.doesNotMatch(notices.at(-1), /syntax|private/);
});

test("plans are per request, preserve incomplete steps and reject ambiguous updates", async () => {
  const { commands, hooks, ctx, run, notices, panel } = fixture();
  const plan = [{ step: "Read", status: "completed" }, { step: "Verify", status: "in_progress" }];
  await run("update_plan", { plan });
  assert.match(panel(), /2\/2.*Verify/);
  await assert.rejects(run("update_plan", { plan: [plan[1], plan[1]] }), /one active/);
  hooks.agent_settled({ aborted: true }, ctx);
  await commands.progress("", ctx);
  assert.match(notices.at(-1), /✓ Read\n▶ Verify/);
  hooks.before_agent_start({ messageType: "user", prompt: "新任务" }, ctx);
  ctx.getContextUsage = () => ({ tokens: null, contextWindow: 65536 });
  await commands.progress("", ctx);
  assert.match(notices.at(-1), /上下文 …\/65536/);
  assert.doesNotMatch(notices.at(-1), /Verify/);
});

test("job status counts failed exits once and leaves running jobs and intentional kills alone", () => {
  const {hooks,ctx,panel} = fixture();
  for (const [toolName, details, isError = false] of [
    ["exec_command", {running:true}],
    ["write_stdin", {running:false,exit_code:1}],
    ["exec_command", {exit_code:0}],
    ["kill_session", {killed:true,signal:"SIGTERM"}],
    ["kill_session", {killed:false}, true],
  ]) {
    hooks.tool_execution_start({toolName,toolCallId:"job"},ctx);
    hooks.tool_execution_end({toolName,toolCallId:"job",isError,result:{details}},ctx);
  }
  assert.match(panel(), /Calls 5 .*Errors 2/);
});

test("native questions allow free text, propagate cancellation and degrade without UI", async () => {
  const { ctx, run } = fixture();
  const args = { question: "Target?", options: ["A", "B"] };
  ctx.ui.select = async (_title, options) => options[1];
  assert.equal((await run("request_user_input", args)).content[0].text, "B");
  ctx.ui.select = async (_title, options) => options.at(-1);
  const controller = new AbortController();
  ctx.ui.input = async (_title, _placeholder, { signal }) => {
    assert.equal(signal, controller.signal);
    return "C";
  };
  assert.equal((await run("request_user_input", args, controller.signal)).content[0].text, "C");
  ctx.ui.select = async () => undefined;
  assert.match((await run("request_user_input", args)).content[0].text, /No answer/);
  controller.abort();
  assert.match((await run("request_user_input", { question: "Target?" }, controller.signal)).content[0].text, /No answer/);
  ctx.hasUI = false;
  assert.match((await run("request_user_input", args)).content[0].text, /No interactive UI/);
});
