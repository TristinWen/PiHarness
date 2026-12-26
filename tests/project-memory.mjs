import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { buildHandoff, registerHandoff } from "../pi-extensions/handoff.ts";

test("handoffs keep requirements near the end of long turns without leaking secrets", () => {
  const content = "Background ".repeat(180) + ". Do not package. 必须保留旧配置。password=ExampleSecret";
  const result = buildHandoff([{ type: "message", message: { role: "user", content } }], "");
  assert.ok(result.goal.length <= 600);
  assert.deepEqual(result.constraints, ["Do not package.", "必须保留旧配置。"]);
  assert.doesNotMatch(JSON.stringify(result), /ExampleSecret/);
});

test("project notes are scoped to persisted local sessions and never append chat history", async t => {
  const root = mkdtempSync(join(tmpdir(), "piharness-project-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const cwd = join(root, "工程");
  mkdirSync(cwd);
  const context = {
    cwd, model: { provider: "piharness", contextWindow: 4096 }, ui: { notify: s => s },
    getContextUsage: () => ({ tokens: 50 }), sessionManager: { getSessionFile: () => "test.jsonl" },
  };
  function open(ctx = context) {
    let run, transform, notification;
    registerHandoff({
      registerCommand(name, command) { if (name === "memory") run = command.handler; },
      on(name, handler) { if (name === "context") transform = handler; },
    }, root);
    return {
      async command(action) {
        await run(action, { ...ctx, ui: { notify: text => { notification = text; } } });
        return notification;
      },
      inject(messages) { return transform({ messages }, ctx); },
    };
  }
  const first = open();
  const initial = [{ role: "user", content: "continue" }];
  assert.equal(await first.inject(initial), undefined);
  assert.match(await first.command("set test API_KEY=ExampleSecret"), /credentials/);
  assert.match(await first.command("set API_KEY ExampleSecret"), /memory set/);
  assert.match(await first.command("set ../other data"), /memory set/);
  assert.equal(existsSync(join(root, ".local")), false);
  assert.match(await first.command("set 框架 Unity 2022.3"), /note saved/);
  const next = open({ ...context, sessionManager: { getSessionFile: () => "second.jsonl" } });
  assert.match(await next.command("show"), /Unity 2022.3/);
  assert.match(await next.command("set 框架 Unity 2023"), /note saved/);
  const result = await next.inject(initial);
  assert.deepEqual(initial, [{ role: "user", content: "continue" }]);
  assert.equal(result.messages.length, 2);
  assert.equal(result.messages[0].role, "custom");
  assert.match(result.messages[0].content, /reference only.*\n\[框架\] Unity 2023/);
  assert.doesNotMatch(result.messages[0].content, /2022/);
  for (const ctx of [
    { ...context, cwd: root }, { ...context, getContextUsage: () => ({ tokens: 3000 }) },
    { ...context, model: { provider: "openai" } },
    { ...context, sessionManager: { getSessionFile: () => undefined } },
  ]) assert.equal(await open(ctx).inject(initial), undefined);
  assert.match(await open({ ...context, sessionManager: { getSessionFile: () => undefined } })
    .command("set tmp secret"), /非临时会话/);
  assert.match(await first.command("set large " + "界".repeat(300)), /note saved/);
  const limited = await next.inject(initial);
  assert.ok(Buffer.byteLength(limited.messages[0].content) <= 512);
  assert.doesNotMatch(limited.messages[0].content, /界/);
  assert.match(limited.messages[0].content, /2023/);
  assert.match(await next.command("forget large"), /removed/);
  const dir = join(root, ".local", "project-memory");
  const file = join(dir, readdirSync(dir)[0]);
  const record = JSON.parse(readFileSync(file, "utf8"));
  assert.equal(record.notes.length, 1);
  record.notes[0].saved -= 91 * 86400000;
  writeFileSync(file, JSON.stringify(record));
  assert.match(await first.command("show"), /stale/);
  assert.equal(await first.inject(initial), undefined);
  writeFileSync(file, "{");
  assert.equal(await next.inject(initial), undefined);
  assert.match(await first.command("set key new"), /Cannot access/);
  assert.match(await first.command("clear"), /cleared/);
  assert.equal(existsSync(file), false);
});

test("full project notes never evict earlier decisions without an explicit replacement", async t => {
  const root = mkdtempSync(join(tmpdir(), "piharness-notes-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  let run, result;
  registerHandoff({
    registerCommand(name, command) { if (name === "memory") run = command.handler; },
  }, root);
  const ctx = {
    cwd: root, model: { provider: "piharness" }, sessionManager: { getSessionFile: () => "test.jsonl" },
    ui: { notify: text => { result = text; } },
  };
  for (let i = 0; i < 12; i++) await run("set name" + i + " score", ctx);
  await run("set extra " + "x".repeat(300), ctx);
  assert.match(result, /上限/);
  await run("set name4 " + "x".repeat(301), ctx);
  assert.match(result, /300/);
  await run("set name4 updated", ctx);
  await run("show", ctx);
  assert.match(result, /name4 updated/);
  assert.match(result, /name0 score/);
  assert.doesNotMatch(result, /extra|name4 score/);
});
