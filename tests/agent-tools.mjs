import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

const packages = new URL("../.local/pi/node_modules/@earendil-works/", import.meta.url);
const sdk = new URL("pi-coding-agent/dist/index.js", packages);
const builtins = new URL("./extensions/index.js", sdk);
const extras = ["pi-shell-jobs", "pi-file-diff"].map(name =>
  fileURLToPath(new URL("../.local/agent-tools/node_modules/" + name, import.meta.url)));
const ready = process.platform === "win32" && [sdk, builtins, new URL("./codemode/index.js", builtins),
  ...extras.map(p => join(p, "src", "index.ts"))].every(file => existsSync(file));

test("Pi runs Codemode, shell jobs and file receipts together and enforces planning mode", {
  skip: !ready && "Requires Windows, the local Pi runtime and installed optional agent tools",
  timeout: 45000,
}, async t => {
  const root = mkdtempSync(join(tmpdir(), "piharness-tools-"));
  const cwd = join(root, "workspace"), agentDir = join(root, "agent");
  const env = { PI_OFFLINE: "1", PI_CODING_AGENT_DIR: agentDir, PI_SKIP_VERSION_CHECK: "1",
    HOME: root, USERPROFILE: root, TEMP: root, TMP: root };
  const original = Object.fromEntries(Object.keys(env).map(key => [key, process.env[key]]));
  let session, modelRuntime;
  t.after(async () => {
    await session?.extensionRunner.emit({ type: "session_shutdown", reason: "quit" });
    session?.dispose();
    await modelRuntime?.dispose();
    for (const [key, value] of Object.entries(original)) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
    rmSync(root, { recursive: true, force: true, maxRetries: 5 });
  });
  Object.assign(process.env, env);
  mkdirSync(cwd);
  mkdirSync(agentDir);
  writeFileSync(join(agentDir, "file-diff.json"), JSON.stringify({ bashTracking: "off" }));
  writeFileSync(join(cwd, "one.txt"), "first-marker\n");
  writeFileSync(join(cwd, "two.txt"), "second-marker\n");

  const pi = await import(sdk.href);
  const { builtInExtensions } = await import(builtins.href);
  const { createAssistantMessageEventStream } = await import(new URL("pi-ai/dist/index.js", packages));
  modelRuntime = await pi.ModelRuntime.create({
    authPath: join(agentDir, "auth.json"), modelsPath: null, allowModelNetwork: false, refreshOnCreate: false,
  });
  const settingsManager = pi.SettingsManager.inMemory({
    packages: extras,
    extensions: [fileURLToPath(new URL("../pi-extensions/piharness-tools.ts", import.meta.url))],
    defaultTools: ["read", "powershell", "edit", "write", "grep", "find", "ls", "codemode", "tool_search"],
    compaction: { enabled: false }, retry: { enabled: false },
  });
  const liveUnity = process.env.PIHARNESS_TEST_UNITY_MCP === "1";
  if (liveUnity) settingsManager.setProjectTrusted(true);
  const resourceLoader = new pi.DefaultResourceLoader({
    cwd, agentDir, settingsManager, extensionFactories: builtInExtensions,
    noSkills: true, noPromptTemplates: true, noThemes: true, noContextFiles: true,
  });
  await resourceLoader.reload();
  assert.deepEqual(resourceLoader.getExtensions().errors, []);

  // Script only the assistant's tool decisions. Pi dispatches the actual tools and events.
  let next, sequence = 0;
  const requests = [];
  t.mock.method(modelRuntime, "hasConfiguredAuth", () => true);
  t.mock.method(modelRuntime, "streamSimple", async (model, context, options) => {
    const tools = session.getActiveToolNames().map(name => ({ type: "function", function: { name } }));
    requests.push(await options.onPayload({ messages: context.messages, tools }));
    const call = next;
    next = undefined;
    const content = call ? [{ type: "toolCall", id: "id" + ++sequence, ...call }] : [{ type: "text", text: "done" }];
    const cost = { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 };
    const message = {
      role: "assistant", api: model.api, provider: model.provider, model: model.id, timestamp: Date.now(),
      usage: { input: 200, output: 100, cacheRead: 0, cacheWrite: 0, totalTokens: 300, cost },
      content, stopReason: call ? "toolUse" : "stop",
    };
    const stream = createAssistantMessageEventStream();
    stream.push({ type: "done", reason: message.stopReason, message });
    stream.end();
    return stream;
  });
  const manager = pi.SessionManager.inMemory(cwd);
  ({ session } = await pi.createAgentSession({
    cwd, agentDir, settingsManager, resourceLoader, sessionManager: manager, modelRuntime,
    model: { id: "bonsai-2.5-27b", name: "Offline", provider: "piharness", api: "openai-completions",
      contextWindow: 65536, input: ["text"], reasoning: false, maxTokens: 512 },
  }));
  await session.bindExtensions({ uiContext: { confirm:async title=>liveUnity && title==="Start local Unity MCP and connect?", notify() {}, setStatus() {}, setWidget() {} } });
  const active = session.getActiveToolNames();
  for (const name of ["exec_command", "write_stdin", "codemode", "edit", "write"]) assert.ok(active.includes(name), name);
  const call = async (name, args, blocked = false) => {
    next = { name, arguments: args };
    const start = session.messages.length;
    await session.prompt("Use " + name + " in the test workspace.");
    const result = session.messages.slice(start).find(m => m.role === "toolResult" && m.toolName === name);
    assert.ok(result, "Missing tool result for " + name + " / " + session.messages.at(-1)?.errorMessage);
    assert.equal(result.isError, blocked, result.content[0].text);
    return result;
  };

  assert.ok(active.includes("tool_search"));
  await session.prompt("打开 Unity 并连接 MCP");
  assert.deepEqual(requests.at(-1).tools.map(t=>t.function.name),["unity_connect"]);
  if(liveUnity){
    const {createServer}=await import("node:net");
    const probe=createServer();
    await new Promise(resolve=>probe.listen(0,"127.0.0.1",resolve));
    const port=probe.address().port;
    await new Promise(resolve=>probe.close(resolve));
    mkdirSync(join(root,".codex"));
    writeFileSync(join(root,".codex/config.toml"),'[mcp_servers.unityMCP]\nurl="http://127.0.0.1:'+port+'/mcp"');
    async function instances(args={}){
      next={name:"unity_connect",arguments:args};
      await session.prompt("连接Unity MCP");
      const msg=session.messages.at(-2);
      assert.equal(msg.isError,false,msg.content[0].text);
      return JSON.parse(msg.content[0].text).candidates;
    }
    assert.deepEqual(await instances(),[]);
    const socket=new WebSocket("ws://127.0.0.1:"+port+"/hub/plugin");
    try{
      await new Promise((resolve,reject)=>{
        const timer=setTimeout(()=>reject(Error("Plugin registration timed out")),5000);
        socket.onopen=()=>socket.send(JSON.stringify({type:"register",project_name:"PiFixture",project_hash:"123412341234",unity_version:"2022.3.62f3"}));
        socket.onmessage=e=>{if(JSON.parse(e.data).type==="registered"){clearTimeout(timer);resolve()}};
        socket.onerror=reject;
      });
      assert.match(JSON.stringify(await instances()),/PiFixture/);
      assert.deepEqual(await instances({project:"AnotherProject"}),[]);
    }finally{socket.close()}
  }
  assert.ok(!active.includes("webfetch") && !active.includes("document_read"));
  next={name:"websearch",arguments:{query:"fictional app editor"}};
  await session.prompt("帮我把D盘某应用的最新存档修改为100个JP，工作区有副本");
  assert.match(session.messages.at(-2).content[0].text,/original Chinese/);
  await session.prompt("结合本地 one.txt 查找有没有现成的工具");
  assert.ok(session.getActiveToolNames().includes("websearch"));
  assert.ok(!requests.at(-1).tools.some(t=>["websearch","tool_search"].includes(t.function.name)));
  const found = await call("tool_search", { query: "knowledge_search", limit: 1 });
  assert.deepEqual(found.details.loaded, ["knowledge_search"]);
  assert.ok(session.getActiveToolNames().includes("knowledge_search"));
  await session.prompt("结合演示文稿的演讲者备注和最新决定总结项目");
  assert.ok(session.getActiveToolNames().includes("document_read"));
  await session.prompt("请只读总结 report.pptx");
  assert.deepEqual(requests.at(-1).tools.map(t => t.function.name), ["document_read"]);
  assert.ok(!session.getActiveToolNames().includes("knowledge_search"));
  await session.prompt("Read https://example.org/ for the public documentation");
  assert.ok(session.getActiveToolNames().includes("webfetch"));
  assert.ok(!session.getActiveToolNames().includes("document_read"));
  await session.prompt("/plan on");
  await session.prompt("联网查询 https://example.org/");
  assert.ok(!requests.at(-1).tools.some(t => ["webfetch", "websearch", "tool_search"].includes(t.function.name)));
  await session.prompt("/plan off");

  const job = await call("exec_command", { cmd: "Start-Sleep -Milliseconds 1200; Write-Output 'job-finished'",
    shell: "powershell", yield_time_ms: 250, timeout_seconds: 12 });
  assert.ok(Number.isInteger(job.details.session_id), job.content[0].text);
  const poll = await call("write_stdin", { session_id: job.details.session_id, chars: "", yield_time_ms: 10000 });
  assert.equal(poll.details.exit_code, 0, poll.content[0].text);
  assert.match(poll.content[0].text, /job-finished/);

  const unicode = await call("exec_command", {
    cmd: 'powershell -NoProfile -Command "Get-Item one.txt | ForEach-Object { $_.Name + \'中文\' }"',
    yield_time_ms: 10000,
  });
  assert.match(unicode.content[0].text, /one\.txt中文/);
  const batch = await call("codemode", {
    code: 'return await Promise.all(["one.txt", "two.txt"].map(path => tools.read({path})));',
  });
  assert.match(batch.content.map(part => part.text).join("\n"), /first-marker[\s\S]*second-marker/);
  assert.deepEqual(batch.nestedCalls.calls.map(c => [c.name, c.status]), [["read", "ok"], ["read", "ok"]]);
  assert.deepEqual(batch.details.calls.map(c => c.id), batch.nestedCalls.calls.map(c => c.id));
  const receipts = () => manager.getBranch().filter(e => e.type === "custom" && e.customType === "pi-file-diff-summary");
  assert.equal(receipts().length, 0);
  await session.prompt("/plan on");
  const denied = await call("write", { path: "blocked.txt", content: "never" }, true);
  assert.match(denied.content[0].text, /Read-only planning/);
  assert.ok(!requests.at(-1).tools.some(tool => tool.function.name === "write"));
  assert.ok(!existsSync(join(cwd, "blocked.txt")));
  assert.equal(receipts().length, 0);
  await session.prompt("/plan off");
  await call("edit", { path: "one.txt", edits: [{ oldText: "first-marker", newText: "edited-marker" }] });
  await call("write", { path: "added.txt", content: "created-marker\n" });
  assert.equal(readFileSync(join(cwd, "one.txt"), "utf8"), "edited-marker\n");
  assert.equal(readFileSync(join(cwd, "added.txt"), "utf8"), "created-marker\n");
  assert.deepEqual(receipts().map(e => e.data.entries.map(f => f.path)), [["one.txt"], ["added.txt"]]);

  // The real runner must apply the same permission gate to Codemode children.
  const outside = await call("write", { path:"../outside.txt", content:"outside" }, true);
  assert.match(outside.content[0].text, /Approval required/);
  await call("codemode", {
    code: 'try { await tools.write({path:"../outside.txt",content:"outside"}); } catch { return "denied"; }',
  });
  assert.equal(existsSync(join(root, "outside.txt")), false);

  const before = requests.length;
  const files = await call("codemode", {
    code: 'await tools.write({path:"bad.json",content:"{"}); return await tools.write({path:"good.json",content:"{}"});',
  });
  assert.deepEqual(files.details.piHarnessFiles.map(row => [row.path, row.piHarnessCheck]),
    [["bad.json", "syntax failed"], ["good.json", "syntax passed"]]);
  assert.equal(files.details.piHarnessCheck, "syntax failed");
  assert.equal(requests.length - before, 3, "one call, one completion and exactly one shared review");
  assert.match(JSON.stringify(requests.at(-1).messages.at(-1)), /bad\.json/);
});
