import assert from "node:assert/strict";
import test from "node:test";
import { ToolLoop } from "../pi-extensions/tool-loop.ts";

function fixture() {
  const loop = new ToolLoop();
  let seq = 0;
  const result = (id, name, input, details, text) => ({
    toolName: name, toolCallId: id, input, details, isError: false,
    content: [{type: "text", text: text ?? "random header " + seq}],
  });
  const turn = (name, input, details, text) => {
    const id = String(++seq);
    loop.observe({
      message: {role: "assistant", content: [{type:"toolCall", id, name, arguments:input}]},
      toolResults: [result(id, name, input, details, text)],
    });
    return loop.recover({messages: [], tools: [{function: {name: "read"}}]});
  };
  function script(children, value = "result") {
    const calls = children.map((child, i) => {
      const id = (seq + 1) + "/" + i;
      loop.nested({...result(id, ...child), parentToolCallId: String(seq + 1)});
      return {id, name: child[0], args: "truncated…", status: "ok"};
    });
    return turn("codemode", {code: "batch"}, {calls},
      "Script completed\nWall time " + seq + ".1 seconds\nOutput:\n" + value);
  }
  return {turn, script, loop};
}

test("compound PowerShell lookups ignore shell envelopes and respect mutations", () => {
  const {turn} = fixture();
  const cmd = "Get-ChildItem . | Sort-Object Name | Select-Object -First 3; Get-Content a.txt";
  for (const [name, input, info, text] of [
    ["powershell", {command:cmd}, {}, "x"],
    ["exec_command", {cmd}, {exit_code:0, output:"x"}],
  ]) {
    assert.equal(turn(name, input, info, text), undefined);
    assert.match(turn(name, input, info, text).messages[0].content, /unchanged/);
    assert.equal(turn(name, input, info, text).tools, undefined);
    for (const action of ["; Set-Content a.txt changed", " | Out-File b", " > b", " $(Start-Process demo)"]) {
      for (let i = 0; i < 4; i++) assert.equal(turn(name, {cmd:cmd+action, command:cmd+action}, info, text), undefined);
    }
  }
});

test("job snapshots and inventories guide the next wait while real waits and progress stay available", () => {
  const {turn} = fixture();
  const job = {session_id:12, running:true, output:"", output_bytes_total:4};
  const poll = {session_id:12, yield_time_ms:0};
  turn("exec_command", {cmd:"npm test"}, job);
  for (let i = 0; i < 3; i++) {
    const warning = turn("write_stdin", poll, job);
    if (i) assert.match(warning.messages[0].content, /positive yield_time_ms/);
  }
  for (let i = 0; i < 10; i++) assert.equal(turn("write_stdin", {...poll, yield_time_ms:5000}, job), undefined);
  for (let i = 0; i < 4; i++) assert.equal(turn("write_stdin", {...poll, chars:"y"}, job), undefined);
  for (let i = 0; i < 4; i++) assert.equal(turn("write_stdin", poll, {...job, output_bytes_total:10+i}), undefined);
  turn("list_sessions", {}, {sessions:[{...job,elapsed_ms:1}]});
  assert.match(turn("list_sessions", {}, {sessions:[{...job,elapsed_ms:99}]}).messages[0].content, /write_stdin/);
  assert.equal(turn("write_stdin", poll, {running:false, exit_code:0}), undefined);
  for (let i = 0; i < 7; i++) turn("write_stdin", poll, job);
  assert.equal(turn("write_stdin", poll, job).tools, undefined);
  assert.equal(turn("kill_session", {session_id:12}, {found:true,killed:true,signal:"SIGTERM"}), undefined);
});

test("process failures, missing sessions and replayed results cannot spin", () => {
  for (const [name, details, errors] of [
    ["exec_command", {exit_code:1, output:"denied"}, 3],
    ["write_stdin", {signal:"SIGKILL", output:""}, 3],
    ["set_on_exit", {found:false}, 3],
    ["kill_session", {killed:false}, 3],
    ["write_stdin", {output_replayed:true, output:"x"}, 0],
  ]) {
    const {turn, loop} = fixture();
    const call = () => turn(name, {session_id:7}, details);
    call();
    call();
    assert.equal(call().tools, undefined);
    assert.ok(loop.status().includes("失败 " + errors));
  }
});

test("codemode counts a parallel batch once, preserves changed transformations, writes and waiting", () => {
  const {script, loop} = fixture();
  const reads = ["a","b","c"].map(path => ["read",{path},{},"data"]);
  for (let i = 0; i < 4; i++) assert.equal(script(reads, String(i)), undefined);
  assert.equal(script([...reads, ["edit", {path:"a"}]]), undefined);
  assert.match(loop.status(), /写入 1/);
  assert.equal(script(reads), undefined);
  assert.match(script(reads.reverse()).messages[0].content, /unchanged/);
  assert.equal(script(reads).tools, undefined);
  assert.equal(script([["exec_command",{cmd:"npm test"},{running:true}]]), undefined);
  for (let i = 0; i < 3; i++) {
    const check = script([["write_stdin",{session_id:7},{exit_code:2,output:"error"}]], "receipt " + i);
    if (i === 2) assert.equal(check.tools, undefined);
  }
  assert.match(loop.status(), /失败 3/);
  loop.reset();
  assert.equal(script(reads), undefined);
});

test("catalog-only churn temporarily gives direct file tools priority even as queries change", () => {
  const {loop, turn} = fixture();
  const tools = ["codemode", "read", "edit"].map(name => ({function:{name}}));
  const payload = {messages:[], tools};
  for (const query of ["exec", "list", "all tools"]) {
    const code = `const r = await api({query: "${query}"});\ntext(r);`;
    turn("codemode", {code}, {calls:[]}, "description for " + query);
    if (query !== "all tools") assert.equal(loop.recover(payload), undefined);
  }
  const next = loop.recover(payload);
  assert.deepEqual(next.tools,tools.slice(1));
  assert.match(next.messages[0].content,/workspace-relative/);
  assert.equal(loop.limitThinking(),true);
  assert.deepEqual(loop.recover({...payload,tool_choice:"required"}).tools,tools);
  for (const remaining of [[tools[0]], [tools[0],tools[2]]])
    assert.deepEqual(loop.recover({...payload,tools:remaining}).tools,remaining);
  turn("read",{path:"instructions.txt"},{},"new evidence");
  assert.equal(loop.recover(payload),undefined);
  assert.equal(tools.length,3);
});

test("catalog guard ignores calculations and real tool batches and bounds repeated discovery", () => {
  const {loop, turn, script} = fixture();
  const lookup = code => turn("codemode",{code},{calls:[]},code);
  lookup("return await describeTool('ls')");
  lookup("text(ALL_TOOLS)");
  assert.equal(lookup("const r = await api('ls'); text(r.length * 2);"), undefined);
  assert.equal(lookup("return Math.round(load('total'))"), undefined);
  script([["read",{path:"a"},{},"content"]]);
  loop.reset();
  lookup("return await describeTool('ls')");
  lookup("text(ALL_TOOLS)");
  assert.match(lookup("text(await searchTools('read'));").messages[0].content,/Stop searching APIs/);
  lookup("return await describeNamespace('tools')");
  lookup("await api('write')");
  assert.equal(lookup("return api('edit');").tools,undefined);
});

test("rotating overlapping lookups and reworded plans cannot manufacture progress", () => {
  const {turn,loop} = fixture();
  const plan = (step,status = "in_progress") => turn("update_plan", {plan:[{step,status}]}, {}, "ok");
  plan("Find files");
  turn("ls", {path:"."}, {}, "a.js\nb.js\nc.js");
  turn("find", {pattern:"*.js"}, {}, "c.js\nb.js");
  plan("Still looking");
  const warning = turn("ls", {path:"./",limit:2}, {}, "b.js\na.js");
  assert.match(warning.messages[0].content, /Switching tools/);
  assert.equal(loop.limitThinking(), true);
  assert.match(plan("Looked", "completed").messages[0].content, /0 turns without new evidence/);
  turn("find", {pattern:"a*"}, {}, "a.js");
  turn("ls", {limit:1}, {}, "a.js");
  assert.equal(turn("grep", {pattern:"new"}, {}, "c.js:42: new fact"), undefined);
  turn("read", {path:"c.js"}, {}, "new fact");
  turn("read", {path:"./c.js",limit:5}, {}, "new fact");
  turn("read", {path:"c.js",offset:1,limit:7}, {}, "new fact");
  assert.equal(turn("read", {path:"c.js",offset:8}, {}, "new fact"), undefined);
  loop.reset();
  assert.equal(turn("ls", {}, {}, "a.js"), undefined);
});

test("a changed plan advances work but repeated identical plans cannot reset the guard", () => {
  const {turn} = fixture();
  const update = status => turn("update_plan", {plan:[{step:"Check code",status}]}, {}, "Plan updated.");
  for (const status of ["pending","in_progress","completed"]) assert.equal(update(status),undefined);
  assert.match(update("completed").messages[0].content,/plan is unchanged/);
  assert.equal(update("completed").tools,undefined);
  assert.equal(turn("edit",{path:"app.js"},{},"saved"),undefined);
});
