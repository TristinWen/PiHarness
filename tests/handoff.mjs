import test from "node:test";
import assert from "node:assert/strict";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { buildHandoff, registerHandoff, renderHandoff } from "../pi-extensions/handoff.ts";

test("an empty target session needs no usage estimate to resume", async t => {
  const root = mkdtempSync(join(tmpdir(), "piharness-empty-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  let run, message;
  registerHandoff({
    registerCommand: (_, command) => { run = command.handler; },
    sendMessage: value => { message = value; },
  }, root);
  const ctx = {
    cwd: root, ui: { notify() {} }, waitForIdle: async () => {}, getContextUsage: () => null,
    sessionManager: { buildContextEntries: () => [] },
  };
  await run("save Verify the build", ctx);
  await run("resume", ctx);
  assert.match(message.content, /Verify the build/);
});

test("credentials are removed before saving handoff fields, including old compacted text", () => {
  for (const value of [
    "Authorization: Token ExampleSecret", "Authorization: ExampleSecret", "Authorization: Bearer ExampleSecret",
    "PRIVATE_KEY=ExampleSecret", 'secret_key="ExampleSecret"', "密钥：ExampleSecret", "API_KEY=ExampleSecret",
    "--token ExampleSecret", '--api-key "ExampleSecret with spaces"', "https://user:ExampleSecret@localhost",
  ]) {
    const data = buildHandoff([
      { type: "compaction", details: { goal: "Check " + value } },
      { type: "message", message: { role: "assistant", content: "Checked " + value } },
    ], "Review " + value);
    assert.doesNotMatch(JSON.stringify(data), /ExampleSecret|with spaces/);
    assert.match(data.next, /^Review /);
  }
});

test("a nearly full session still receives the goal and next step in both languages", () => {
  // /handoff resume permits as little as 160 available tokens, then passes twice that to render.
  for (const [goal, next] of [["Repair sync", "Re-run tests"], ["修复同步", "重新验证"]]) {
    const data = { goal, next, progress: "x".repeat(1000), files: ["a.js"], failures: ["bash"] };
    for (const size of [320, 400, 512, 4096]) {
      const text = renderHandoff(data, size);
      assert.ok(text.length <= Math.floor(size / 3));
      assert.ok(text.includes(goal) && text.includes(next), text);
      assert.match(text, /reference only|仅供历史参考/);
      assert.doesNotMatch(text, /】(?:\n|$)/);
    }
  }
});

const sdk = new URL("../.local/pi/node_modules/@earendil-works/pi-coding-agent/dist/index.js", import.meta.url);
test("Pi SDK loads the installed extension and transfers only the active branch offline", {
  skip: !existsSync(sdk) && "Install the local Pi runtime to run the integration test",
}, async t => {
  const root = mkdtempSync(join(tmpdir(), "piharness-handoff-"));
  const cwd = join(root, "测试项目");
  const agentDir = join(root, "agent");
  const extensions = join(root, "pi-extensions");
  const sessions = [];
  const env = { PI_OFFLINE: "1", PI_CODING_AGENT_DIR: agentDir };
  const original = Object.fromEntries(Object.keys(env).map(key => [key, process.env[key]]));
  t.after(() => {
    for (const session of sessions) session.dispose();
    for (const [key, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    rmSync(root, { recursive: true, force: true });
  });
  Object.assign(process.env, env);
  for (const dir of [cwd, agentDir, extensions]) mkdirSync(dir);
  for (const name of ["piharness-tools.ts", "handoff.ts"]) {
    copyFileSync(new URL("../pi-extensions/" + name, import.meta.url), join(extensions, name));
  }
  const pi = await import(sdk.href);
  const modelRuntime = await pi.ModelRuntime.create({
    authPath: join(agentDir, "auth.json"), modelsPath: null, allowModelNetwork: false, refreshOnCreate: false,
  });
  const attempts = t.mock.method(modelRuntime, "streamSimple", () => assert.fail("unexpected inference"));
  async function open(id, sessionManager = pi.SessionManager.inMemory(cwd)) {
    const settingsManager = pi.SettingsManager.inMemory();
    const resourceLoader = new pi.DefaultResourceLoader({
      cwd, agentDir, settingsManager, additionalExtensionPaths: [join(extensions, "piharness-tools.ts")],
      noExtensions: true, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true,
    });
    await resourceLoader.reload();
    assert.deepEqual(resourceLoader.getExtensions().errors, []);
    assert.ok(resourceLoader.getExtensions().extensions.some(extension => extension.commands.has("handoff")));
    const { session } = await pi.createAgentSession({
      cwd, agentDir, settingsManager, sessionManager, resourceLoader, modelRuntime, tools: [],
      model: { id, name: id, provider: "offline-test", api: "openai-completions", contextWindow: 4096,
        input: ["text"], reasoning: false, maxTokens: 512 },
    });
    sessions.push(session);
    const notices = [];
    await session.bindExtensions({
      uiContext: { notify: (text, type) => notices.push({ text, type }) },
      commandContextActions: { waitForIdle: () => session.waitForIdle() },
    });
    return {
      session,
      async run(action) {
        notices.length = 0;
        await session.prompt("/handoff " + action);
        assert.equal(attempts.mock.callCount(), 0);
        return notices.at(-1)?.text ?? "";
      },
    };
  }

  const source = pi.SessionManager.inMemory(cwd);
  source.appendMessage({ role: "user", content: "summarized history" });
  const keep = source.appendMessage({ role: "user", content: "修复导航" });
  const split = source.appendCompaction("Goal: 完成网站", keep, 1200, { failures: ["raw error"] });
  source.appendMessage({ role: "assistant", content: [{ type: "text", text: "discarded branch" }] });
  source.branch(split);
  source.appendMessage({ role: "assistant", content: [
    { type: "text", text: "导航已更新" },
    { type: "toolCall", id: "a", name: "edit", arguments: { path: "页面.ts" } },
    { type: "toolCall", id: "b", name: "bash", arguments: { command: "private command" } },
  ] });
  source.appendMessage({ role: "toolResult", toolName: "edit", toolCallId: "a", isError: false, content: [] });
  source.appendMessage({ role: "toolResult", toolName: "bash", toolCallId: "b", isError: true,
    content: [{ type: "text", text: "raw output" }] });
  writeFileSync(join(cwd, "页面.ts"), "initial");
  const first = await open("model-one", source);
  assert.match(await first.run("save 检查链接"), /Handoff saved/);
  const directory = join(root, ".local", "handoffs");
  const [filename] = readdirSync(directory);
  const file = join(directory, filename);
  const saved = readFileSync(file, "utf8");
  assert.doesNotMatch(saved, /summarized history|discarded branch|raw error|raw output|private command/);
  assert.deepEqual(JSON.parse(saved).handoff, {
    goal: "完成网站", next: "检查链接", progress: "导航已更新", files: ["页面.ts"], failures: ["bash"],
  });
  const second = await open("model-two");
  const preview = await second.run("show");
  assert.match(preview, /model-one/);
  assert.doesNotMatch(preview, /Changed since save/);
  assert.equal(second.session.messages.length, 0);
  // Before the first post-compaction reply, Pi reports unknown usage even with retained turns.
  for (const [length, fits] of [[60, true], [12000, false]]) {
    const compacted = pi.SessionManager.inMemory(cwd);
    const retained = compacted.appendMessage({ role: "user", content: "x".repeat(length) });
    compacted.appendCompaction("Goal: Test limits", retained, 16000);
    const target = await open("compacted", compacted);
    assert.equal(target.session.getContextUsage().tokens, null);
    const previous = compacted.getLeafId();
    const notice = await target.run("resume");
    if (fits) {
      assert.equal(compacted.getLeafEntry().type, "custom_message", notice);
    } else {
      assert.match(notice, /Resume in a new session/);
      assert.equal(compacted.getLeafId(), previous);
    }
  }
  writeFileSync(join(cwd, "页面.ts"), "different file");
  assert.match(await second.run("show"), /Changed since save\n页面.ts/);
  await second.run("resume");
  assert.equal(second.session.model.id, "model-two");
  const injected = pi.convertToLlm(second.session.messages);
  assert.equal(injected.length, 1);
  assert.match(injected[0].content[0].text, /检查链接/);
  assert.match(injected[0].content[0].text, /Changed since save/);
  assert.match(await second.run("resume"), /Already loaded/);
  assert.equal(second.session.messages.length, 1);
  assert.match(await second.run("save"), /Handoff saved/);
  assert.deepEqual(JSON.parse(readFileSync(file, "utf8")).handoff, JSON.parse(saved).handoff);

  // A record saved with older redaction rules may contain credentials and extra fields.
  const legacy = JSON.parse(saved);
  legacy.handoff.next = "Check --token ExampleSecret";
  legacy.handoff.debug = "raw output";
  writeFileSync(file, JSON.stringify(legacy));
  const other = await open("model-three");
  await other.run("resume");
  const entry = other.session.sessionManager.getLeafEntry();
  assert.equal(entry.type, "custom_message");
  assert.doesNotMatch(JSON.stringify(entry), /ExampleSecret|raw output/);
  assert.equal(entry.details.handoff.next, "Check [redacted]");

  for (const invalid of ["{", JSON.stringify({ ...legacy, id: "not-an-id" }),
    JSON.stringify({ ...legacy, stamps: [{}] }), JSON.stringify({ ...legacy, workspace: "different" })]) {
    writeFileSync(file, invalid);
    assert.match(await second.run("resume"), /接力失败/);
    assert.equal(second.session.messages.length, 1);
  }
  assert.match(await second.run("clear"), /handoff cleared/);
  assert.equal(existsSync(file), false);
  assert.match(await second.run("show"), /暂无接力/);
});
