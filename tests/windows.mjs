import test from "node:test";
import assert from "node:assert/strict";
import { windowsCommand, originalCommand } from "../pi-extensions/windows.ts";
test("Windows commands keep PowerShell variables intact and opt-in shells untouched",()=>{
  const cmd = "Get-ChildItem | Where-Object { $_.Name -eq '中文' }";
  const input = {cmd:'powershell -NoProfile -Command "' + cmd + '"'};
  windowsCommand(input);
  windowsCommand(input);
  assert.equal(originalCommand(input.cmd),cmd);
  assert.equal(input.shell,"powershell");
  const bash = {cmd:"echo $HOME",shell:"bash"};
  windowsCommand(bash);
  assert.equal(bash.cmd,"echo $HOME");
});
