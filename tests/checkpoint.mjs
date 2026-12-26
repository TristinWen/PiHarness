import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, linkSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

registerHooks({
  resolve(name, context, next) {
    if (!name.startsWith("@earendil-works/pi-")) return next(name, context);
    const stub = "export const Type = new Proxy({}, {get: () => () => ({})}); export const defineTool = t => t;";
    return { url: "data:text/javascript," + encodeURIComponent(stub), shortCircuit: true };
  },
});
const { registerCheckpoint } = await import("../pi-extensions/checkpoint.ts");

function fixture(t) {
  const root = mkdtempSync(join(tmpdir(), "pi-checkpoint-"));
  t.after(() => rmSync(root, { recursive: true, force: true, maxRetries: 5 }));
  const cwd = join(root, "work");
  mkdirSync(cwd);
  const git = (...args) => execFileSync("git", ["--literal-pathspecs", ...args], { cwd, encoding: "utf8" });
  git("init", "-q");
  git("config", "core.autocrlf", "false");
  const put = (file, content) => writeFileSync(join(cwd, file), content);
  const get = file => readFileSync(join(cwd, file), "utf8");
  const file = "项目 [1].txt";
  put(file, "staged\n");
  put("other", "untouched\n");
  git("add", "--", file, "other");
  const index = () => readFileSync(join(cwd, ".git/index"));
  const original = "\ufeffuser edit\r\nline2\r\n";
  put(file, original);
  put("other", "unrelated");
  const ctx = { cwd, hasUI: true, ui: { confirm: async () => false } };
  let tool, serial = 0;
  const hooks = {};
  const before = registerCheckpoint({
    on(name, hook) { hooks[name] = hook; },
    registerTool(t) { tool = t; },
  });
  assert.equal(tool.name, "checkpoint_review");
  assert.equal(tool.exposure, "deferred");
  const review = async (action, path, signal) => (await tool.execute("use", { action, path }, signal, null, ctx)).content[0].text;
  async function change(name, content, params = {}) {
    const call = { toolName: "edit", input: { path: name }, toolCallId: "test-" + ++serial, ...params };
    await before(call, ctx);
    if (!params.isError) put(name, content);
    await hooks.tool_result(call, ctx);
  }
  async function settle(options = {}, context = {}) {
    await hooks.agent_before_settle({ outcome: "completed", context: { pendingMessages: [] }, ...options },
      { ...ctx, model: { provider: "piharness" }, isProjectTrusted: () => true, hasPendingMessages: () => false, ...context });
    return before.readReview();
  }
  return { root, ctx, git, get, put, file, index, original, hooks, change, review, settle };
}

test("tracked edits and codemode children restore exact task bytes without touching the Git index or unrelated files", async t => {
  const { git, get, file, index, original, hooks, change, review, ctx } = fixture(t);
  const before = index();
  hooks.before_agent_start();
  await change(file, "first\n", { parentToolCallId: "batch" });
  await change(file, "second\n");
  await change(file, "failed", { isError: true });
  hooks.before_agent_start();
  assert.equal(await review("list"), file);
  const diff = await review("preview", file);
  assert.match(diff, /user edit/);
  assert.match(diff, /\+second/);
  assert.doesNotMatch(diff, /unrelated/);
  assert.match(await review("restore", file), /cancelled/);
  assert.equal(get(file), "second\n");
  ctx.ui.confirm = async (_title, message) => message.includes(diff);
  assert.match(await review("restore", file), /Restored/);
  assert.equal(get(file), original);
  assert.equal(get("other"), "unrelated");
  assert.deepEqual(index(), before);
  assert.equal(git("stash", "list"), "");
  assert.match(await review("list"), /No automatic/);
});

test("a new task or an intervening change records a new baseline and navigation expires checkpoints", async t => {
  const { hooks, file, get, put, change, review, ctx } = fixture(t);
  await change(file, "first");
  hooks.before_agent_start();
  await change(file, "second");
  assert.match(await review("preview", file), /-first/);
  put(file, "external");
  await change(file, "third");
  ctx.ui.confirm = async () => true;
  await review("restore", file);
  assert.equal(get(file), "external");
  await change(file, "fourth");
  hooks.session_tree();
  assert.match(await review("list"), /No automatic/);
  await change(file, "fifth");
  hooks.session_shutdown();
  assert.match(await review("list"), /No automatic/);
});

test("headless execution, cancellation and edits during confirmation cannot authorize a restore", async t => {
  const { ctx, change, review, get, put, file, git } = fixture(t);
  await change(file, "done");
  ctx.hasUI = false;
  ctx.ui.confirm = async () => true;
  await assert.rejects(review("restore", file), /interactive confirmation/);
  ctx.hasUI = true;
  const abort = new AbortController();
  ctx.ui.confirm = async () => { abort.abort(); return true; };
  assert.match(await review("restore", file, abort.signal), /cancelled/);
  assert.equal(get(file), "done");
  ctx.ui.confirm = async () => { put(file, "outside"); return true; };
  await assert.rejects(review("restore", file), /changed/);
  assert.equal(get(file), "outside");
  put(file, "done");
  git("add", "--", file);
  await assert.rejects(review("restore", file), /index changed/);
  assert.equal(get(file), "done");
});

test("only eligible tracked text targets receive a checkpoint", async t => {
  const { root, ctx, git, put, change, review } = fixture(t);
  for (const [name, data] of [[".env", "SECRET"], ["credentials.json", "{}"],
    ["token.txt", "value"], ["large.md", "x".repeat(524289)], ["private", "password=example"],
    ["binary", Buffer.from([0, 1])], ["untracked", "original"], ["linked", "original"]]) {
    put(name, data);
    if (name !== "untracked") git("add", "--", name);
    if (name === "linked") linkSync(join(ctx.cwd, name), join(root, "other.txt"));
    await change(name, "done");
  }
  await change("new", "new", { toolName: "write" });
  await change("../other.txt", "outside");
  mkdirSync(join(root, "outside"));
  symlinkSync(join(root, "outside"), join(ctx.cwd, "linked-folder"), "junction");
  await change("linked-folder/test.txt", "outside");
  assert.match(await review("list"), /No automatic/);
  put("empty.txt", "");
  git("add", "--", "empty.txt");
  await change("empty.txt", "new text", { toolName: "write" });
  assert.equal(await review("list"), "empty.txt");
  assert.match(await review("preview", "empty.txt"), /\+new text/);
  assert.equal(existsSync(join(ctx.cwd, ".git/refs/stash")), false);
});

test("direct shell targets are tracked while failures, redirected jobs and opaque scripts stay unclaimed", async t => {
  const { file, change, review } = fixture(t);
  const shell = (cmd, details = {}) => ({ toolName: "exec_command", input: { cmd }, details });
  await change(file, "done", shell("Set-Content -LiteralPath '" + file + "' -Value done"));
  assert.equal(await review("list"), file);
  await change("other", "failed", shell("echo error > other", { exit_code: 1 }));
  await change("other", "running", shell("echo job > other", { running: true }));
  await change("other", "script", shell("python task.py"));
  assert.equal(await review("list"), file);
  await change("other", "final", shell("echo final > other", { exit_code: 0 }));
  assert.match(await review("preview", "other"), /-script/);
});

test("review compares just task bytes, preserves CRLF, excludes previous whitespace and never returns source", async t => {
  const { put, get, file, index, change, settle, hooks } = fixture(t);
  const before = index();
  put(file, "prior  \r\nline2\r\n");
  put("other", "<<<<<<< preexisting\n");
  await change(file, "prior  \r\nnew line\r\n");
  assert.equal(await settle(), undefined);
  await change(file, "prior  \r\nNEVER_INCLUDE_THIS  \r\n");
  const warning = await settle();
  assert.ok(warning.includes(file));
  assert.match(warning, /trailing whitespace at line 2/);
  assert.doesNotMatch(warning, /NEVER_INCLUDE_THIS|prior|other|conflict/);
  assert.equal(await settle(), undefined);
  await change(file, "prior  \r\nclean\r\n");
  assert.equal(await settle(), undefined);
  await change(file, "");
  assert.match(await settle(), /became empty/);
  assert.deepEqual(index(), before);
  assert.equal(get("other"), "<<<<<<< preexisting\n");
  await change(file, "stale  \n");
  hooks.before_agent_start();
  assert.equal(await settle(), undefined);
});

test("new files can be checked without offering a restore or claiming existing untracked edits", async t => {
  const { put, change, review, settle } = fixture(t);
  put("untracked", "before");
  await change("untracked", "after \n", { toolName: "write" });
  await change("notes.md", "hard break  \nnext line\n", { toolName: "write" });
  await change("failed.txt", "error  \n", { toolName: "write", isError: true });
  assert.equal(await settle(), undefined);
  await change("new.txt", "content  \n", { toolName: "write" });
  await change("new.txt", "content  \n<<<<<<< new\n");
  const warning = await settle();
  assert.match(warning, /new\.txt.*conflict marker at line 2/);
  assert.doesNotMatch(warning, /untracked|failed|notes/);
  assert.match(await review("list"), /No automatic/);
});

test("review honors abort, trust, pending work, external edits, restore and opt-out", async t => {
  const { put, file, ctx, review, change, settle } = fixture(t);
  await change(file, "trailing  \n");
  assert.equal(await settle({ outcome: "error" }), undefined);
  assert.equal(await settle({ continue: true }), undefined);
  for (const context of [{ isProjectTrusted: () => false }, { signal: { aborted: true } },
    { model: { provider: "other" } }, { hasPendingMessages: () => true }])
    assert.equal(await settle({}, context), undefined);
  const saved = process.env.PIHARNESS_REVIEW;
  try {
    process.env.PIHARNESS_REVIEW = "0";
    assert.equal(await settle(), undefined);
  } finally {
    if (saved === undefined) delete process.env.PIHARNESS_REVIEW;
    else process.env.PIHARNESS_REVIEW = saved;
  }
  assert.match(await settle(), /trailing whitespace/);
  await change(file, "edit  \n");
  put(file, "<<<<<<< external\n");
  assert.equal(await settle(), undefined);
  await change(file, "next  \n");
  ctx.ui.confirm = async () => true;
  await review("restore", file);
  assert.equal(await settle(), undefined);
});

test("Git clean filters cannot execute during automatic checks or previews", async t => {
  const { ctx, git, put, file, change, settle, review } = fixture(t);
  put(".gitattributes", "*.txt filter=example\n");
  git("config", "filter.example.clean", "echo ran > filter-ran.txt; cat");
  await change(file, "changed \n");
  assert.match(await settle(), /trailing whitespace/);
  assert.match(await review("preview", file), /\+changed/);
  assert.equal(existsSync(join(ctx.cwd, "filter-ran.txt")), false);
});
