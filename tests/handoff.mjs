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
  for (const name of readdirSync(new URL("../pi-extensions/", import.meta.url)).filter(file => file.endsWith(".ts"))) {
    const url = new URL("../pi-extensions/" + name, import.meta.url);
    copyFileSync(url, join(extensions, name));
  }
  const pi = await import(sdk.href);
  const modelRuntime = await pi.ModelRuntime.create({
    authPath: join(agentDir, "auth.json"), modelsPath: null, allowModelNetwork: false, refreshOnCreate: false,
  });
  const attempts = t.mock.method(modelRuntime, "streamSimple", () => assert.fail("unexpected inference"));
  async function open(id, sessionManager = pi.SessionManager.inMemory(cwd), settings = {}, provider = "offline-test") {
    const settingsManager = pi.SettingsManager.inMemory(settings);
    const resourceLoader = new pi.DefaultResourceLoader({
      cwd, agentDir, settingsManager, additionalExtensionPaths: [join(extensions, "piharness-tools.ts")],
      noExtensions: true, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true,
    });
    await resourceLoader.reload();
    assert.deepEqual(resourceLoader.getExtensions().errors, []);
    assert.ok(resourceLoader.getExtensions().extensions.some(extension => extension.commands.has("handoff")));
    const { session } = await pi.createAgentSession({
      cwd, agentDir, settingsManager, sessionManager, resourceLoader, modelRuntime, tools: [],
      model: { id, name: id, provider, api: "openai-completions", contextWindow: 4096,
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
        await session.prompt(action.startsWith("/") ? action : "/handoff " + action);
        assert.equal(attempts.mock.callCount(), 0);
        return notices.at(-1)?.text ?? "";
      },
    };
  }

  await t.test("local project notes survive session switches and compaction without entering history", async () => {
    const saved = () => pi.SessionManager.create(cwd, join(root, "sessions"));
    const live = await open("local", saved(), {}, "piharness");
    assert.match(await live.run("/memory set 框架 Unity 2022"), /note saved/);
    const manager = saved();
    const id = manager.appendMessage({ role: "user", content: "continue" });
    manager.appendCompaction("Goal: Verify", id, 1200);
    const next = await open("another-local", manager, {}, "piharness");
    const input = next.session.messages;
    assert.equal(next.session.getContextUsage().tokens, null);
    const output = await next.session.extensionRunner.emitContext(input);
    assert.match(output[0].content, /Unity 2022/);
    assert.doesNotMatch(JSON.stringify(manager.getEntries()), /Unity 2022/);
    const temporary = await open("temp", pi.SessionManager.inMemory(cwd), {}, "piharness");
    const external = await open("external", saved());
    for (const client of [temporary, external]) {
      assert.deepEqual(await client.session.extensionRunner.emitContext(input), input);
    }
    assert.match(await next.run("/memory clear"), /cleared/);
    assert.deepEqual(await next.session.extensionRunner.emitContext(input), input);
  });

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
  legacy.handoff.constraints = ["Must hide --token ExampleSecret", { raw: "raw output" }];
  legacy.handoff.debug = "raw output";
  writeFileSync(file, JSON.stringify(legacy));
  const other = await open("model-three");
  await other.run("resume");
  const entry = other.session.sessionManager.getLeafEntry();
  assert.equal(entry.type, "custom_message");
  assert.doesNotMatch(JSON.stringify(entry), /ExampleSecret|raw output/);
  assert.equal(entry.details.handoff.next, "Check [redacted]");
  assert.deepEqual(entry.details.handoff.constraints, ["Must hide [redacted]"]);

  for (const invalid of ["{", JSON.stringify({ ...legacy, id: "not-an-id" }),
    JSON.stringify({ ...legacy, stamps: [{}] }), JSON.stringify({ ...legacy, workspace: "different" })]) {
    writeFileSync(file, invalid);
    assert.match(await second.run("resume"), /接力失败/);
    assert.equal(second.session.messages.length, 1);
  }
  assert.match(await second.run("clear"), /handoff cleared/);
  assert.equal(existsSync(file), false);
  assert.match(await second.run("show"), /暂无接力/);

  await t.test("manual compaction carries active-branch checkpoints into later handoffs", async () => {
    const history = pi.SessionManager.inMemory(cwd);
    const original = history.appendMessage({ role: "user", content: "already summarized" });
    const keep = history.appendMessage({ role: "user", content: "保留现有接口" });
    // Pi does not merge file operations from extension-generated summaries into preparation.fileOps.
    const branch = history.appendCompaction("Goal: 迁移项目", keep, 1000, {
      goal: "迁移项目", modifiedFiles: ["legacy.ts"], progress: ["已迁移入口"],
    }, true);
    history.appendMessage({ role: "user", content: "unrelated request" });
    history.appendCompaction("Goal: unrelated task", keep, 1200, {
      goal: "unrelated task", modifiedFiles: ["unrelated.ts"],
    }, true);
    history.branch(branch);
    const target = await open("offline-compaction", history, { compaction: { keepRecentTokens: 1 } });
    const focus = "重点保留兼容性约束";
    const checkpoints = [];
    // Pi collects fileOps from calls before seeing whether those calls completed.
    history.appendMessage({ role: "assistant", content: [
      { type: "toolCall", id: "rejected", name: "write", arguments: { path: "rejected.ts" } },
      { type: "toolCall", id: "retry", name: "edit", arguments: { path: "step1.ts" } },
    ] });
    for (const toolCallId of ["rejected", "retry"]) {
      history.appendMessage({ role: "toolResult", toolCallId, isError: true,
        content: [{ type: "text", text: "Edit rejected" }] });
    }
    for (const round of [1, 2, 3]) {
      history.appendMessage({ role: "assistant", content: [
        { type: "text", text: "已完成阶段 " + round },
        { type: "toolCall", id: "edit-" + round, name: "edit", arguments: { path: "step" + round + ".ts" } },
      ] });
      history.appendMessage({ role: "toolResult", toolName: "edit", toolCallId: "edit-" + round, isError: false, content: [] });
      const latest = history.appendMessage({ role: "user", content: "请继续阶段 " + (round + 1) });
      // AgentSession.compact is Pi's /compact entry point, including its custom instruction argument.
      const result = await target.session.compact(round === 3 ? focus : undefined);
      assert.ok(!result.details.modifiedFiles.includes("rejected.ts"));
      assert.ok(result.details.modifiedFiles.includes("step1.ts"));
      assert.equal(result.firstKeptEntryId, latest);
      assert.equal(history.getLeafEntry().fromHook, true);
      assert.doesNotMatch(JSON.stringify(result), /unrelated|already summarized/);
      checkpoints.push(result);
    }
    assert.equal(attempts.mock.callCount(), 0);
    // A missing summary detail is distinct from losing the underlying conversation.
    assert.ok(history.getBranch().some(entry => entry.id === original));
    assert.ok(!history.buildContextEntries().some(entry => entry.id === original));
    assert.equal(history.buildContextEntries().filter(entry => entry.type === "compaction").length, 1);
    const leaf = history.getLeafId();
    assert.match(await target.run("/recall summarized"), /already summarized/);
    assert.match(await target.run("/recall unrelated"), /No matching/);
    assert.match(await target.run("/recall 请继续阶段 4"), /No matching/);
    assert.equal(history.getLeafId(), leaf);
    assert.match(await target.run("save"), /Handoff saved/);
    const { handoff } = JSON.parse(readFileSync(file, "utf8"));
    assert.doesNotMatch(JSON.stringify(handoff), /unrelated|already summarized/);
    assert.equal(handoff.goal, "迁移项目");
    assert.equal(handoff.next, "请继续阶段 4");
    assert.match(handoff.progress, /已完成阶段 3/);
    assert.deepEqual(handoff.constraints, ["保留现有接口"]);
    const resumed = pi.SessionManager.inMemory(cwd);
    const next = await open("new-model", resumed, { compaction: { keepRecentTokens: 1 } });
    await next.run("resume");
    assert.match(resumed.getLeafEntry().content, /保留现有接口/);
    resumed.appendMessage({ role: "user", content: "继续迁移" });
    resumed.appendMessage({ role: "assistant", content: "已经完成第四阶段" });
    resumed.appendMessage({ role: "user", content: "继续" });
    const again = await next.session.compact();
    assert.match(again.summary, /迁移项目/);
    assert.match(again.summary, /保留现有接口/);
    assert.match(again.summary, /legacy\.ts/);
    const expected = ["legacy.ts", "step1.ts", "step2.ts", "step3.ts"];
    assert.deepEqual({
      checkpoints: checkpoints.map(item => [...item.details.modifiedFiles].sort()),
      files: [...handoff.files].sort(),
      focus: checkpoints.at(-1).summary.includes(focus),
    }, {
      checkpoints: [expected.slice(0, 2), expected.slice(0, 3), expected],
      files: expected, focus: true,
    });
  });
});
