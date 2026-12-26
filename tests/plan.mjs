import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";
import { registerPlanMode } from "../pi-extensions/plan.ts";

test("plan mode follows current tool origins and does not grant access to replaced or namespaced tools", async () => {
  const hooks = {};
  let command, idle = true;
  const ctx = { isIdle: () => idle, ui: { notify() {} } };
  const tool = { name: "read", sourceInfo: { path: "builtin:read" } };
  const guard = registerPlanMode({
    registerCommand(_name, cmd) { command = cmd.handler; },
    on(name, fn) { hooks[name] = fn; },
    getAllTools() { return [tool]; },
  }, "extension");
  await command("on", ctx);
  assert.equal(guard("read"), undefined);
  tool.sourceInfo.path = "other-extension";
  assert.equal(guard("read").block, true);
  tool.name = "repo_map";
  tool.sourceInfo.path = "extension";
  assert.equal(guard("repo_map"), undefined);
  tool.namespace = { name: "mcp__custom" };
  assert.equal(guard("repo_map").block, true);
  idle = false;
  await command("off", ctx);
  assert.equal(guard("exec_command").block, true);
  hooks.session_shutdown({}, ctx);
  assert.equal(guard("exec_command"), undefined);
});

const sdk = new URL("../.local/pi/node_modules/@earendil-works/pi-coding-agent/dist/index.js", import.meta.url);
test("Pi blocks direct and nested mutations, and restores the original declarations without changing active tools", {
  skip: !existsSync(sdk) && "Install the local Pi runtime to run the integration test",
}, async t => {
  const cwd = mkdtempSync(join(tmpdir(), "piharness-plan-"));
  const agentDir = join(cwd, "agent");
  mkdirSync(agentDir);
  const env = { PI_OFFLINE: "1", PI_CODING_AGENT_DIR: agentDir };
  const original = Object.fromEntries(Object.keys(env).map(k => [k, process.env[k]]));
  let session, modelRuntime;
  t.after(async () => {
    session?.dispose();
    await modelRuntime?.dispose();
    for (const [key, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    rmSync(cwd, { recursive: true, force: true });
  });
  Object.assign(process.env, env);
  const pi = await import(sdk.href);
  modelRuntime = await pi.ModelRuntime.create({
    authPath: join(agentDir, "auth.json"), modelsPath: null, allowModelNetwork: false, refreshOnCreate: false,
  });
  t.mock.method(modelRuntime, "streamSimple", () => assert.fail("Unexpected provider request"));
  const settingsManager = pi.SettingsManager.inMemory({ defaultTools: ["read", "powershell", "edit", "write", "grep", "find", "ls"] });
  const resourceLoader = new pi.DefaultResourceLoader({
    cwd, agentDir, settingsManager,
    additionalExtensionPaths: [fileURLToPath(new URL("../pi-extensions/piharness-tools.ts", import.meta.url))],
    noExtensions: true, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true,
  });
  await resourceLoader.reload();
  assert.deepEqual(resourceLoader.getExtensions().errors, []);
  ({ session } = await pi.createAgentSession({
    cwd, agentDir, settingsManager, resourceLoader, modelRuntime, sessionManager: pi.SessionManager.inMemory(cwd),
    model: { id: "local", name: "Offline", provider: "piharness", api: "openai-completions",
      contextWindow: 65536, input: ["text"], reasoning: false, maxTokens: 512 },
  }));
  const notices = [];
  await session.bindExtensions({ uiContext: { notify(message) { notices.push(message); } } });
  const runner = session.extensionRunner;
  const initial = session.getActiveToolNames();
  const check = (toolName, parentToolCallId) => runner.emitToolCall({
    type: "tool_call", toolCallId: "item", toolName, input: { path: "a.txt" }, parentToolCallId,
  });
  await session.prompt("/plan");
  await session.prompt("/plan status");
  assert.match(notices.at(-1), /Read-only planning/);
  const start = await runner.emitBeforeAgentStart({ messageType: "user", prompt: "Review the workspace" },
    { cwd, selectedTools: initial });
  assert.match(start.systemPromptOptions.forceSystemPrompt, /Read-only planning/);
  for (const name of ["edit", "write", "bash", "powershell", "exec_command", "write_stdin", "codemode",
    "mcp__files__read", "tool_search", "webfetch", "unrecognized"]) {
    assert.equal((await check(name))?.block, true, name);
    assert.equal((await check(name, "codemode-call"))?.block, true, name);
  }
  for (const name of ["read", "find", "ls", "grep", "repo_map", "project_brief", "document_read",
    "knowledge_search", "session_recall", "request_user_input", "update_plan"]) {
    assert.equal(await check(name), undefined, name);
  }
  const body = { tools: [{ function: { name: "read" } }, { name: "find" }, { name: "exec_command" }] };
  assert.deepEqual((await runner.emitBeforeProviderRequest(body)).tools, body.tools.slice(0, 2));
  assert.deepEqual(await runner.emitBeforeProviderRequest({
    tools: [{ name: "edit" }], parallel_tool_calls: true, tool_choice: "required", messages: [],
  }), { messages: [] });
  assert.equal(body.tools.length, 3);
  await session.prompt("/plan off");
  assert.equal(await check("edit"), undefined);
  assert.deepEqual(await runner.emitBeforeProviderRequest(body), body);
  assert.deepEqual(session.getActiveToolNames(), initial);
  const nested = { toolName: "read", toolCallId: "parent/1", parentToolCallId: "parent" };
  const result = { isError: false, content: [{ type: "text", text: "sample" }], details: {} };
  await runner.emit({ type: "tool_execution_start", ...nested, args: { path: "a.txt" } });
  await runner.emitToolResult({ type: "tool_result", ...nested, ...result, input: { path: "a.txt" } });
  await runner.emit({ type: "tool_execution_end", ...nested, isError: false, result });
  await session.prompt("/progress");
  assert.match(notices.at(-1), /Files read 1/);
  assert.match(notices.at(-1), /Tools \/ 调用 1/);
});
