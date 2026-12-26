import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { durableCompaction } from "../pi-extensions/compaction.ts";
import { buildHandoff, registerHandoff, renderHandoff } from "../pi-extensions/handoff.ts";

const user = content => ({ role: "user", content });
const start = (id, name, args) => ({ role: "assistant", content: [{ type: "toolCall", id, name, arguments: args }] });
const result = (toolCallId, toolName, fields) => ({ role: "toolResult", toolCallId, toolName, ...fields });
const entries = messages => messages.map(message => ({ type: "message", message }));
function checkpoint(messages, previous, fileOps, cwd) {
  const preparation = { messagesToSummarize: messages, turnPrefixMessages: [], fileOps, previousSummary: previous?.summary };
  const { compaction } = durableCompaction({ preparation, branchEntries: previous ? [previous] : [] }, 4096, cwd);
  return { type: "compaction", ...compaction };
}
const plan = [
  { step: "Inspect", status: "completed" }, { step: "Test", status: "pending" },
  { step: "Fix API_KEY=ExampleSecret", status: "in_progress" },
];

test("only successful plan changes replace unfinished steps across compactions and handoffs", () => {
  const messages = [user("Fix sync"), user("Do not publish."),
    ...Array.from({ length: 20 }, (_, n) => user("Keep file " + n)),
    start("1", "update_plan", { plan }), result("1", "update_plan"),
    start("2", "update_plan", { plan: [plan[0]] }), result("2", "update_plan", { isError: true, content: "raw error" }),
    user("continue")];
  const direct = buildHandoff(entries(messages), "");
  let saved = checkpoint(messages);
  for (let i = 0; i < 12; i++) saved = checkpoint([user("继续")], saved);
  const resumed = buildHandoff([saved], "");
  for (const data of [direct, resumed]) {
    assert.deepEqual(data.work.open, ["Fix [redacted]", "Test"]);
    assert.equal(data.next, "Keep file 19");
    assert.ok(data.constraints.includes("Do not publish."));
    assert.match(renderHandoff(data, 4096), /Do not publish/);
    assert.doesNotMatch(JSON.stringify(data), /ExampleSecret|raw error/);
  }
  assert.match(saved.summary, /Unfinished steps: Fix \[redacted\] \| Test/);
  assert.doesNotMatch(JSON.stringify(saved), /ExampleSecret|raw error/);
  const previous = { role: "custom", customType: "piharness-handoff", details: { handoff: resumed } };
  assert.deepEqual(checkpoint([previous]).details.work, direct.work);
  assert.ok(checkpoint([previous]).details.restrictions.includes("Do not publish."));
  const complete = [start("3", "update_plan", { plan: [plan[0]] }), result("3", "update_plan")];
  assert.equal(checkpoint(complete, saved).details.work, undefined);
  assert.equal(buildHandoff([saved, ...entries(complete)], "").work, undefined);
});

test("early failures and limits outrank later routine checks without copying quoted code", () => {
  const messages = [user("Fix sync\n~~~\nMust upload private snippet\n~~~\nDo not post\nKeep logs")];
  for (let i = 0; i < 30; i++) {
    messages.push(start(String(i), "write", { path: i + ".js" }),
      result(String(i), "write", { details: { piHarnessCheck: i ? "syntax passed" : "syntax failed" } }));
  }
  const saved = checkpoint(messages);
  const resumed = buildHandoff([saved], "");
  assert.deepEqual(resumed.constraints, ["Do not post", "Keep logs"]);
  assert.doesNotMatch(JSON.stringify([saved, resumed]), /private snippet/);
  assert.equal(resumed.work.checks.length, 12);
  assert.match(saved.summary, /Recheck: syntax failed · 0.js/);
});

test("nested writes survive a failed parent without treating rejected or unfinished calls as saves", () => {
  const child = (path, status) => ({ name: "edit", status, arguments: { path, newText: "private change" } });
  const messages = [user("修复项目"), start("a", "codemode", { code: "private script" }),
    result("a", "codemode", {
      isError: true, content: "private output", nestedCalls: { calls: [
        child("one.js", "ok"), child("two.js", "error"), child("three.js", "unfinished"),
        child("legacy.js", "ok"), child("../external.js", "ok"), { name: "write", status: "ok", argumentsBytes: 16000 },
      ] },
      details: { piHarnessFiles: [
        { path: "one.js", piHarnessCheck: "syntax failed" }, { path: "four.js", piHarnessCheck: "syntax passed" },
        { path: "five.js", piHarnessCheck: "private status" },
      ] },
    })];
  const saved = checkpoint(messages, null, { edited: ["one.js", "two.js", "three.js", "legacy.js", "../external.js"] });
  const direct = buildHandoff(entries(messages), "");
  assert.deepEqual(direct.files, ["one.js", "legacy.js", "four.js", "five.js"]);
  assert.deepEqual(saved.details.modifiedFiles, direct.files);
  assert.deepEqual(saved.details.work, direct.work);
  assert.deepEqual(direct.work.uncertain, ["edit"]);
  assert.match(saved.summary, /Recheck: syntax failed · one.js/);
  assert.match(renderHandoff(direct, 8192), /保存时检查.*syntax passed · four.js/);
  assert.doesNotMatch(JSON.stringify([saved, direct]), /private|external.js|two.js|three.js/);
  const changed = checkpoint([
    start("b", "edit", { path: "./one.js" }), result("b", "edit", { details: { piHarnessCheck: "syntax passed" } }),
    start("c", "write", { path: "four.js" }), result("c", "write"),
  ], saved);
  assert.deepEqual(changed.details.work.checks, [{ path: "one.js", piHarnessCheck: "syntax passed" }]);
  assert.doesNotMatch(changed.summary, /Recheck:/);
});

test("a codemode fix supersedes an absolute direct check in the current workspace", () => {
  const cwd = join(tmpdir(), "actual-project");
  const file = join(cwd, "sub", "one.js");
  const direct = [start("a", "write", { path: file }),
    result("a", "write", { details: { piHarnessCheck: "syntax failed" } })];
  const nested = [start("b", "codemode", {}), result("b", "codemode", {
    nestedCalls: { calls: [{ name: "edit", status: "ok", arguments: { path: file } }] },
    details: { piHarnessFiles: [{ path: "sub/one.js", piHarnessCheck: "syntax passed" }] },
  })];
  const previous = checkpoint(direct, undefined, undefined, cwd);
  // Simulate an older checkpoint retaining absolute spellings.
  previous.details.modifiedFiles = [file];
  previous.details.work.checks[0].path = file;
  previous.details.progress = ["At save (syntax failed) " + file];
  const saved = checkpoint(nested, previous, { edited: [file] }, cwd);
  const checks = [{ path: "sub/one.js", piHarnessCheck: "syntax passed" }];
  assert.deepEqual(saved.details.work.checks, checks);
  assert.deepEqual(saved.details.modifiedFiles, ["sub/one.js"]);
  assert.doesNotMatch(saved.summary, /Recheck|syntax failed|actual-project/);
  for (const source of [entries([...direct, ...nested]), [previous, ...entries(nested)], [saved]]) {
    const handoff = buildHandoff(source, "", cwd);
    assert.deepEqual(handoff.work.checks, checks);
    assert.deepEqual(handoff.files, ["sub/one.js"]);
    assert.doesNotMatch(renderHandoff(handoff, 4096), /Recheck|syntax failed|actual-project/);
  }
  // An unchecked absolute nested write still invalidates the previous pass.
  const legacy = result("c", "codemode", { nestedCalls: { calls: [
    { name: "write", status: "ok", arguments: { path: file } },
    { name: "write", status: "ok", arguments: { path: join(cwd + "-other", "sub", "one.js") } },
  ] } });
  const changed = checkpoint([legacy], saved, undefined, cwd);
  assert.equal(changed.details.work, undefined);
  assert.deepEqual(changed.details.modifiedFiles, ["sub/one.js"]);
});

test("a legacy handoff with path aliases keeps the right stamp for each file", async t => {
  const root = mkdtempSync(join(tmpdir(), "piharness-aliases-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  for (const file of ["one.js", "two.js"]) writeFileSync(join(root, file), file);
  const source = entries([user("Fix both"), start("a", "write", { path: "one.js" }), result("a", "write"),
    start("b", "edit", { path: "two.js" }), result("b", "edit")]);
  let run, notice;
  registerHandoff({ registerCommand(name, value) { if (name === "handoff") run = value.handler; } }, root);
  const ctx = { cwd: root, ui: { notify: text => { notice = text; } }, waitForIdle: async () => {},
    sessionManager: { buildContextEntries: () => source } };
  await run("save", ctx);
  const directory = join(root, ".local", "handoffs");
  const filename = join(directory, readdirSync(directory)[0]);
  const record = JSON.parse(readFileSync(filename, "utf8"));
  record.handoff.files.unshift(join(root, "one.js"));
  record.stamps.unshift("stale");
  writeFileSync(filename, JSON.stringify(record));
  await run("show", ctx);
  assert.match(notice, /Fix both/);
  assert.doesNotMatch(notice, /Changed since save/);
  writeFileSync(join(root, "two.js"), "different size");
  await run("show", ctx);
  assert.match(notice, /Changed since save\ntwo.js/);
});

test("a bare continue offers a bounded inspection hint solely from the active, persisted local branch", async t => {
  const root = mkdtempSync(join(tmpdir(), "piharness-resume-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  let transform, lookups = 0;
  registerHandoff({ on(name, handler) { if (name === "context") transform = handler; } }, root);
  const saved = checkpoint([user("修复项目。不要发版。"), start("p", "update_plan", { plan }), result("p", "update_plan"),
    start("a", "exec_command", { cmd: "private command" }),
    result("a", "exec_command", { isError: true, content: [{ type: "text", text: "Operation aborted" }] }),
    start("b", "edit", { path: "draft.cs", newText: "private edit" })]);
  const ctx = { model: { provider: "piharness" }, cwd: root, getContextUsage: () => ({ tokens: 100, contextWindow: 4096 }),
    sessionManager: { getSessionFile: () => "test.jsonl", buildContextEntries: () => { lookups++; return [saved]; } } };
  for (const override of [
    { model: { provider: "openai" } }, { sessionManager: { ...ctx.sessionManager, getSessionFile: () => undefined } },
    { getContextUsage: () => ({ tokens: 4000, contextWindow: 4096 }) },
  ]) assert.equal(await transform({ messages: [user("continue")] }, { ...ctx, ...override }), undefined);
  assert.equal(await transform({ messages: [user("继续做另一件事")] }, ctx), undefined);
  assert.equal(lookups, 0);
  const input = [user("继续")];
  const { messages } = await transform({ messages: input }, ctx);
  assert.equal(lookups, 1);
  assert.deepEqual(input, [user("继续")]);
  assert.deepEqual(messages.at(-1), input[0]);
  assert.equal(messages[0].customType, "piharness-resume");
  assert.ok(Buffer.byteLength(messages[0].content) <= 512);
  assert.match(messages[0].content, /勿自动重放/);
  assert.match(messages[0].content, /exec_command/);
  assert.match(messages[0].content, /draft.cs/);
  assert.match(messages[0].content, /Fix \[redacted\]/);
  assert.doesNotMatch(JSON.stringify([messages, saved]), /private|ExampleSecret/);
  assert.equal(existsSync(join(root, ".local")), false);
});
