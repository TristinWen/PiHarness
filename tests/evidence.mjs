import test from "node:test";
import assert from "node:assert/strict";
import { resolve } from "node:path";
import { Evidence, hostQuestion } from "../pi-extensions/evidence.ts";

test("named document searches stop on missing evidence but unlock reads on a hit", () => {
  const e = new Evidence();
  const body = {messages:[],tools:["find","ls","read","grep"].map(name=>({function:{name}}))};
  e.start("查找 final-2029.pdf，告诉我审批日期");
  assert.deepEqual(e.lookup(body).tools,body.tools.slice(0,2));
  assert.equal(e.lookup({...body,tool_choice:"required"}),undefined);
  e.lookupResult("find","final-2029.pdf unavailable",true);
  for(let i=0;i<3;i++) e.lookupResult("ls","other.pdf",false);
  assert.equal(e.lookup(body).tools,undefined);
  assert.match(e.lookup(body).messages.at(-1).content,/not verified/);
  const final = e.lookup({...body,messages:[{role:"user",content:"find a.pdf"},
    {role:"assistant",tool_calls:[{id:"1",function:{name:"find",arguments:"{}"}}]},
    {role:"tool",tool_call_id:"1",content:"No files found matching pattern"}]});
  assert.deepEqual(final.messages.map(m=>m.role),["user","user"]);
  assert.match(final.messages.at(-1).content,/No files found matching pattern/);
  e.start("Locate report.pdf");
  e.lookupResult("find","docs/Report.pdf",false);
  assert.equal(e.lookup(body),undefined);
  for(const prompt of ["查找 a.pdf 然后写入报告","find a.pdf and b.pdf","locate docs/a.pdf"]) {
    e.start(prompt);
    assert.equal(e.lookup(body),undefined);
  }
});

test("reading every source file does not prove a specification comparison", () => {
  const e = new Evidence();
  for (const prompt of ["只读分析当前代码结构，对照需求找出遗漏","Read-only current code structure vs expected behavior"]) {
    e.start(prompt);
    assert.equal(e.needsSpecification,true);
    e.observe("repo_map",{path:"."},{sourceFiles:[resolve("main.py")]},process.cwd(),"repo_map","");
    e.observe("read",{path:"main.py"},{},process.cwd(),"repo_map","code");
    assert.equal(e.answer(request("repo_map","read"),false),undefined);
    const body = request("repo_map","ls","read","read","read");
    e.observe("read",{path:"README.md"},{},process.cwd(),"repo_map","Use rules.json for discount thresholds.");
    assert.equal(e.answer(body,false),undefined);
    e.observe("read",{path:"rules.json"},{},process.cwd(),"repo_map","{}");
    assert.equal(e.answer(body,false)?.tools,undefined);
    assert.ok(e.answer(body,false));
  }
});

test("offline host questions skip shell probes without hiding explicit release sources", () => {
  const question = "完全离线，检查本机Pi当前版本和可用更新，不安装";
  assert.ok(hostQuestion(question));
  assert.equal(hostQuestion(question + "，从本地缓存文件核对"),false);
});

function request(...names) {
  return {tools:["read"], messages:[{role:"user",content:"original request"},
    {role:"assistant",tool_calls:names.map((name,id)=>({id,function:{name,arguments:"{}"}}))},
    ...names.map((name,tool_call_id)=>({role:"tool",content:name+" result",tool_call_id}))]};
}

test("a named document wins over words like project but partial and mixed tasks keep all tools", () => {
  const scope = new Evidence();
  const event = request("document_read");
  const data = {nextOffset:null,text:"OK"};
  for (const [prompt, ready] of [
    ["只读总结 review.pptx 的项目名称",true],
    ["只读总结 review.pptx 然后生成文件",false],
    ["Read-only summary of review.pptx and book.epub",false],
    ["只读总结 other.pptx",false],
    ["只读总结 annual-review.pptx",false],
    ["只读总结 archive/review.pptx",false],
    ["只读总结 review.pptx 和 notes.txt",false],
    ["Read-only summarize review.pptx and README.md",false],
  ]) {
    scope.start(prompt);
    assert.equal(scope.namedDocument,true);
    const check = (input={}, details=data) => {
      scope.observe("document_read",{path:"review.pptx",...input},details,".","document_read","");
      return scope.answer(event,false);
    };
    assert.equal(check({startPage:2}),undefined);
    assert.equal(check({}, {...data,nextOffset:42}),undefined);
    assert.equal(check({}, {...data,needsVisionOcr:true}),undefined);
    assert.equal(!!check(), ready);
  }
  scope.start("只读总结 https://example.org/report.pdf");
  assert.equal(scope.namedDocument,false);
});

test("only a complete read-only source map and all full reads can finish a small review", () => {
  const scope = new Evidence();
  const exercise = (files, path=".", extra="") => {
    scope.start("只读分析当前项目代码结构，找出 run 入口如何计算" + extra);
    scope.observe("repo_map",{path}, {sourceFiles:files},".","repo_map","");
    const read = (path, info={}, details={}, text="complete") =>
      scope.observe("read",{path,...info},details,".","repo_map",text);
    read("app.py");
    read("ledger.py",{offset:2});
    read("ledger.py",{limit:4},{},"[1 more lines in file. Use offset=5 to continue.]");
    read("ledger.py",{}, {truncation:{truncated:true}});
    const body = request("read","read");
    assert.equal(scope.answer(body,false),undefined);
    read("ledger.py",{offset:1,limit:999});
    assert.equal(scope.answer(request("write"),false),undefined);
    assert.equal(scope.answer({...body,tool_choice:"required"},false),undefined);
    const answer = scope.answer(body,false);
    assert.equal(body.messages.length,4);
    return answer;
  };
  assert.equal(exercise([]),undefined);
  const files = [resolve("app.py"),resolve("ledger.py")];
  assert.equal(exercise(files,"subdirectory"),undefined);
  assert.equal(exercise(files,".","，结合 README"),undefined);
  const answer = exercise(files);
  assert.ok(!answer.tools);
  assert.equal(answer.messages.length,2);
  assert.match(answer.messages.at(-1).content,/read result/);
  scope.observe("repo_map",{path:"."},{sourceFiles:[]},".","repo_map","");
  assert.equal(scope.answer(request("read"),false),undefined);
});

test("host version hints are confined to local informational prompts", () => {
  for (const prompt of ["告诉我当前 Pi 版本及如何升级，暂时不安装，不联网。", "What version of Pi is installed?",
    "当前 Pi Agent 版本是多少", "当前 Node.js 版本"]) assert.ok(hostQuestion(prompt),prompt);
  for (const prompt of ["更新当前Pi版本", "当前 Pi 版本与最新版本对比", "Update installed Pi version", "What version of pip?",
    "修改项目依赖里的 Node 版本", "current project node version", "What Pi version should I install?"])
    assert.equal(hostQuestion(prompt),false,prompt);
});
