import { originalCommand } from "./windows.ts";
import { randomUUID } from "node:crypto";
import { existsSync, lstatSync, readFileSync, realpathSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionContext, ToolCallEvent } from "@earendil-works/pi-coding-agent";

// Follow Pi's path spellings, including Windows shells. Resolve the nearest
// existing ancestor so a new file under a junction is checked as well.
function resolveTarget(cwd: string, value: string) {
  let file = value.replace(/^@/, "");
  if (/^file:\/\//i.test(file)) file = fileURLToPath(file);
  else if (/^~(?:[\\/]|$)/.test(file)) file = path.join(homedir(), file.slice(1));
  else if (process.platform === "win32")
    file = file.replace(/^\/(?:mnt\/|cygdrive\/)?([a-z])(?:\/|$)/i, "$1:/");
  let target = path.resolve(cwd, file);
  const original = target;
  while (!lstatSync(target, { throwIfNoEntry: false })) {
    const parent = path.dirname(target);
    if (parent === target) throw Error("No existing ancestor");
    target = parent;
  }
  return { target: original, resolved: realpathSync.native(target) };
}

function outside(root: string, resolved: string) {
  const rel = path.relative(root, resolved);
  return path.isAbsolute(rel) || rel === ".." || rel.startsWith(".." + path.sep);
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

type Mode = "readonly" | "auto" | "full";
const labels = {
  readonly: "Read Only · 只读（写入和命令需确认）",
  auto: "Auto · 自动",
  full: "Full Access · 完全信任所有目录及高风险命令",
};
const once = "Yes · 仅此一次";
const always = "Always · 永久全局完全信任（所有目录及高风险命令免确认）";
const blocked = { block: true as const, reason: "Approval required for this action. Do not retry through another tool." };
const inspection = new Set(["read", "grep", "find", "ls", "session_recall", "tool_search", "update_plan", "request_user_input"]);

function loadMode(file?: string): Mode {
  if (file) {
    try {
      const mode = readFileSync(file, "utf8").trim();
      if (mode === "readonly" || mode === "full") return mode;
    } catch { /* missing preference */ }
  }
  return "auto";
}

// Never grant a drive root or the home directory implicitly. Show the exact
// canonical scope, falling back to the nearest existing directory.
function project(target: string) {
  const dir = lstatSync(target).isDirectory() ? target : path.dirname(target);
  const home = realpathSync.native(homedir());
  for (let p = dir; p !== path.dirname(p) && p !== home; p = path.dirname(p)) {
    if ([".git", "package.json", "pyproject.toml"].some(name => existsSync(path.join(p, name)))) return p;
  }
  return dir !== path.dirname(dir) && dir !== home ? dir : undefined;
}

function review(event: ToolCallEvent, root: string, grants: Set<string>, mode: Mode, file?: string) {
  const input = event.input as Record<string, unknown>;
  const strict = mode === "readonly";
  const needsGrant = (resolved: string) => outside(realpathSync.native(root), resolved) &&
    ![...grants].some(dir => !outside(dir, resolved));
  if (event.toolName === "write" || event.toolName === "edit") {
    if (typeof input.path !== "string") return { action: "Invalid path" };
    const action = input.path;
    try {
      const { target, resolved } = resolveTarget(root, action);
      if (file && samePreference(file, target, resolved)) return { action, protected: true };
      if (mode === "full") return;
      if (strict) return { action };
      if (needsGrant(resolved)) return { action, scope: project(resolved) };
    } catch { return { action }; }
    return;
  }
  if (mode === "full") return;
  if (strict && !inspection.has(event.toolName)) return { action: JSON.stringify(input) };
  if (!["exec_command", "bash", "powershell"].includes(event.toolName)) return;
  const cmd = originalCommand(input.cmd ?? input.command);
  if (typeof cmd !== "string") return;
  if (destructive(cmd)) return { action: cmd };
  const cwd = typeof input.workdir === "string" ? path.resolve(root, input.workdir) : root;
  const writes = [...cmd.matchAll(destination)];
  for (const [, double, single, bare] of writes) {
    const value = double ?? single ?? bare;
    if (/^(?:nul|\/dev\/null|\$null|&\d)$/i.test(value)) continue;
    try {
      const { target, resolved } = resolveTarget(cwd, value);
      if (file && samePreference(file, target, resolved)) return { action: cmd, protected: true };
      if (needsGrant(resolved)) return { action: cmd, scope: writes.length === 1 ? project(resolved) : undefined };
    } catch { return { action: cmd }; }
  }
}

function samePreference(file: string, target: string, resolved: string) {
  return !path.relative(file, target) || !path.relative(file, resolved);
}

export function permissionGate(file?: string) {
  let mode = loadMode(file);
  const grants = new Set<string>();
  let queue = Promise.resolve();
  let generation = 0;

  function status(ctx: ExtensionContext) {
    ctx?.ui?.setStatus?.("permissions", labels[mode].split(" · ")[0]);
  }

  function change(next: Mode, ctx: ExtensionContext, persist: boolean) {
    if (persist && file) {
      const tmp = file + "." + randomUUID();
      try {
        writeFileSync(tmp, next + "\n", { flag: "wx" });
        renameSync(tmp, file);
      } catch {
        rmSync(tmp, { force: true });
        ctx.ui.notify?.("权限设置保存失败，未切换模式", "error");
        return false;
      }
    }
    if (!persist || next !== "full") generation++;
    grants.clear();
    mode = next;
    status(ctx);
    ctx.ui.notify?.(labels[next] + (persist ? " · 已保存" : " · 当前会话") + " (/permissions)", "info");
    return true;
  }

  async function command(args: string, ctx: ExtensionContext) {
    if (!ctx.hasUI) return;
    const modes = Object.keys(labels) as Mode[];
    const name = args.trim();
    const selection = name || await ctx.ui.select("当前会话 / Session: " + labels[mode], modes.map(m => labels[m]));
    const next = modes.find(m => selection === m || selection === labels[m]);
    if (!next) return;
    if (next === "full" && !await ctx.ui.confirm("Full Access", labels.full + "，本会话不再审批？")) return;
    if (ctx.signal?.aborted) return;
    const save = file && next !== "full" && loadMode(file) === "full"
      ? await ctx.ui.confirm("Full Access", "同时取消全局完全信任，将新会话默认设为 " + labels[next] + "？")
      : false;
    change(next, ctx, save);
  }

  function check(event: ToolCallEvent, ctx: ExtensionContext, proceed: () => void | Promise<void>) {
    const inspect = () => review(event, ctx?.cwd ?? process.cwd(), grants, mode, file);
    const risk = inspect();
    if (!risk) return proceed();
    if (risk.protected || !ctx?.hasUI) return blocked;
    const session = generation;
    const approval = queue.then(async () => {
      if (session !== generation || ctx.signal?.aborted) return false;
      const pending = inspect();
      if (!pending) return true;
      if (pending.protected) return false;
      const action = pending.action.replace(/[\x00-\x1f\x7f]/g, " ");
      const scope = pending.scope;
      const grant = "Session · 本会话允许普通写入 " + scope;
      const options = [once, ...(scope ? [grant] : []), ...(file ? [always] : []), "No · 拒绝"];
      const title = labels[mode] + " | " + event.toolName + " | " + action;
      const answer = ctx.ui.select ? await ctx.ui.select(title, options, { signal: ctx.signal })
        : await ctx.ui.confirm("Approve once?", title) === true ? once : undefined;
      if (session !== generation || ctx.signal?.aborted) return false;
      if (answer === always && file) {
        // Pending calls in this same session must recheck under Full Access.
        if (!change("full", ctx, true)) return false;
        return true;
      }
      if (answer === grant && scope) {
        if (inspect()?.scope !== scope) return false;
        grants.add(scope);
        return true;
      }
      return answer === once;
    }).catch(() => false);
    queue = approval.then(() => {});
    return approval.then(ok => ok && session === generation && !ctx.signal?.aborted ? proceed() : blocked);
  }

  return { check, command, start(ctx: ExtensionContext) {
    generation++;
    queue = Promise.resolve();
    grants.clear();
    mode = loadMode(file);
    status(ctx);
  } };
}

export const confirmRisk = permissionGate().check;
