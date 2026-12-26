import test from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { registerPiVersion } from "../pi-extensions/pi-version.ts";

const pkg = "@earendil-works/pi-coding-agent";

function fixture(t) {
  const home = mkdtempSync(join(tmpdir(), "pi-version 测试 "));
  t.after(() => rmSync(home, { recursive: true, force: true }));
  const dir = join(home, ".local/pi/node_modules", pkg);
  mkdirSync(dir, { recursive: true });
  const save = version => writeFileSync(join(dir, "package.json"), JSON.stringify({ name: pkg, version }));
  save("1.11.0");
  const fetch = t.mock.method(globalThis, "fetch", async () => { throw Error("offline"); });
  const install = t.mock.fn(async (root, version) => {
    assert.equal(root, home);
    save(version);
  });
  const notices = [];
  const ctx = { waitForIdle: t.mock.fn(async () => {}), ui: { notify: msg => notices.push(msg) } };
  let handler;
  registerPiVersion({ registerCommand(name, cmd) {
    assert.equal(name, "pi-version");
    handler = cmd.handler;
  } }, home, install);
  return { fetch, install, ctx, run: async args => { await handler(args, ctx); return notices.at(-1); } };
}

test("Pi version status, malformed arguments and reinstalling the same version stay offline", async t => {
  const { run, fetch, install } = fixture(t);
  assert.match(await run(""), /1\.11\.0/);
  for (const input of ["install", "upgrade", "install latest", "install 1.2.3-rc.0", "install 1.02.3",
    "install 1.2.3;foo", "install 1.2.3 --force", "install ../dir", "install v1.2.3"]) {
    assert.match(await run(input), /\/pi-version install/);
  }
  assert.match(await run("install 1.11.0"), /1\.11\.0/);
  assert.equal(fetch.mock.callCount(), 0);
  assert.equal(install.mock.callCount(), 0);
});

test("latest checks the official scoped package with a deadline and never installs", async t => {
  const { run, fetch, install } = fixture(t);
  assert.match(await run("latest"), /offline/);
  fetch.mock.mockImplementation(async (url, opts) => {
    assert.equal(decodeURIComponent(url), "https://registry.npmjs.org/" + pkg + "/latest");
    assert.ok(opts.signal instanceof AbortSignal);
    return Response.json({ name: pkg, version: "2.0.0" });
  });
  assert.match(await run("latest"), /1\.11\.0.*\/pi-version install 2\.0\.0/s);
  fetch.mock.mockImplementation(async () => Response.json({ name: "other", version: "9.9.9" }));
  assert.doesNotMatch(await run("latest"), /9\.9\.9/);
  assert.equal(install.mock.callCount(), 0);
});

test("install waits for idle, verifies activated metadata and reports restart", async t => {
  const { run, fetch, install, ctx } = fixture(t);
  assert.match(await run("install 1.12.0"), /1\.12\.0.*restart/is);
  assert.equal(ctx.waitForIdle.mock.callCount(), 1);
  assert.equal(install.mock.callCount(), 1);
  assert.equal(fetch.mock.callCount(), 0);
  install.mock.mockImplementation(async () => {});
  assert.match(await run("install 1.13.0"), /verification failed/i);
  install.mock.mockImplementation(async () => { throw Error("locked"); });
  assert.match(await run("install 1.13.0"), /locked/i);
  assert.match(await run(""), /1\.12\.0/);
});

test("host version hints are confined to local informational prompts", async () => {
  const {hostQuestion} = await import("../pi-extensions/pi-version.ts");
  for (const prompt of ["告诉我当前 Pi 版本及如何升级，暂时不安装，不联网。", "What version of Pi is installed?",
    "当前 Pi Agent 版本是多少", "当前 Node.js 版本"]) assert.ok(hostQuestion(prompt),prompt);
  for (const prompt of ["更新当前Pi版本", "当前 Pi 版本与最新版本对比", "Update installed Pi version", "What version of pip?",
    "修改项目依赖里的 Node 版本", "current project node version", "What Pi version should I install?"])
    assert.equal(hostQuestion(prompt),false,prompt);
});
