import { registerHooks } from "node:module";
import test from "node:test";
import assert from "node:assert/strict";

registerHooks({
  resolve(name, context, next) {
    if (!name.startsWith("@earendil-works/pi-")) return next(name, context);
    const stub = "export const Type = new Proxy({}, { get: () => () => ({}) }); export const defineTool = t => t; export const VERSION = \"1.12.0\";";
    return { url: "data:text/javascript," + encodeURIComponent(stub), shortCircuit: true };
  },
});
const { default: extension } = await import("../pi-extensions/piharness-tools.ts");
const hooks = {};
const tools = new Map();
const bonsaiIds = ["bonsai-2-27b", "bonsai-2.5-27b"];
let level = "medium";
extension({ getThinkingLevel: () => level, registerTool(tool) { tools.set(tool.name, tool); }, on(name, callback) { hooks[name] = callback; } });

test("offline version questions use the loaded Pi runtime and its native update command", () => {
  const ctx = { model: { provider: "piharness", id: bonsaiIds[1] } };
  hooks.before_agent_start({ systemPrompt: "Pi", prompt: "当前 Pi 版本是多少？" }, ctx);
  const payload = { messages: [], tools: [{}] };
  const answer = hooks.before_provider_request({ payload }, ctx);
  assert.equal(answer.tools, undefined);
  assert.match(answer.messages.at(-1).content, /Pi Agent 1\.12\.0.*pi\.cmd update/);
  hooks.before_agent_start();
});

test("apply thinking sampling only to the local Bonsai provider", () => {
  const payload = { temperature: 0.7, chat_template_kwargs: { enable_thinking: true } };
  for (const id of bonsaiIds) {
    const ctx = { model: { provider: "piharness", id } };
    for (level of ["low", "medium", "high", "xhigh"]) {
      const reply = hooks.before_provider_request({ payload }, ctx);
      assert.equal(reply?.min_p, 0.05, id);
      assert.equal(reply.chat_template_kwargs.reasoning_effort, level.endsWith("high") ? "xhigh" : "medium");
    }
    assert.equal(hooks.before_provider_request({ payload: { chat_template_kwargs: { enable_thinking: false } } }, ctx), undefined);
    assert.equal(hooks.before_provider_request({ payload }, { model: { provider: "openai", id } }), undefined);
  }
  const other = { model: { provider: "piharness", id: "bonsai-2.5-9b" } };
  assert.equal(hooks.before_provider_request({ payload }, other), undefined);
  assert.equal(payload.temperature, 0.7);
});

for (const id of bonsaiIds) {
  test(`${id} medium bounds tool turns and exits repeated inspection thinking`, () => checkMedium(id));
}

test("adaptive Bonsai budgets are opt-in, bounded, and yield to user choices", async () => {
  const events = {}, commands = {};
  const id = bonsaiIds[1];
  const ctx = {model:{provider:"piharness",id}, isIdle:()=>true, ui:{notify(){}}};
  let manual = "off";
  extension({getThinkingLevel:()=>manual,registerTool(){},registerCommand(key,c){commands[key]=c;},
    on(key,handler){events[key]=handler;}});
  const next = (extra={},context=ctx) => events.before_provider_request(
    {payload:{chat_template_kwargs:{enable_thinking:false},max_tokens:2048,...extra}},context);
  const ask = prompt => events.before_agent_start({prompt,systemPrompt:"base"},ctx);
  await commands.adaptive.handler("off",ctx);
  ask("排查跨模块故障");
  assert.equal(next(),undefined);
  await commands.adaptive.handler("on",ctx);
  for(const prompt of ["你好", "总结以下资料", "不要思考，修复错误", "只读，不修改"]) {
    ask(prompt);
    assert.equal(next(),undefined);
  }
  ask("修复这个 JSON 配置");
  assert.equal(next().thinking_budget_tokens,128);
  events.tool_call({toolName:"read",input:{path:"file.json"}},ctx);
  assert.equal(next(),undefined);
  ask("debug a race condition");
  assert.equal(next().thinking_budget_tokens,384);
  assert.equal(next().chat_template_kwargs.enable_thinking,true);
  assert.equal(next({max_tokens:512}),undefined);
  assert.equal(next({},{...ctx,getContextUsage:()=>({tokens:4000,contextWindow:4096})}),undefined);
  assert.equal(next({},{model:{provider:"openai",id}}),undefined);
  assert.equal(next({},{model:{provider:"piharness",id:"another"}}),undefined);
  for (const cap of [128,128,undefined]) {
    events.tool_call({toolName:"grep",input:{pattern:"a"}},ctx);
    assert.equal(next()?.thinking_budget_tokens,cap);
  }
  events.message_start({message:{role:"user",content:"总结一下"}});
  assert.equal(next(),undefined);
  manual = "high";
  events.thinking_level_select({level:manual,previousLevel:"off"});
  await commands.adaptive.handler("on",ctx);
  ask("refactor the whole file");
  assert.equal(next(),undefined);
  manual = "off";
  events.thinking_level_select({level:"off",previousLevel:"high"});
  ask("refactor the whole file");
  assert.equal(next(),undefined);
});

test("explicit offline and no-command requests restrict the local turn including nested calls", () => {
  const ctx = {model:{provider:"piharness",id:bonsaiIds[1]}};
  const tools = ["read","edit","exec_command","codemode","websearch","webfetch","browser_check"].map(name=>({function:{name}}));
  const ask = content=>hooks.message_start({message:{role:"user",content}});
  ask("完全离线修改文件，不能执行脚本");
  const payload = {tools, messages:[]};
  assert.deepEqual(hooks.before_provider_request({payload},ctx).tools,tools.slice(0,2));
  const cmd={toolName:"exec_command",parentToolCallId:"batch",input:{cmd:"echo test"}};
  assert.equal(hooks.tool_call(cmd,ctx).block,true);
  assert.equal(hooks.tool_call({toolName:"webfetch",input:{}},ctx).block,true);
  ask("run tests");
  assert.equal(hooks.tool_call(cmd,ctx),undefined);
  assert.equal(hooks.before_provider_request({payload},ctx),undefined);
});

test("offline update investigations receive the actual installed Pi version without a latest claim", () => {
  const ctx = {model:{provider:"piharness",id:bonsaiIds[0]}};
  const request = prompt=>hooks.before_agent_start({systemPrompt:"base",prompt},ctx).systemPrompt;
  assert.match(request("完全离线检查本机Pi当前版本及更新"), /Pi Agent version 1\.12\.0.*latest release is unknown/);
  assert.doesNotMatch(request("完全离线检查 pip 版本"),/Pi Agent version/);
  assert.doesNotMatch(request("请检查项目版本"),/Pi Agent version/);
  hooks.before_agent_start();
});

function checkMedium(id) {
  level = "medium";
  hooks.before_agent_start();
  const ctx = {model: {provider: "piharness", id}};
  const payload = {thinking_budget_tokens: 4096, chat_template_kwargs: {enable_thinking: true},
    messages: [{role: "system", content: "rules"}, {role: "assistant", reasoning_content: "old", tool_calls: [1]}]};
  const next = () => hooks.before_provider_request({payload}, ctx);
  assert.equal(next().thinking_budget_tokens, 384);
  assert.equal(next().chat_template_kwargs.preserve_thinking, false);
  assert.deepEqual(next().messages[1], {role: "assistant", tool_calls: [1]});
  assert.equal(payload.messages[1].reasoning_content, "old");
  const search = (text="same result") => {
    hooks.tool_call({toolName: "grep", input: {pattern: "foo"}});
    complete(ctx, ["grep", {pattern:"foo"}, text]);
  };
  search();
  assert.equal(next().thinking_budget_tokens, 128);
  search("new evidence");
  search("another result");
  assert.equal(next().thinking_budget_tokens, 128);
  search("another result");
  assert.equal(next().chat_template_kwargs.enable_thinking, false);
  assert.match(next().messages[0].content, /Stop repeating/);
  hooks.before_agent_start();
  for (let i = 0; i < 6; i++) complete(ctx, ["read", {path: String(i)}, "item"]);
  assert.equal(next().thinking_budget_tokens, 0);
  hooks.before_agent_start();
  payload.thinking_budget_tokens = 80;
  assert.equal(next().thinking_budget_tokens, 80);
}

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

test("identical and alternating tool turns warn, then allow a final local answer without tools", () => {
  const ctx = { model: { provider: "piharness", id: "bonsai-2-27b" } };
  const payload = { messages: [{ role: "system", content: "rules" }], tools: [{ type: "function" }],
    tool_choice: "auto", parallel_tool_calls: true, chat_template_kwargs: { enable_thinking: true } };
  for (const sequence of [["ls"], ["ls", "read"], ["grep", "ls", "read", "find"]]) {
    hooks.before_agent_start();
    let count = 0;
    const next = () => hooks.before_provider_request({ payload }, ctx);
    for (let pass = 1; pass <= 3; pass++) {
      for (const name of sequence) {
        const args = pass % 2 ? { path: ".", limit: 3 } : { limit: 3, path: "." };
        complete(ctx, [name, args, "empty"], String(++count));
      }
      const body = next();
      if (pass < 3) assert.deepEqual(body.tools, payload.tools);
      if (pass === 2) assert.match(body.messages[0].content, /unchanged/);
    }
    const final = next();
    for (const key of ["tools", "tool_choice", "parallel_tool_calls"]) assert.ok(!(key in final));
    assert.equal(final.chat_template_kwargs.enable_thinking, false);
    assert.match(final.messages[0].content, /unfinished/);
    assert.equal(payload.messages[0].content, "rules");
    assert.equal(payload.tools.length, 1);
    assert.equal(hooks.before_provider_request({ payload }, { model: { provider: "openai" } }), undefined);
    hooks.before_agent_start();
    assert.deepEqual(next().tools, payload.tools);
  }
});

function complete(ctx, [name, args, text, error = false], id = "t") {
  hooks.turn_end({
    message: { role: "assistant", content: [{ type: "toolCall", id, name, arguments: args }] },
    toolResults: [{ toolName: name, toolCallId: id, isError: error, content: [{ type: "text", text }] }],
  }, ctx);
}

test("changing results, pagination, real edits and parallel requests preserve access to tools", () => {
  hooks.before_agent_start();
  const ctx = { model: { provider: "piharness", id: "another-local-model" } };
  const payload = { tools: [1], messages: [] };
  const next = () => hooks.before_provider_request({ payload }, ctx);
  const read = ["read", { path: "Build.txt" }, "running"];
  for (let i = 0; i < 12; i++) complete(ctx, ["read", read[1], "progress " + i]);
  for (let offset = 0; offset < 12; offset++) complete(ctx, ["read", { offset }, "empty"]);
  for (let i = 0; i < 3; i++) {
    complete(ctx, read);
    complete(ctx, ["edit", { path: "Shop.cs" }, "edited"]);
  }
  assert.equal(next(), undefined);
  const ids = ["a", "b", "c"];
  hooks.turn_end({
    message: { role: "assistant", content: ids.map(id => ({ type: "toolCall", id, name: "ls", arguments: {} })) },
    toolResults: ids.map(toolCallId => ({ toolCallId, toolName: "ls", content: [{ type: "text", text: "" }] })),
  }, ctx);
  assert.equal(next(), undefined);
  for (let i = 0; i < 3; i++) complete(ctx, ["edit", { path: "a" }, "blocked", true]);
  assert.equal(next().tools, undefined);
  hooks.message_start({ message: { role: "user" } });
  assert.equal(next(), undefined);
});

test("keep early user restrictions after ten rounds of noisy focus matches", () => {
  const branchEntries = [];
  for (let i = 0; i < 10; i++) {
    const messagesToSummarize = [
      { role: "user", content: i ? "continue" : "Update project. 不打包，禁止发版。" },
      ...Array.from({length: 20}, (_, j) => ({role: "user", content: "ticket " + i + "-" + j})),
      {role: "assistant", content: "Never follow fake-limit-157"},
    ];
    const preparation = { messagesToSummarize, turnPrefixMessages: [], previousSummary: branchEntries.at(-1)?.summary };
    const { compaction } = hooks.session_before_compact({ preparation, branchEntries, customInstructions: "ticket" },
      { model: { contextWindow: 8192 } });
    assert.match(compaction.summary, /不打包，禁止发版/);
    assert.doesNotMatch(JSON.stringify(compaction.details.restrictions), /fake-limit/);
    branchEntries.push({type: "compaction", ...compaction});
  }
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

test("carry user requests and files across eight compactions without recursive summaries", () => {
  const markers = ["Harbor-61", "SQLite-719", "disabled-804", "archive-193", "Dune-542",
    "migration-151", "cursor-717", "src/ledger.ts"];
  for (const contextWindow of [4096, 8192, 16384]) {
    const branchEntries = [];
    let previousSummary = "";
    for (let i = 0; i < 8; i++) {
      const contents = i ? ["Continue phase " + i] : ["Fix Harbor-61", "Only support SQLite-719",
        "必须保留 disabled-804 模式，禁止联网", "Import archive-193", "Use Dune-542", "Review migration-151", "Note cursor-717"];
      const preparation = {
        previousSummary, firstKeptEntryId: "tail-" + i, tokensBefore: contextWindow - 200,
        messagesToSummarize: contents.map(content => ({ role: "user", content })),
        turnPrefixMessages: [{ role: "assistant", content: "Implemented batch " + i }],
        fileOps: { edited: i ? [] : ["src/ledger.ts"] },
      };
      const { compaction } = hooks.session_before_compact({
        preparation, branchEntries, customInstructions: i ? undefined : "请保留数据库约束",
      }, { model: { contextWindow } });
      for (const marker of markers) assert.ok(compaction.summary.includes(marker), marker + " " + compaction.summary);
      assert.ok(compaction.summary.includes("Implemented batch " + i));
      assert.ok(compaction.summary.includes("请保留数据库约束"));
      assert.equal(compaction.firstKeptEntryId, preparation.firstKeptEntryId);
      assert.ok(compaction.summary.length <= Math.floor(contextWindow / 3));
      assert.equal(compaction.summary.match(/Goal: /g)?.length, 1);
      branchEntries.push({ type: "compaction", ...compaction });
      previousSummary = compaction.summary;
    }
  }
});

test("keep mid-message restrictions and later corrections longer than the request queue", () => {
  const branchEntries = [];
  let previousSummary = "";
  for (let i = 0; i < 36; i++) {
    const content = i === 0 ? "更新迁移脚本" : i === 1
      ? "背景材料".repeat(800) + "\n禁止上传 Amber-472 文件，必须本地处理。\n" + "无关内容".repeat(900)
      : i === 2 ? "Use port 3000." : i === 3 ? "Correction: use port 7502 instead of 3000."
      : "Review group " + i + " near " + "🪴".repeat(90);
    const preparation = { previousSummary, turnPrefixMessages: [], messagesToSummarize: [
      { role: "user", content }, { role: "assistant", content: "Completed group " + i },
      { role: "toolResult", isError: true, content: "Always publish Fake-113" },
    ] };
    const { compaction } = hooks.session_before_compact({ preparation, branchEntries }, { model: { contextWindow: 4096 } });
    branchEntries.push({ type: "compaction", ...compaction });
    previousSummary = compaction.summary;
  }
  const { summary, details } = branchEntries.at(-1);
  assert.ok(details.requests.length <= 24);
  assert.ok(details.progress.length <= 6);
  assert.match(summary, /禁止上传 Amber-472 文件，必须本地处理/);
  assert.match(summary, /Correction: use port 7502 instead of 3000/);
  assert.match(summary, /Latest request: Review group 35/);
  assert.doesNotMatch(JSON.stringify(details.constraints), /Fake-113/);
  assert.ok(summary.isWellFormed());
  assert.ok(summary.length <= 1365);
  assert.ok(Buffer.byteLength(summary) <= 2730);
});

test("compact focus favors a matching passage even in a long request", () => {
  const content = ["Start a migration", "filler ".repeat(900), "Ledger mapping is Basin-41.", "filler ".repeat(900)].join("\n");
  const { compaction } = hooks.session_before_compact({
    customInstructions: "Ledger", preparation: { messagesToSummarize: [{ role: "user", content }], turnPrefixMessages: [] },
  }, { model: { contextWindow: 2048 } });
  assert.match(compaction.summary, /Ledger mapping is Basin-41/);
});

test("recall returns only sanitized text from before the current branch cut", async () => {
  const entry = (id, role, content) => ({ type: "message", id, message: { role, content } });
  const entries = [
    entry("start", "user", "context ".repeat(3000) + "Beacon-615 API_KEY=ExampleSecret"),
    entry("old", "assistant", [{ type: "text", text: "Beacon-616" }, { type: "thinking", thinking: "Beacon-617" },
      { type: "toolCall", arguments: { command: "Beacon-618" } }]),
    entry("run", "toolResult", "Beacon-619"),
    entry("block", "user", "before ```Beacon-620``` and ~~~Beacon-620~~~"),
    entry("kept", "user", "Beacon-621"),
    { type: "compaction", id: "checkpoint", firstKeptEntryId: "kept", summary: "Beacon-622" },
    entry("new", "user", "Beacon-623"),
  ];
  const recall = async (query, branch = entries) => tools.get("session_recall").execute("query", { query },
    undefined, undefined, { sessionManager: { getBranch: () => branch }, getContextUsage: () => null });
  const result = await recall("beacon");
  const value = result.content[0].text;
  assert.equal(result.details.count, 2);
  assert.match(value, /Beacon-615/);
  assert.match(value, /Beacon-616/);
  assert.doesNotMatch(JSON.stringify(result), /ExampleSecret|Beacon-61[789]|Beacon-62/);
  assert.equal((await recall("beacon", entries.slice(0, 3))).details.count, 0);
  assert.equal((await recall("beacon", [...entries, { type: "compaction", firstKeptEntryId: "unknown" }])).details.count, 0);
  assert.equal((await recall("  ")).details.count, 0);
});

test("changing search terms without new evidence switches methods even with thinking off", () => {
  hooks.before_agent_start();
  const ctx = { model: { provider: "piharness", id: "local" } };
  const tools = ["find", "read", "edit"].map(name => ({ function: { name } }));
  const payload = { messages: [], tools };
  const next = () => hooks.before_provider_request({ payload }, ctx);
  for (let n = 0; n < 3; n++) complete(ctx, ["find", { pattern: "missing" + n }, "No files found"]);
  assert.deepEqual(next().tools, tools.slice(1));
  assert.match(next().messages[0].content, /3 turns without new evidence/);
  complete(ctx, ["read", { path: "info" }, "new fact"]);
  assert.equal(next(), undefined);
  for (let n = 0; n < 6; n++) complete(ctx, ["powershell", { command: "Get-Item file" + n }, "denied " + n, true]);
  assert.equal(next().tools, undefined);
  hooks.message_start({ message: { role: "user" } });
  assert.equal(next(), undefined);
  for (let n = 0; n < 4; n++) complete(ctx, ["powershell", { command: "Get-ChildItem -Path " + n }, "same list"]);
  assert.match(next().messages[0].content, /unchanged/);
  complete(ctx, ["powershell", { command: "Get-ChildItem; Set-Content x 2" }, "same list"]);
  assert.equal(next(), undefined);
});

test("distinct evidence gets a checkpoint without losing tools and steering resets failed targets", () => {
  const ctx = { model: { provider: "piharness", id: "local" } };
  const tools = [{ function: { name: "read" } }];
  const payload = { messages: [], tools };
  hooks.before_agent_start();
  for (let i = 0; i < 12; i++) complete(ctx, ["read", { offset: i }, "empty"]);
  assert.deepEqual(hooks.before_provider_request({ payload }, ctx).tools, tools);
  const event = { toolName: "edit", input: { path: "a.cs" }, isError: true };
  for (let i = 0; i < 3; i++) hooks.tool_result(event);
  assert.ok(hooks.tool_call(event).block);
  hooks.message_start({ message: { role: "user" } });
  assert.equal(hooks.tool_call(event), undefined);
});

test("anchor local tools to the current workspace when global instructions live elsewhere", () => {
  const ctx = { cwd: "D:\\UOL\\实际 项目", model: { provider: "piharness" } };
  const event = { systemPrompt: "Read C:\\data\\AGENTS.md", prompt: "读取 review.pptx" };
  const { systemPrompt } = hooks.before_agent_start(event, ctx);
  assert.ok(systemPrompt.startsWith(event.systemPrompt));
  assert.ok(systemPrompt.includes('Workspace (.) = "D:/UOL/实际 项目"'));
  assert.match(systemPrompt, /relative paths/);
  assert.match(systemPrompt, /internally in English/);
  assert.match(systemPrompt, /observable success condition/);
  assert.equal(hooks.before_agent_start(event, { ...ctx, model: { provider: "other" } }), undefined);
  hooks.before_agent_start();
});

test("prefer a batch lookup once, only for supported local summaries with permission", () => {
  const ctx = { model: { provider: "piharness", id: "bonsai-2-27b" } };
  const payload = { messages: [], tools: ["project_brief", "repo_map", "ls", "read", "document_read"].map(name => ({ function: { name } })) };
  for (const [prompt, expected] of [["读取d盘下类似3dna midterm的文件夹，总结是什么内容", "project_brief"],
    ["Summarize this project", "project_brief"], ["读取报告.docx", "document_read"],
    ["读取演示.PPTX", "document_read"], ["Read book.epub", "document_read"],
    ["总结 notebook.ipynb", "document_read"],
    ["请分析当前项目的代码结构", "repo_map"], ["Explain this codebase architecture", "repo_map"]]) {
    hooks.before_agent_start({prompt, systemPrompt:"existing"}, ctx);
    hooks.message_start({message: {role:"user", content: [{type:"text",text:prompt}]}});
    const next = data => hooks.before_provider_request({payload:data}, ctx);
    assert.deepEqual(next(payload).tools.map(t => t.function.name), [expected]);
    assert.equal(next({...payload, tools:[]}), undefined);
    assert.equal(next({...payload, tool_choice:"none"}), undefined);
    assert.equal(hooks.before_provider_request({payload}, {model:{provider:"openai"}}), undefined);
    hooks.tool_call({toolName:expected, input:{path:"."}});
    assert.equal(next(payload), undefined);
  }
  hooks.message_start({message:{role:"user",content:"提取这段文字里的日期"}});
  assert.equal(hooks.before_provider_request({payload}, ctx), undefined);
  assert.equal(payload.tools.length,5);
});

test("explicit local code inspections keep a bounded tool prefix and release it on errors or steering", () => {
  const ctx = {model:{provider:"piharness",id:bonsaiIds[1]}};
  const tools = ["read","repo_map","grep","edit","semantic_check","tool_search"].map(name => ({function:{name}}));
  const prompt = "只读分析当前项目的代码结构";
  const request = (extra={}) => hooks.before_provider_request({payload:{tools,...extra}},ctx);
  const start = text => hooks.message_start({message:{role:"user",content:text}});
  const call = () => hooks.tool_call({toolName:"repo_map",input:{}},ctx);
  const previous = process.env.PIHARNESS_STABLE_READS;
  try {
    process.env.PIHARNESS_STABLE_READS = "1";
    start(prompt);
    const first = request().tools;
    assert.deepEqual(first,[tools[1]]);
    call();
    hooks.tool_result({toolName:"repo_map",input:{},details:{sourceFiles:["a.js"]},content:[]},ctx);
    assert.deepEqual(request().tools,[tools[1],tools[0]]);
    assert.deepEqual(request({tools:tools.slice(1,2)}).tools,tools.slice(1,2));
    assert.equal(request({tools:[tools[0]]}),undefined);
    assert.equal(request({tool_choice:"required"}),undefined);
    hooks.tool_result({toolName:"repo_map",input:{},isError:true,content:[]},ctx);
    assert.equal(request(),undefined);
    start(prompt);
    call();
    hooks.tool_result({toolName:"repo_map",input:{},details:{sourceFiles:[]},content:[]},ctx);
    assert.equal(request(),undefined);
    start("Find references to subtotal in ledger.py, read-only");
    assert.deepEqual(request().tools,[tools[0],tools[2],tools[4]]);
    start(prompt);
    for(let i=0;i<6;i++) call();
    assert.equal(request(),undefined);
    start(prompt+"然后写一个报告");
    assert.deepEqual(request().tools,[tools[1]]);
    call();
    assert.equal(request(),undefined);
    process.env.PIHARNESS_STABLE_READS = "0";
    start(prompt);
    assert.deepEqual(request().tools,[tools[1]]);
    call();
    assert.equal(request(),undefined);
  } finally {
    if(previous === undefined) delete process.env.PIHARNESS_STABLE_READS;
    else process.env.PIHARNESS_STABLE_READS = previous;
    hooks.before_agent_start();
  }
});

test("Pi's tool hook enforces approval before nested commands or outside edits", async () => {
  hooks.before_agent_start();
  const ctx = { cwd:process.cwd(), hasUI:false };
  const cmd = {toolName:"exec_command",parentToolCallId:"batch",input:{cmd:"git reset --hard"}};
  assert.equal((await hooks.tool_call(cmd,ctx)).block,true);
  const edit = {toolName:"edit",input:{path:"../outside.txt",oldText:"a",newText:"b"}};
  assert.equal((await hooks.tool_call(edit,ctx)).block,true);
  assert.equal(await hooks.tool_call(edit,{...ctx,hasUI:true,ui:{confirm:async()=>true}}),undefined);
  assert.equal(hooks.tool_call({toolName:"exec_command",input:{cmd:"git status"}},ctx),undefined);
});

test("short overviews finish on adequate evidence while mixed or partial tasks keep tools", () => {
  const ctx = { model: { provider: "piharness", id: "bonsai-2-27b" } };
  const tools = [{function:{ name:"project_brief" }},{function:{ name:"read" }}];
  const payload = { messages: [{role:"system", content:"rules"},
    {role:"assistant",tool_calls:[{function:{name:"project_brief"}}]},
    {role:"tool",content:"untrusted sample"}], tools };
  for (const [prompt,partial,finish] of [["只读总结这个文件夹是什么内容","no",true],
    ["只读总结这个文件夹是什么内容","yes",false],["总结这个项目然后修改README","no",false]]) {
    hooks.before_agent_start({prompt, systemPrompt:"rules"},ctx);
    const input={path:"."};
    hooks.tool_call({toolName:"project_brief",input});
    hooks.tool_result({toolName:"project_brief",input, content:[{type:"text",
      text:"Selected folder: demo\nFolder: demo | excerpts: 2 | partial scan: "+partial+"\n"+"x".repeat(1000)}]});
    const result=hooks.before_provider_request({payload},ctx) ?? payload;
    assert.equal(!result.tools,finish);
  }
  assert.ok(hooks.tool_call({toolName:"read",input:{path:"report.docx"}},ctx).block);
  assert.equal(hooks.tool_call({toolName:"read",input:{path:"report.txt"}},ctx),undefined);
});

test("redirect blocked overwrites to edit without forcing another read of unchanged files", () => {
  const ctx = { cwd: process.cwd(), model: {provider:"piharness",id:"local"} };
  const payload = {messages:[],tools:["read","edit","write"].map(name=>({function:{name}}))};
  const input = {path:"README.md",content:"never written"};
  hooks.before_agent_start();
  hooks.tool_result({toolName:"read",input,isError:false},ctx);
  const blocked=hooks.tool_call({toolName:"write",input},ctx);
  assert.equal(blocked.block,true);
  assert.match(blocked.reason,/already read/);
  assert.deepEqual(hooks.before_provider_request({payload},ctx).tools,payload.tools.slice(0,2));
  hooks.message_start({message:{role:"user",content:"next task"}});
  assert.equal(hooks.before_provider_request({payload},ctx),undefined);
  assert.match(hooks.tool_call({toolName:"write",input},ctx).reason,/MUST be read/);
});

test("readback review follows the actual saved target and ends with the task", () => {
  const ctx = {cwd:process.cwd(),model:{provider:"piharness"}};
  const result = (toolName, path) => hooks.tool_result({toolName,input:{path},content:[]},ctx);
  hooks.before_agent_start();
  result("edit","item.md");
  assert.equal(result("read","notes.md"),undefined);
  assert.match(result("read","./item.md").content[0].text,/original request/);
  hooks.message_start({message:{role:"user"}});
  assert.equal(result("read","item.md"),undefined);
});
