import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const packages = new URL("../.local/pi/node_modules/@earendil-works/", import.meta.url);
const sdk = new URL("pi-coding-agent/dist/index.js", packages);
for (const id of ["bonsai-2-27b", "bonsai-2.5-27b"]) {
  test(`Pi settles after one local length recovery and resets the next request budget for ${id}`, {
    skip: !existsSync(sdk) && "Install the local Pi runtime to run the integration test",
    timeout: 15000,
  }, t => checkRecovery(t, id));
}

async function checkRecovery(t, id) {
  const root = mkdtempSync(join(tmpdir(), "piharness-boundary-"));
  const agentDir = join(root, "agent");
  const cwd = join(root, "workspace");
  const env = { PI_OFFLINE: "1", PI_CODING_AGENT_DIR: agentDir, PIHARNESS_RECOVERY: "1" };
  const original = Object.fromEntries(Object.keys(env).map(key => [key, process.env[key]]));
  let session, modelRuntime;
  t.after(async () => {
    session?.dispose();
    await modelRuntime?.dispose();
    for (const [key, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    rmSync(root, { recursive: true, force: true });
  });
  Object.assign(process.env, env);
  mkdirSync(agentDir);
  mkdirSync(cwd);
  const pi = await import(sdk.href);
  const { createAssistantMessageEventStream } = await import(new URL("pi-ai/dist/index.js", packages));
  modelRuntime = await pi.ModelRuntime.create({
    authPath: join(agentDir, "auth.json"), modelsPath: null, allowModelNetwork: false, refreshOnCreate: false,
  });
  const settingsManager = pi.SettingsManager.inMemory({ compaction: { enabled: false }, retry: { enabled: false } });
  const resourceLoader = new pi.DefaultResourceLoader({
    cwd, agentDir, settingsManager,
    additionalExtensionPaths: [fileURLToPath(new URL("../pi-extensions/piharness-tools.ts", import.meta.url))],
    noExtensions: true, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true,
  });
  await resourceLoader.reload();
  assert.deepEqual(resourceLoader.getExtensions().errors, []);

  // Use real Pi session projection, extension hooks and boundaries. Only the provider is scripted.
  const calls = [];
  const replies = [
    ["length", "The first part of the answer is"],
    ["stop", "done."],
    ["length", "现在我需要再一次检查当前所有可用的文件。".repeat(5)],
    ["length", "Still incomplete."],
  ];
  t.mock.method(modelRuntime, "hasConfiguredAuth", () => true);
  t.mock.method(modelRuntime, "streamSimple", async (model, context, options) => {
    const request = await options.onPayload({ messages: context.messages, chat_template_kwargs: { enable_thinking: true } });
    calls.push(request);
    const [stopReason, text] = replies.shift() ?? ["stop", "Unexpected extra request"];
    const stream = createAssistantMessageEventStream();
    const cost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
    const message = {
      role: "assistant", api: model.api, provider: model.provider, model: model.id, timestamp: Date.now(),
      usage: { input: 200, output: 100, cacheRead: 0, cacheWrite: 0, totalTokens: 300, cost },
      content: [{ type: "text", text }], stopReason,
    };
    stream.push({ type: "done", reason: stopReason, message });
    stream.end();
    return stream;
  });
  const manager = pi.SessionManager.inMemory(cwd);
  ({ session } = await pi.createAgentSession({
    cwd, agentDir, settingsManager, resourceLoader, sessionManager: manager, modelRuntime, tools: [],
    model: { id, name: "Offline", provider: "piharness", api: "openai-completions",
      contextWindow: 65536, input: ["text"], reasoning: true, maxTokens: 512 },
  }));
  await session.bindExtensions({ uiContext: { notify() {} } });
  await session.prompt("Explain the first item");
  assert.equal(calls.length, 2);
  assert.equal(session.messages.at(-1).stopReason, "stop");
  await session.prompt("解释第二项");
  assert.equal(calls.length, 4);
  assert.equal(session.messages.at(-1).stopReason, "length");
  const reminders = manager.getBranch().filter(e => e.type === "custom_message" && e.customType === "piharness-recovery");
  assert.equal(reminders.length, 2);
  assert.match(reminders[0].content, /Resume/);
  assert.match(reminders[1].content, /direct answer/);
  for (const [i, reminder] of reminders.entries()) {
    assert.equal(calls[2 * i].chat_template_kwargs.enable_thinking, true);
    const retry = calls[2 * i + 1];
    assert.equal(reminder.display, false);
    assert.equal(retry.messages.at(-1).role, "user");
    assert.ok(JSON.stringify(retry.messages.at(-1).content).includes(reminder.content));
    assert.equal(retry.chat_template_kwargs.enable_thinking, false);
    assert.equal(retry.thinking_budget_tokens, 0);
  }
}
