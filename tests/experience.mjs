import test from "node:test";
import assert from "node:assert/strict";
import {experience} from "../pi-extensions/experience.ts";
test("reuse only successful local routes, never content or temporary history",()=>{
  const message={role:"toolResult",toolName:"windows_status",content:[{type:"text",text:'{"partial":false,"handles":["PRIVATE"]}'}]};
  const ctx={model:{provider:"piharness"},isProjectTrusted:()=>true,sessionManager:{getSessionFile:()=>"x",getBranch:()=>[{type:"message",message}]}};
  const get=()=>experience(ctx,"文件占用");
  assert.match(get(),/windows_status/);
  assert.doesNotMatch(get(),/PRIVATE/);
  message.isError=true; assert.equal(get(),undefined);
  message.isError=false;ctx.sessionManager.getSessionFile=()=>undefined; assert.equal(get(),undefined);
});
