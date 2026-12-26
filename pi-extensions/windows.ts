const utf8 = "[Console]::OutputEncoding = $OutputEncoding = [Text.UTF8Encoding]::new($false); ";
export function originalCommand(value: unknown) {
  return typeof value === "string" && value.startsWith(utf8) ? value.slice(utf8.length) : value;
}

// Pi passes mutable input to tool_call before dispatching pi-shell-jobs.
// Normalize before both authorization and recording the command.
export function windowsCommand(input: Record<string, unknown>) {
  if (typeof input.cmd !== "string" || input.tty || input.shell && input.shell !== "powershell") return;
  if (input.cmd.startsWith(utf8)) return;
  const wrapped = /^\s*powershell(?:\.exe)?\s+(?:-NoProfile\s+)?-Command\s+"([^"]+)"\s*$/i.exec(input.cmd);
  const cmd = wrapped?.[1] ?? input.cmd;
  if (/^\s*(?:powershell|pwsh)(?:\.exe)?\s+.*-(?:command|c)\s+"/i.test(cmd))
    return {block:true as const, reason:"Send the PowerShell script directly as cmd with shell powershell. Do not nest a quoted -Command."};
  input.shell = "powershell";
  input.cmd = utf8 + cmd;
}
