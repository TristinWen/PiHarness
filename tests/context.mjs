import test from "node:test";
import assert from "node:assert/strict";
import { compactLookups } from "../pi-extensions/tool-loop.ts";
import { durableCompaction } from "../pi-extensions/compaction.ts";
import { buildHandoff } from "../pi-extensions/handoff.ts";

test("compaction and handoff retain only recognized outcomes of actual saves", () => {
  const messages = [{role:"user",content:"Update config"}];
  for (const [id, status] of [["one","syntax failed"],["two","syntax passed"],["three","untrusted marker"]]) {
    messages.push({role:"assistant",content:[{type:"toolCall",name:"edit",id,arguments:{path:"options.json"}}]},
      {role:"toolResult",toolName:"edit",toolCallId:id,details:{piHarnessCheck:status},content:"private log"});
  }
  const {compaction} = durableCompaction({preparation:{messagesToSummarize:messages,turnPrefixMessages:[]}});
  const direct = buildHandoff(messages.map(message=>({type:"message",message})),"");
  const resumed = buildHandoff([{type:"compaction",...compaction}],"");
  for (const text of [compaction.summary,direct.progress,resumed.progress]) {
    assert.match(text,/syntax passed.*options.json/);
    assert.doesNotMatch(text,/private log|untrusted marker/);
  }
});

test("deduplicate large identical observations only in the outbound Pi context", () => {
  const text = "证据".repeat(8000);
  const result = id => ({role:"toolResult",toolCallId:id,toolName:"read",content:[{type:"text",text}]});
  const messages = [result("a"),{role:"assistant"},result("b"),result("c")];
  const before = JSON.stringify(messages);
  const view = compactLookups(messages).messages;
  assert.deepEqual(view.map(m=>m.toolCallId),["a",undefined,"b","c"]);
  assert.match(view[0].content[0].text,/Identical/);
  assert.equal(view.at(-1).content[0].text,text);
  assert.equal(JSON.stringify(messages),before);
  assert.ok(Buffer.byteLength(JSON.stringify(view)) < Buffer.byteLength(before)/2);
  for (const barrier of [{role:"user"},{role:"compactionSummary"},{...result("d"),toolName:"write"}])
    assert.equal(compactLookups([result("a"),barrier,result("b")]),undefined);
  for (const fields of [{isError:true},{toolName:"grep"},{content:[{type:"image",data:text}]},
      {content:[{type:"text",text:text+"!"}]}])
    assert.equal(compactLookups([result("a"),{...result("b"),...fields}]),undefined);
});
