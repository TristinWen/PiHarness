import test from "node:test";
import assert from "node:assert/strict";
import {Research} from "../pi-extensions/research.ts";
const payload={tools:["tool_search","read","websearch","webfetch"].map(name=>({function:{name}}))};
test("mixed research inspects local evidence before online lookup and preserves explicit restrictions",()=>{
  const r=new Research();
  const names=()=> (r.narrow(payload)??payload).tools.map(t=>t.function.name);
  r.start("结合本地 game.txt 搜索现成工具");
  assert.deepEqual(names(),["read"]);
  r.observe("read");
  assert.deepEqual(names(),["read","websearch","webfetch"]);
  r.observe("websearch");
  assert.ok(names().includes("tool_search"));
  for(const prompt of ["不要联网搜索现成工具","搜索本地文件","offline only web search"]){
    r.start(prompt);assert.equal(r.active,false);
  }
  r.start("search online");
  assert.equal(r.narrow({tools:payload.tools.slice(0,2)}),undefined);
  assert.equal(r.narrow({...payload,tool_choice:"required"}),undefined);
});
