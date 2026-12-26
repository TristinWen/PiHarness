import test from "node:test";
import assert from "node:assert/strict";
import { registerRecovery } from "../pi-extensions/recovery.ts";

function fixture(content = [{ type: "text", text: "partial response" }]) {
  const hooks = {};
  const direct = registerRecovery({ on(name, hook) { hooks[name] = hook; } });
  const ctx = {model:{provider:"piharness"}, hasPendingMessages:()=>false, getContextUsage:()=>({tokens:100, contextWindow:4096})};
  const last = {role:"assistant",stopReason:"length",content};
  const event = {entries:[{type:"custom",customType:"earlier"}],outcome:"completed",
    context:{pendingMessages:[],contextMessages:[last]}};
  const settle = (options={}, context=ctx) => hooks.agent_before_settle({...event,...options},context);
  return {hooks,direct,ctx,last,event,settle};
}

test("Pi boundary resumes a truncated answer once, preserving other proposals and fresh steering", () => {
  const {hooks,direct,ctx,event,settle} = fixture();
  for (const outcome of ["aborted","error"]) assert.equal(settle({outcome}),undefined);
  assert.equal(settle({continue:true}),undefined);
  assert.equal(settle({}, {...ctx,signal:AbortSignal.abort()}),undefined);
  assert.equal(settle({}, {...ctx,model:{provider:"openai"}}),undefined);
  assert.equal(settle({}, {...ctx,hasPendingMessages:()=>true}),undefined);
  assert.equal(settle({}, {...ctx,getContextUsage:()=>({tokens:3900,contextWindow:4096})}),undefined);
  assert.equal(settle({context:{...event.context,pendingMessages:[{}]}}),undefined);
  const answer = settle();
  assert.ok(answer.continue && direct());
  assert.equal(answer.entries[0],event.entries[0]);
  assert.match(answer.entries.at(-1).content,/Resume/);
  assert.equal(settle(),undefined);
  hooks.agent_settled();
  assert.equal(direct(),false);
  hooks.message_start({message:{role:"user"}});
  assert.ok(settle().continue);
});

test("detect repeated prose in both languages without echoing internal reasoning or retrying tools", () => {
  for (const sample of ["现在我需要再一次检查当前所有可用的文件。","I should really look at all the files again. "]) {
    const {settle} = fixture([{type:"thinking",thinking:sample.repeat(5)},{type:"text",text:"Incomplete"}]);
    const hint = settle().entries.at(-1).content;
    assert.match(hint,/direct answer/);
    assert.ok(!hint.includes(sample));
  }
  for (const content of [[],[{type:"toolCall"}],[{type:"text",text:" "} ]])
    assert.equal(fixture(content).settle(),undefined);
  const {last,settle} = fixture();
  last.stopReason="stop";
  assert.equal(settle(),undefined);
});

test("only a current structured local failure can request one final review", () => {
  const {last, event, settle, direct} = fixture();
  last.stopReason = "stop";
  const result = {role:"toolResult",toolName:"edit",content:[{type:"text",text:"syntax failed"}]};
  const failed = {...result,details:{piHarnessCheck:"syntax failed"}};
  const check = (...history) => {
    event.context.contextMessages = [...history,last];
    return settle();
  };
  assert.equal(check(result),undefined);
  assert.equal(check(failed,{role:"user"}),undefined);
  assert.equal(check(failed,result),undefined);
  assert.equal(check(failed,{...result,details:{piHarnessCheck:"syntax passed"}}),undefined);
  assert.match(check(failed,{...result,toolName:"read"}).entries.at(-1).content,/failed a local check/);
  assert.equal(direct(),false);
  assert.equal(check(failed),undefined);
});

test("codemode preserves one nested save failure across status checks and script errors", () => {
  const {hooks,ctx,last,event,settle} = fixture();
  last.stopReason = "stop";
  const child = (parentToolCallId, toolName, piHarnessCheck) =>
    hooks.tool_result({parentToolCallId, toolName, details:{piHarnessCheck}}, ctx);
  const result = toolCallId => hooks.tool_result({toolName:"codemode",toolCallId,details:{calls:[{id:"1"}]}},ctx);
  child("a","write","syntax failed");
  child("a","list_sessions");
  child("b","edit","Unity check failed");
  child("b","exec_command");
  child("c","exec_command","syntax failed");
  assert.equal(result("b"), undefined);
  assert.equal(result("c"), undefined);
  const parent = result("a");
  assert.equal(result("a"),undefined);
  assert.deepEqual(parent.details.calls,[{id:"1"}]);
  event.context.contextMessages = [
    {role:"toolResult",toolName:"codemode",isError:true,...parent},
    {role:"toolResult",toolName:"update_plan"},last,
  ];
  assert.match(settle().entries.at(-1).content,/failed a local check/);
  assert.equal(settle(),undefined);
  child("d","edit","Unity check failed");
  hooks.message_start({message:{role:"user"}});
  assert.equal(result("d"),undefined);
});
