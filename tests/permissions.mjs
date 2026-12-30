import test from "node:test";
import assert from "node:assert/strict";
import { mkdtempSync, mkdirSync, symlinkSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { permissionGate } from "../pi-extensions/permissions.ts";

const confirmRisk = permissionGate().check;

function fixture(t, choice) {
  const base = mkdtempSync(path.join(tmpdir(), "ph-modes-"));
  t.after(() => rmSync(base, {recursive:true, force:true}));
  const cwd = path.join(base, "work"), other = path.join(base, "other");
  mkdirSync(cwd);
  mkdirSync(path.join(other, ".git"), {recursive:true});
  mkdirSync(path.join(other, "src"));
  const file = path.join(base, "permission-mode");
  const gate = permissionGate(file);
  const prompts = [];
  const ctx = {cwd, hasUI:true, ui:{select:async (_, options) => {
    prompts.push(options);
    return options.find(s => s.startsWith(choice));
  }}};
  const write = name => gate.check({toolName:"write",input:{path:name}}, ctx, () => {});
  return {gate, ctx, file, prompts, write};
}

test("session grants cover parallel project writes, not other folders, destructive commands or new sessions", async t => {
  const {gate,ctx,prompts,write} = fixture(t, "Session");
  assert.deepEqual(await Promise.all([write("../other/src/a"),write("../other/b")]), [undefined,undefined]);
  assert.equal(prompts.length, 1);
  assert.equal((await gate.check(run("git reset --hard"), ctx, () => {})).block, true);
  assert.equal((await gate.check(run("echo x > ../sibling; echo y > ../second"),ctx,()=>{})).block, true);
  gate.start(ctx);
  await write("../other/c");
  assert.equal(prompts.length, 4);
});

test("Always persists across projects, releases queued commands and supports immediate downgrade", async t => {
  const {gate,ctx,file,prompts,write} = fixture(t, "Always");
  const danger = run("git reset --hard");
  assert.deepEqual(await Promise.all([write("../other/a"),gate.check(danger,ctx,()=>{})]), [undefined,undefined]);
  assert.equal(prompts.length, 1);
  assert.equal(permissionGate(file).check(danger, {}, () => {}), undefined);
  assert.equal((await write(file)).block, true);
  ctx.ui.confirm = async () => true;
  await gate.command("readonly",ctx);
  assert.equal(gate.check(run("git status"), {}, () => {}).block, true);
  assert.equal(gate.check({toolName:"read",input:{}}, {}, () => {}), undefined);
  assert.equal(permissionGate(file).check(danger, {}, () => {}).block, true);
});

test("cancel, abort and failed persistence never authorize a queued operation", async t => {
  const {gate,ctx,file,write} = fixture(t, "Always");
  mkdirSync(file);
  assert.equal((await write("../other/a")).block,true);
  ctx.ui.select = async () => undefined;
  assert.equal((await write("../other/b")).block,true);
  ctx.signal = AbortSignal.abort();
  assert.equal((await write("../other/c")).block,true);
  assert.equal(gate.check(run("git reset --hard"), {}, () => {}).block,true);
});

const run = (cmd, workdir) => ({toolName:"exec_command", input:{cmd, workdir}});
const gate = (event, ctx = {cwd:process.cwd()}) => confirmRisk(event,ctx,()=>{});

test("ordinary inspection, tests, workspace writes and normal pushes proceed without an approval", () => {
  for (const cmd of ["git status", "git diff --check", "git push origin main", "dotnet test --no-restore",
    "npm test", "git clean -n", "Get-ChildItem -Recurse", "Set-Content -Path out.txt ok", "echo ok > out.txt",
    "node --test tests/*.mjs 2>&1", "Write-Output 'git reset --hard'"]) assert.equal(gate(run(cmd)),undefined,cmd);
  assert.equal(gate({toolName:"read",input:{path:"../doc.txt"}}),undefined);
  assert.equal(gate({toolName:"write",input:{path:"new/ok.txt"}}),undefined);
});

test("destructive commands require Pi UI approval even as nested tool calls", () => {
  for (const cmd of ["Remove-Item -LiteralPath tmp -Recurse -Force", "rm -rf build", "del /s *.txt", "rd /s /q temp",
    "git push --force-with-lease", "git push origin +main", "git push -f", "git reset --hard HEAD",
    "git status; git clean -fdx", "Set-ExecutionPolicy Bypass", "reg add HKCU\\Software\\Test",
    "setx MY_VAR value", "Set-ItemProperty HKLM:\\Path -Name x -Value 1", "Set-Content '../outside.txt' x",
    "echo ok > ../outside.txt"]) {
    assert.equal(gate({...run(cmd),parentToolCallId:"codemode"}).block,true,cmd);
    assert.equal(gate({toolName:"bash",input:{command:cmd}}).block,true,cmd);
  }
  assert.equal(gate(run("echo ok > a.txt","..")).block,true);
});

test("outside files and junction children require a separate interactive decision before capture", async t => {
  const base = mkdtempSync(path.join(tmpdir(),"ph-gate-"));
  t.after(()=>rmSync(base,{recursive:true,force:true}));
  const cwd = path.join(base,"work"), other=path.join(base,"outside");
  mkdirSync(cwd); mkdirSync(other);
  symlinkSync(other,path.join(cwd,"link"),process.platform === "win32"?"junction":"dir");
  let confirmations = 0, captures = 0;
  const call = (file,ok) => confirmRisk({toolName:"edit",input:{path:file}},
    {cwd,hasUI:true,ui:{confirm:async (title,body)=>{ confirmations++; assert.ok(body.includes(file)); return ok; }}},
    ()=>{ captures++; });
  for (const file of ["link/missing/sub.txt","../outside/a",pathToFileURL(path.join(other,"file")).href]) {
    assert.equal((await call(file,false)).block,true);
    assert.equal(await call(file,true),undefined);
  }
  assert.equal(confirmations,6);
  assert.equal(captures,3);
  for (const confirm of [()=>{throw Error("no dialog");}, async()=>{throw Error("closed");}]) {
    assert.equal((await gate(run("git reset --hard"),{cwd,hasUI:true,ui:{confirm}})).block,true);
  }
  const ctx = {cwd,hasUI:true,ui:{confirm:async()=>true}};
  await assert.rejects(confirmRisk(run("git reset --hard"),ctx,async()=>{throw Error("capture");}), /capture/);
  assert.equal((await gate(run("git reset --hard"),{...ctx,signal:AbortSignal.abort()})).block,true);
});
