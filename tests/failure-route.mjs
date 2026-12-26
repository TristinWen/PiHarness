import {FailureRoute} from "../pi-extensions/failure-route.ts";
import test from "node:test";
import assert from "node:assert/strict";
test("group varied failures and permit new evidence",()=>{
  const f=new FailureRoute();
  for(const msg of ["ENOENT x","Cannot find path y","找不到路径 z"]) f.observe("exec_command",true,msg);
  assert.match(f.block("powershell").reason,/host_probe/);
  assert.equal(f.block("ls"),undefined);
  f.observe("host_probe",false,"");assert.equal(f.block("powershell"),undefined);
  for(let i=0;i<4;i++) f.observe("exec_command",true,"assertion failed");
  assert.equal(f.block("exec_command"),undefined);
});
