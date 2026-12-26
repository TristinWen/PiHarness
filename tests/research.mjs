import test from "node:test";
import assert from "node:assert/strict";
import {Research} from "../pi-extensions/research.ts";
const payload={tools:["tool_search","read","websearch","webfetch"].map(name=>({function:{name}}))};
test("tool discovery and failed fetches cannot establish a citation",()=>{
  const r=new Research();
  r.start("联网搜索");
  assert.match(r.result("tool_search",{},false,"No matching tools found."),/NOT an internet/);
  assert.ok(r.review("已找到一个工具"));
  r.result("webfetch",{url:"https://example.com/a"},true,"403");
  assert.ok(r.review("https://example.com/a"));
  r.result("websearch",{},false,"[1] URL: https://example.com/b\nsummary");
  assert.equal(r.review("[link](https://example.com/b)"),undefined);
  assert.ok(r.review("https://example.com/fake"));
  r.start("search online");
  assert.ok(r.review("https://example.com/b"));
});
test("reserve parallel calls, honor separate limits and avoid failed hosts",()=>{
  const r=new Research();
  r.start("联网最多搜索三次、读两个页面");
  const search=query=>r.check("websearch",{query});
  assert.equal(search("Some  term"),undefined);
  assert.ok(search(" some TERM ").block);
  assert.equal(search("second"),undefined);
  assert.equal(search("third"),undefined);
  assert.ok(search("fourth").block);
  const url="https://example.com/a";
  assert.equal(r.check("webfetch",{url}),undefined);
  r.result("webfetch",{url},true,"HTTP 403");
  assert.ok(r.check("webfetch",{url:url+"?other",offset:10}).block);
  assert.equal(r.check("webfetch",{url:"https://example.org"}),undefined);
  assert.ok(r.exhausted("webfetch"));
  r.start("web search");
  assert.equal(r.check("webfetch",{url}),undefined);
  assert.equal(r.check("webfetch",{url,offset:100}),undefined);
  assert.ok(search("C:\\Users\\private").block);
  for(let i=0;i<3;i++) r.result("websearch",{},true,"timeout");
  assert.ok(r.exhausted("websearch"));
  assert.ok(!r.exhausted("read"));
});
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
