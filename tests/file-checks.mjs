import test from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { registerFileChecks } from "../pi-extensions/file-checks.ts";

test("file feedback pairs only adjacent tables from the same local task and verifies actual writes", async t => {
  const root = mkdtempSync(join(tmpdir(), "checks-"));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const ctx = { cwd: join(root,"project"), model: { provider: "piharness" } };
  mkdirSync(ctx.cwd);
  for (const f of ["a.csv","b.csv","c.csv","../outside.csv","sample.md"]) writeFileSync(join(ctx.cwd, f),"a\r\n");
  const hooks = {}, calls = [];
  registerFileChecks({ on: (k,v) => hooks[k]=v },async (name, paths) => { calls.push(paths); return "checked"; });
  const read = (path, input={},context=ctx) => hooks.tool_result({ toolName:"read",input:{path,...input},content:[] },context);
  await read("a.csv",{}, {...ctx,model:{provider:"openai"}});
  await read("../outside.csv");
  await read("a.csv",{limit:1});
  assert.equal(calls.length,0);
  await read("a.csv");
  await read("b.csv");
  assert.equal(calls[1][1],calls[0][0]);
  hooks.message_start({message:{role:"user"}});
  await read("c.csv");
  assert.equal(calls[2].length,1);
  for (const content of ["a\n","b"]) {
    const result = await hooks.tool_result({toolName:"write",input:{path:"sample.md",content},content:[]},ctx);
    assert.match(result.content[0].text,content==="b" ? /differs/ : /matches/);
  }
});
