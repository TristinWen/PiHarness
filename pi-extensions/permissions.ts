import { originalCommand } from "./windows.ts";
import { lstatSync, realpathSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionContext, ToolCallEvent } from "@earendil-works/pi-coding-agent";

// Follow Pi's path spellings, including Windows shells. Resolve the nearest
// existing ancestor so a new file under a junction is checked as well.
function outside(root: string, cwd: string, value: string) {
  try {
    let file = value.replace(/^@/, "");
    if (/^file:\/\//i.test(file)) file = fileURLToPath(file);
    else if (/^~(?:[\\/]|$)/.test(file)) file = path.join(homedir(), file.slice(1));
    else if (process.platform === "win32")
      file = file.replace(/^\/(?:mnt\/|cygdrive\/)?([a-z])(?:\/|$)/i, "$1:/");
    let target = path.resolve(cwd, file);
    const base = realpathSync.native(root);
    while (!lstatSync(target, { throwIfNoEntry: false })) {
      const parent = path.dirname(target);
      if (parent === target) return true;
      target = parent;
    }
    const rel = path.relative(base, realpathSync.native(target));
    return path.isAbsolute(rel) || rel === ".." || rel.startsWith(".." + path.sep);
  } catch { return true; }
}

// Like Pi's permission-gate example, these are signals for interactive
// review, not a shell parser or a substitute for operating-system isolation.
function destructive(cmd: string) {
  for (const part of cmd.split(/[;&|({\n]/)) {
    const line = part.trimStart().replace(/^(?:(?:cmd(?:\.exe)?\s+\/c|call)\s+)?["']?/i, "");
    if (/^(?:rm|rmdir|rd|del|erase|remove-item|ri)\b/i.test(line) &&
        /\s-(?:recurse|[fi]*r[fi]*)\b|\s--recursive\b|\s\/s\b|[*?]/i.test(line)) return true;
    if (/^git(?:\.exe)?\s/i.test(line) && (
      /\sreset\s.*--hard\b|\sclean\s.*-[a-z]*f/i.test(line) ||
      /\spush\s/i.test(line) && /\s(?:--(?:force|mirror)\b|-f\b|\+\S)/i.test(line))) return true;
    if (/^(?:sudo|setx|set-executionpolicy|format-volume|clear-disk)\b/i.test(line) ||
        /^reg(?:\.exe)?\s+(?:add|delete|import|restore)\b/i.test(line) ||
        /^(?:set|new|remove)-item(?:property)?\b.*\b(?:HKLM|HKCU|Registry):/i.test(line) ||
        /^(?:chmod|chown)\b.*777/.test(line)) return true;
  }
  return false;
}
const destination = /(?:>{1,2}\s*|\b(?:set-content|add-content|out-file|new-item|remove-item)\s+(?:-(?:literalpath|path|filepath)\s+)?)(?:"([^"]+)"|'([^']+)'|([^\s;&|<>]+))/gi;

function review(event: ToolCallEvent, root: string) {
  const input = event.input as Record<string, unknown>;
  if (event.toolName === "write" || event.toolName === "edit") {
    if (typeof input.path === "string" && outside(root, root, input.path)) return input.path;
    return;
  }
  if (!["exec_command", "bash", "powershell"].includes(event.toolName)) return;
  const cmd = originalCommand(input.cmd ?? input.command);
  if (typeof cmd !== "string") return;
  if (destructive(cmd)) return cmd;
  const cwd = typeof input.workdir === "string" ? path.resolve(root, input.workdir) : root;
  for (const [, double, single, bare] of cmd.matchAll(destination)) {
    const target = double ?? single ?? bare;
    if (!/^(?:nul|\/dev\/null|\$null|&\d)$/i.test(target) && outside(root, cwd, target)) return cmd;
  }
}

export function confirmRisk(event: ToolCallEvent, ctx: ExtensionContext, proceed: () => void | Promise<void>) {
  const target = review(event, ctx?.cwd ?? process.cwd());
  if (!target) return proceed();
  const blocked = { block: true as const, reason: "Approval required for this action. Do not retry through another tool." };
  if (!ctx?.hasUI || !ctx.ui?.confirm) return blocked;
  // An SDK host may expose Pi's UI wrapper without a working confirm dialog.
  // Only handle UI errors here. Capture or execution errors must propagate.
  async function ask(action: string) {
    try {
      return await ctx.ui.confirm("高风险操作或工作区外写入 · Approve once?",
        event.toolName + "\n" + action.replace(/[\x00-\x08\x0b-\x1f\x7f]/g, " "));
    } catch { return false; }
  }
  return ask(target).then(async ok => {
    if (ok !== true || ctx.signal?.aborted) return blocked;
    await proceed();
  });
}
