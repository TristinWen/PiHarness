import test from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { registerFileChecks } from "../pi-extensions/file-checks.ts";

test("marker review only flags newly added production placeholders without exposing source text", async t => {
  const cwd = mkdtempSync(join(tmpdir(), "changes-"));
  t.after(() => rmSync(cwd, { recursive: true, force: true }));
  const hooks = {};
  registerFileChecks({on:(name, fn) => hooks[name] = fn}, () => assert.fail("unexpected parser"));
  const edit = (path, oldText, newText) => {
    writeFileSync(join(cwd, path), newText);
    return hooks.tool_result({toolName:"edit", input:{path, edits:[{oldText,newText}]},content:[]},
      {cwd,model:{provider:"piharness"}});
  };
  const text = "// TODO private-details\nthrow new NotImplementedException();";
  for (const path of ["logic.test.ts", "README.md", "bundle.min.js"]) assert.equal(await edit(path,"",text),undefined);
  assert.equal(await edit("logic.ts",text,text + "\n"),undefined);
  const note = (await edit("logic.ts","",text)).content[0].text;
  assert.match(note,/TODO.*not implemented/);
  assert.doesNotMatch(note,/private-details/);
  assert.match((await edit("app.ts","","fetch('https:\/\/example.com')")).content[0].text,/example domain/);
});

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

test("draft review rechecks the two unchanged sources on save and readback only", async t => {
  const cwd = mkdtempSync(join(tmpdir(), "draft-"));
  t.after(() => rmSync(cwd, {recursive:true,force:true}));
  for (const name of ["a.csv","b.csv","draft.md"]) writeFileSync(join(cwd,name),"test");
  const hooks = {};
  const pending = registerFileChecks({on:(k,v) => hooks[k]=v},async (_,args)=>
    args.length===3 ? "Check draft. shared=2" : args.length===2 ? "By id: shared=2" : "data");
  const call = (path,toolName="read") => hooks.tool_result({toolName,input:{path},content:[]},
    {cwd,model:{provider:"piharness"}});
  for (const [prompt, target] of [["Create draft.md then create code",""],["汇总",""],["新建 draft.md","draft.md"]]) {
    hooks.message_start({message:{role:"user",content:prompt}});
    await call("a.csv");
    assert.equal(pending(),"");
    await call("b.csv");
    assert.equal(pending(),target);
  }
  assert.equal(await call("draft.md"),undefined);
  for (const tool of ["write","read","edit"])
    assert.match((await call("draft.md",tool)).content.at(-1).text,/Source calculation/);
  assert.equal(pending(),"");
  assert.equal((await call("draft.md")).details.piHarnessCheck,"review table comparison");
  assert.equal((await call("draft.md","edit")).details.piHarnessCheck,"table comparison available");
  writeFileSync(join(cwd,"a.csv"),"changed");
  assert.equal(await call("draft.md"),undefined);
  hooks.message_start({message:{role:"user"}});
  assert.equal(await call("draft.md"),undefined);
});

test("a pending report yields to shell jobs and compares their actual output only on readback", async t => {
  const cwd = mkdtempSync(join(tmpdir(), "job-report-"));
  t.after(() => rmSync(cwd, {recursive:true,force:true}));
  for (const name of ["a.csv","b.csv","notes.md"]) writeFileSync(join(cwd,name),"data");
  const hooks = {}, calls = [];
  const pending = registerFileChecks({on:(k,v) => hooks[k]=v},async (_,args)=>{
    calls.push(args);
    return args.length === 3 ? "Check draft. shared=2" : "shared=2";
  });
  const tool = (toolName,input,details={}) => hooks.tool_result({toolName,input,details,content:[]},
    {cwd,model:{provider:"piharness"}});
  hooks.message_start({message:{role:"user",content:"新建 draft.md"}});
  await tool("read",{path:"a.csv"});
  await tool("read",{path:"b.csv"});
  assert.equal(pending(),"draft.md");
  await tool("exec_command",{}, {running:true,session_id:10});
  await tool("exec_command",{}, {running:true,session_id:11});
  assert.equal(pending(),"");
  await tool("kill_session",{session_id:10}, {running:false,killed:true});
  assert.equal(pending(),"");
  await tool("write_stdin",{session_id:11}, {running:false,exit_code:1});
  assert.equal(pending(),"draft.md");
  writeFileSync(join(cwd,"draft.md"),"report");
  await tool("exec_command",{}, {running:false,exit_code:0});
  assert.equal(pending(),"");
  assert.equal(await tool("read",{path:"notes.md"}),undefined);
  assert.equal(await tool("read",{path:"draft.md",limit:1}),undefined);
  assert.equal(calls.length,2);
  assert.equal((await tool("read",{path:"draft.md"})).details.piHarnessCheck,"review table comparison");
  assert.equal(calls.length,3);
});

test("a late comparison from a parallel batch cannot approve a different source pair", async t => {
  const cwd = mkdtempSync(join(tmpdir(), "parallel-report-"));
  t.after(() => rmSync(cwd, {recursive:true,force:true}));
  for (const name of ["a.csv","b.csv","c.csv"]) writeFileSync(join(cwd,name),"data");
  const hooks = {}, late = Promise.withResolvers();
  const pending = registerFileChecks({on:(k,v) => hooks[k]=v},async (_,args) =>
    args[0].endsWith("b.csv") ? late.promise : "no overlap");
  const read = path => hooks.tool_result({toolName:"read",input:{path},content:[]},{cwd,model:{provider:"piharness"}});
  hooks.message_start({message:{role:"user",content:"新建 result.md"}});
  await read("a.csv");
  const earlier = read("b.csv");
  await read("c.csv");
  late.resolve("shared=2");
  await earlier;
  assert.equal(pending(),"");
});
