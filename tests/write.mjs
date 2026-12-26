import assert from "node:assert/strict";
import { existsSync, linkSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { homedir, tmpdir } from "node:os";
import { isAbsolute, join, relative } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

const sdk = new URL("../.local/pi/node_modules/@earendil-works/pi-coding-agent/dist/index.js", import.meta.url);
test("Pi write protection uses the native mutation queue and respects the session tool selection", {
  skip: !existsSync(sdk) && "Install the local Pi runtime to run the integration test",
}, async t => {
  const root = mkdtempSync(join(tmpdir(), "piharness-write-"));
  const cwd = join(root, "workspace");
  const agentDir = join(root, "agent");
  const env = { PI_OFFLINE: "1", PI_CODING_AGENT_DIR: agentDir };
  const original = Object.fromEntries(Object.keys(env).map(key => [key, process.env[key]]));
  const sessions = [];
  let modelRuntime;
  t.after(async () => {
    for (const session of sessions) session.dispose();
    await modelRuntime?.dispose();
    for (const [key, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    rmSync(root, { recursive: true, force: true });
  });
  Object.assign(process.env, env);
  mkdirSync(cwd);
  mkdirSync(agentDir);
  const pi = await import(sdk.href);
  modelRuntime = await pi.ModelRuntime.create({
    authPath: join(agentDir, "auth.json"), modelsPath: null, allowModelNetwork: false, refreshOnCreate: false,
  });
  t.mock.method(modelRuntime, "streamSimple", () => assert.fail("Unexpected model request"));
  async function open({ settings, extensionFactories, ...options } = {}) {
    const settingsManager = pi.SettingsManager.inMemory(settings ?? {});
    const resourceLoader = new pi.DefaultResourceLoader({
      cwd, agentDir, settingsManager, extensionFactories,
      additionalExtensionPaths: [fileURLToPath(new URL("../pi-extensions/piharness-tools.ts", import.meta.url))],
      noExtensions: true, noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true,
    });
    await resourceLoader.reload();
    assert.deepEqual(resourceLoader.getExtensions().errors, []);
    const { session } = await pi.createAgentSession({
      cwd, agentDir, settingsManager, resourceLoader, modelRuntime, sessionManager: pi.SessionManager.inMemory(cwd),
      model: { id: "local", name: "Offline", provider: "piharness", api: "openai-completions",
        contextWindow: 65536, input: ["text"], reasoning: false, maxTokens: 512 },
      ...options,
    });
    sessions.push(session);
    const before = session.getActiveToolNames();
    await session.bindExtensions({ uiContext: { notify() {} } });
    assert.deepEqual(session.getActiveToolNames(), before);
    return session;
  }

  await t.test("inactive, excluded and unregistered writes remain disabled", async () => {
    for (const options of [
      { noTools: "all" }, { noTools: "builtin" }, { tools: ["read"] },
      { excludeTools: ["write"] }, { tools: ["-write"] }, { settings: { defaultTools: ["read"] } },
    ]) {
      const session = await open(options);
      assert.ok(!session.getActiveToolNames().includes("write"));
      if (options.tools?.includes("read") || options.excludeTools || options.noTools === "all") {
        assert.equal(session.getToolDefinition("write"), undefined);
      }
    }
  });
  await t.test("custom writers from the SDK and other extensions are left in place", async () => {
    const userTool = { ...pi.createWriteToolDefinition(cwd), description: "Remote writer" };
    for (const options of [{ extensionFactories: [api => api.registerTool(userTool)] }, { customTools: [userTool] }]) {
      const session = await open(options);
      assert.equal(session.getToolDefinition("write").description, "Remote writer");
    }
  });
  await t.test("same-batch writes and aliases cannot replace the first result", async () => {
    const session = await open();
    assert.ok(session.getActiveToolNames().includes("write"));
    const tool = session.getToolDefinition("write");
    const write = (path, content) => tool.execute("id", { path, content }, undefined, undefined, { cwd });
    const target = join(cwd, "资料", "one file.txt");
    const url = pathToFileURL(target).href;
    const results = await Promise.allSettled([write("资料/one file.txt", "first"), write(url, "second")]);
    assert.deepEqual(results.map(r => r.status), ["fulfilled", "rejected"]);
    assert.match(results[1].reason.message, /blocked/);
    await assert.rejects(write(target, "replace"), /blocked/);
    const homePath = relative(homedir(), target);
    if (!isAbsolute(homePath)) await assert.rejects(write("~/" + homePath, "replace"), /blocked/);
    assert.equal(readFileSync(target, "utf8"), "first");
    const empty = join(cwd, "empty.txt");
    writeFileSync(empty, "");
    await write(empty, "填入");
    assert.equal(readFileSync(empty, "utf8"), "填入");
    const linked = join(cwd, "linked.txt");
    writeFileSync(linked, "");
    linkSync(linked, join(cwd, "alias.txt"));
    await assert.rejects(write(linked, "replace"), /blocked/);
    assert.equal(readFileSync(linked, "utf8"), "");
  });
});
