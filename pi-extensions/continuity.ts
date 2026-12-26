import path from "node:path";
import { problems, statuses } from "./verification.ts";

export const continuation = /^(?:(?:请)?(?:继续|接着|恢复)(?:执行|完成|上次|之前|未完成的|上次的|之前的|刚才的)?(?:任务|工作|做|吧)?|(?:please )?(?:continue|resume|keep going)(?: the task| from where we left off)?)[。.!！]*$/i;

// Project only small, plain-text fields. Never serialize a session entry, tool arguments or results.
export function clip(value: string, limit: number): string {
  if (value.length <= limit) return value;
  if (limit <= 1) return limit > 0 ? "…" : "";
  return value.slice(0, limit - 1).replace(/[\uD800-\uDBFF]$/, "") + "…";
}

const secretName = "(?:(?:api|access|private|secret)[ _-]?key|token|password|secret|passwd)";
const credential = new RegExp(
  String.raw`(?:(?:\b[\w-]{0,64}${secretName}|密钥|密码|令牌)["']?\s*[:=：]\s*|--${secretName}\s+)` +
  String.raw`(?:"[^"]*(?:"|$)|'[^']*(?:'|$)|[^\s,;]+)`, "gi");

export function redactHistory(value: string, preserveLines = false): string {
  const safe = value
    .replace(/-----BEGIN [^-]*PRIVATE KEY-----[\s\S]*?(?:-----END [^-]*PRIVATE KEY-----|$)/gi, "[redacted]")
    .replace(/(```|~~~)[\s\S]*?(?:\1|$)/g, "[code omitted]")
    .replace(/(https?:\/\/)[^\s/]+@/gi, "$1[redacted]@")
    .replace(/\b(?:bearer\s+|authorization["']?\s*[:=]\s*["']?(?:(?:basic|bearer|token)\s+)?)[^\s,;]+/gi, "[redacted]")
    .replace(credential, "[redacted]")
    .replace(/\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA|ASIA)[\w-]{6,}|\beyJ[\w-]+\.[\w-]+\.[\w-]+/g, "[redacted]")
    .replace(/[\u0000-\u0009\u000b\u000c\u000e-\u001f\u007f]+/g, " ").trim();
  return preserveLines ? safe : safe.replace(/\s+/g, " ");
}

export function clean(value: unknown, limit = 600): string {
  return typeof value === "string" ? clip(redactHistory(value.slice(0, 16000)), limit) : "";
}

type Save = { path: string; piHarnessCheck?: string };
type Work = { open: string[]; checks: Save[]; uncertain: string[] };
type Call = { name: string; path: string; plan?: unknown };
const mutation = new Set(["edit", "write", "bash", "powershell", "exec_command", "codemode"]);
const writing = (name: string) => name === "write" || name === "edit";
const label = (call: Call) => call.name + (call.path ? " · " + call.path : "");
const key = (file: string) => process.platform === "win32" ? path.normalize(file).toLowerCase() : path.normalize(file);

// Read only the active prefix or branch passed by Pi. No disk lookups, replay or
// sidecar. A requested operation is not evidence that a file was changed.
export class BranchWork {
  private cwd: string;
  private calls = new Map<string, Call>();
  private checks = new Map<string, Save>();
  private open: string[] = [];
  private uncertain = new Set<string>();

  constructor(cwd = process.cwd()) {
    this.cwd = cwd;
  }

  // Pi records direct calls as written. Codemode checks use workspace-relative
  // paths. Resolve aliases before clipping so both refer to one file version.
  file(raw: unknown) {
    if (typeof raw !== "string" || !raw.trim()) return "";
    const relative = path.relative(this.cwd, path.resolve(this.cwd, raw));
    const outside = relative === ".." || relative.startsWith(".." + path.sep) || path.isAbsolute(relative);
    return clean(outside ? raw : relative.split(path.sep).join("/"), 240);
  }

  files(values: unknown[], limit: number) {
    const seen = new Map<string, string>();
    for (const value of values) {
      const file = this.file(value);
      if (!file) continue;
      seen.delete(key(file));
      seen.set(key(file), file);
    }
    return [...seen.values()].slice(-limit);
  }

  progress(lines: string[]) {
    return lines.filter(line => {
      const match = /^At save \(([^)]+)\) (.+)$/.exec(line);
      if (!match || !statuses.has(match[1])) return true;
      const current = this.checks.get(key(this.file(match[2])));
      return !current || current.piHarnessCheck === match[1];
    });
  }

  restore(work?: Work) {
    if (!work) return;
    if (Array.isArray(work.open)) this.open = work.open.slice(0, 6).map(item => clean(item, 100)).filter(Boolean);
    if (Array.isArray(work.checks)) for (const row of work.checks.slice(-12)) {
      if (row?.piHarnessCheck && statuses.has(row.piHarnessCheck)) this.save(this.file(row.path), row);
    }
    if (Array.isArray(work.uncertain)) for (const row of work.uncertain.slice(-6)) {
      const value = clean(row, 260);
      if (mutation.has(value) || /^(edit|write) · .+/.test(value)) this.uncertain.add(value);
    }
  }

  start(block: any) {
    if (typeof block.id !== "string" || typeof block.name !== "string" || !/^[\w.-]{1,64}$/.test(block.name)) return;
    const name = block.name;
    this.calls.set(block.id, { name,
      path: writing(name) || name === "read" ? this.file(block.arguments?.path) : "",
      plan: name === "update_plan" ? block.arguments?.plan : undefined });
  }

  private plan(rows: unknown) {
    if (!Array.isArray(rows) || !rows.length || rows.length > 6) return;
    if (!rows.every(r => r && ["in_progress", "pending", "completed"].includes(r.status) && clean(r.step, 100))) return;
    this.open = ["in_progress", "pending"].flatMap(s => rows.filter(r => r.status === s).map(r => clean(r.step, 100)));
  }

  private save(file: string, details?: Save): Save {
    const status = details?.piHarnessCheck;
    const row: Save = { path: file };
    if (!file) return row;
    this.uncertain.delete("write · " + file);
    this.uncertain.delete("edit · " + file);
    this.checks.delete(key(file)); // A later unchecked save invalidates previous evidence.
    if (status && statuses.has(status)) {
      row.piHarnessCheck = status;
      this.checks.set(key(file), row);
    }
    return row;
  }

  finish(message: any, reported?: Set<string>) {
    const call = this.calls.get(message.toolCallId);
    this.calls.delete(message.toolCallId);
    const name = call?.name ?? message.toolName;
    const saves: Save[] = [];
    // Pi may emit an explicit abort result instead of leaving a missing result.
    if (message.isError && call && mutation.has(name)) {
      const first = Array.isArray(message.content) ? message.content[0]?.text : message.content;
      if (first === "Operation aborted") this.uncertain.add(label(call));
    }
    if (!message.isError && call) {
      if (writing(call.name) && call.path) saves.push(this.save(call.path, message.details));
      if (call.name === "update_plan") this.plan(call.plan);
    }
    if (name === "codemode") {
      // A failed parent can still have successful writes. Prefer the deduplicated
      // per-file checks, with Pi's own nested call statuses for older sessions.
      const files = new Map<string, Save>();
      const collect = (raw: unknown, details?: Save) => {
        const file = this.file(raw);
        if (!file || path.win32.isAbsolute(file) || file.includes(":") || file.split(/[\\/]/).includes("..")) return;
        files.set(key(file), this.save(file, details));
      };
      const nested = message.nestedCalls?.calls;
      if (Array.isArray(nested)) for (const child of nested) {
        if (writing(child?.name)) reported?.delete(child.arguments?.path);
        if (child?.status === "unfinished" && mutation.has(child.name)) this.uncertain.add(child.name);
        if (child?.status !== "ok") continue;
        if (writing(child.name)) collect(child.arguments?.path);
        if (child.name === "update_plan") this.plan(child.arguments?.plan);
      }
      const rows = message.details?.piHarnessFiles;
      if (Array.isArray(rows)) for (const row of rows) collect(row?.path, row);
      saves.push(...files.values());
    }
    const failure = call ? label(call) : typeof name === "string" && /^[\w.-]{1,64}$/.test(name) ? clean(name) : "tool";
    const notes = saves.filter(s => s.piHarnessCheck).map(s => "At save (" + s.piHarnessCheck + ") " + s.path);
    return { saves, notes, failure: message.isError ? failure : "" };
  }

  snapshot(): { work?: Work } {
    const pending = [...this.uncertain];
    for (const call of this.calls.values()) if (mutation.has(call.name)) pending.push(label(call));
    const uncertain = [...new Set(pending)].slice(-6);
    // A burst of routine passes should not hide an earlier unresolved problem.
    const checks = [...this.checks.values()].sort((a, b) =>
      Number(problems.has(a.piHarnessCheck!)) - Number(problems.has(b.piHarnessCheck!))).slice(-12);
    return this.open.length || checks.length || uncertain.length ? { work: { open: this.open, checks, uncertain } } : {};
  }
}

export function workNotes(work?: Work) {
  const unresolved: string[] = [], checked: string[] = [];
  for (const row of [...(work?.checks ?? [])].reverse()) {
    const status = row.piHarnessCheck;
    if (status && statuses.has(status)) (problems.has(status) ? unresolved : checked).push(status + " · " + row.path);
  }
  return { unresolved, checked };
}
