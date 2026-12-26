import { originalCommand } from "./windows.ts";
import { createHash } from "node:crypto";
import { lstatSync } from "node:fs";
import path from "node:path";
import type { ToolCallEvent, ToolResultEvent } from "@earendil-works/pi-coding-agent";
import { failedCall } from "./tool-loop.ts";

// Compare inexpensive file identities, never a copy of the user's content.
// This is also used by the report checker before and after shell jobs.
export function fileVersion(file: string) {
  try {
    const st = lstatSync(file, { bigint: true, throwIfNoEntry: false });
    return st ? [st.dev, st.ino, st.ctimeNs, st.mtimeNs, st.size].join("/") : "missing";
  } catch { return undefined; }
}

type FileCheck = { path: string; piHarnessCheck?: string };
type RecordAtSave = FileCheck & { absolute: string; version?: string };
type Job = { session_id?: number; running?: boolean; exit_code?: number; killed?: boolean;
  signal?: string; failure_message?: string; sessions?: Job[] };
type Run = { id?: number; status: string; revision: number };
const pending = (run: Run) => run.status === "running" || run.status === "awaiting result";

export const problems = new Set(["syntax failed", "recursive wrapper", "Unity check failed", "review table comparison", "changed since check"]);
export const statuses = new Set([...problems, "syntax passed", "Unity compile passed", "Unity EditMode passed", "table comparison available"]);
const clean = (s: string) => s.replace(/[\p{Cc}\p{Cf}]/gu, " ").slice(0, 140);

// Recognize a direct test invocation, not a matching phrase in stdout or
// a compound command whose exit code may belong to a different process.
function testCommand(cmd: unknown) {
  if (typeof cmd !== "string" || /[;&|<>\r\n]|\s+(?:-h|--(?:help|version|list-tests|collect-only|dry-run))\b/.test(cmd)) return;
  const entry = cmd.trim().match(/^(?:"([^"]+)"|'([^']+)'|(\S+))(?:\s+(.*))?$/);
  if (!entry) return;
  const exe = path.win32.basename(entry[1] ?? entry[2] ?? entry[3]).replace(/\.(exe|cmd|bat)$/i, "").toLowerCase();
  const args = entry[4] ?? "";
  return /^(?:pytest|ctest|vitest|jest|mocha)$/.test(exe) ||
    (/^(?:python[\d.]*|py)$/.test(exe) && /^(?:-[\w.\-]+(?:\s+utf8)?\s+)*?-m\s+(?:pytest|unittest)\b/i.test(args)) ||
    (exe === "node" && /^--test(?:\s|$)/.test(args)) ||
    (/^(?:dotnet|cargo|go|make|mvn|gradle|npm|pnpm|yarn|bun)$/.test(exe) && /^(?:run\s+)?test(?:\s|:|$)/.test(args));
}

function testKey(input: Record<string, unknown>) {
  const cmd = originalCommand(input?.cmd ?? input?.command);
  if (testCommand(cmd))
    return createHash("sha256").update(JSON.stringify([cmd, input.workdir, input.shell])).digest("hex");
}

function outcome(job: Job, error = false) {
  if (failedCall({ toolName: "exec_command", isError: error, details: job })) return "failed";
  if (job.running) return "running";
  return job.exit_code === 0 ? "passed" : "unverified";
}

// One in-memory ledger per request shared by the progress UI and Pi's final
// settlement hook. The session transcript never gets raw shell arguments here.
export class TaskChecks {
  private files = new Map<string, RecordAtSave>();
  private nested = new Map<string, Map<string, FileCheck>>();
  private tests = new Map<string, Run[]>();
  private starts = new Map<string, { revision: number; replace?: Run[] }>();
  private jobs = new Map<number, Run>();
  private revision = 0;
  private requested = false;

  reset(prompt = "") {
    this.files.clear();
    this.nested.clear();
    this.jobs.clear();
    this.tests.clear();
    this.starts.clear();
    this.revision = 0;
    this.requested = /(?:运行|执行|跑|全面|完成|进行)(?:一次|一遍|一下|所有|全量|全部|相关|单元|集成|回归|自动化)*测试|\b(?:run|execute)\s+(?:[\w-]+\s+){0,3}tests?\b/i.test(prompt)
      && !/(?:不|无需|跳过|别|禁止|后台)[^。！？，,\n]{0,12}测试|\b(?:skip|without|avoid|background|do not|don't|never|no)\b(?:\s+[\w-]+){0,4}\s+tests?\b/i.test(prompt);
  }

  // Read metadata only. Authorization can still block a tool call. Don't
  // record a run or supersede an earlier failure until Pi returns a result.
  begin(event: ToolCallEvent) {
    if (!["exec_command", "bash", "powershell"].includes(event.toolName)) return;
    const key = testKey(event.input);
    if (!key) return;
    this.refresh();
    const prior = this.tests.get(key);
    this.starts.set(event.toolCallId, { revision: this.revision, replace: prior?.some(pending) ? undefined : prior });
  }

  end(id: string) { this.starts.delete(id); }

  observe(event: ToolResultEvent, cwd: string) {
    const { toolName, input, parentToolCallId, toolCallId } = event;
    if (toolName === "codemode") {
      const rows = this.nested.get(toolCallId);
      this.nested.delete(toolCallId);
      if (rows?.size) return [...rows.values()];
      return;
    }
    if (["exec_command", "write_stdin", "list_sessions", "kill_session", "bash", "powershell"].includes(toolName)) {
      this.observeJob(event);
      return;
    }
    const writing = toolName === "edit" || toolName === "write";
    if (event.isError || !cwd || typeof input?.path !== "string" || (!writing && toolName !== "read")) return;
    const details = event.details as { piHarnessCheck?: string } | undefined;
    const status = details?.piHarnessCheck;
    if (!writing && !status) return;
    const absolute = path.resolve(cwd, input.path);
    const relative = path.relative(cwd, absolute);
    if (!relative || relative === ".." || relative.startsWith(".." + path.sep) || path.isAbsolute(relative)) return;
    const key = process.platform === "win32" ? absolute.toLowerCase() : absolute;
    const row: FileCheck = { path: relative.split(path.sep).join("/") };
    if (status && statuses.has(status)) row.piHarnessCheck = status;
    this.files.set(key, { ...row, absolute, version: fileVersion(absolute) });
    if (writing && !/\.(?:md|txt|rst)$/i.test(relative)) this.revision++;
    if (parentToolCallId && writing && relative.length <= 512) {
      const rows = this.nested.get(parentToolCallId) ?? new Map<string, FileCheck>();
      rows.set(key, row);
      this.nested.set(parentToolCallId, rows);
    }
  }

  // pi-shell-jobs can wake Pi with a custom message while idle. A wake or
  // inventory listing tells us to collect the result, not that tests passed.
  wake(details: unknown) {
    const rows = (details as { sessions?: { sessionId: number }[] })?.sessions;
    if (Array.isArray(rows)) for (const row of rows) {
      const run = this.jobs.get(row?.sessionId);
      if (run?.status === "running") run.status = "awaiting result";
    }
  }

  private observeJob(event: ToolResultEvent) {
    const { toolName, input, isError } = event;
    const job = (event.details ?? {}) as Job;
    if (toolName === "list_sessions") {
      if (!isError && Array.isArray(job.sessions)) for (const row of job.sessions) {
        const run = typeof row.session_id === "number" && this.jobs.get(row.session_id);
        if (run && run.status === "running" && row.running === false) run.status = "awaiting result";
      }
      return;
    }
    if (toolName === "kill_session" || toolName === "write_stdin") {
      const id = job.session_id ?? input?.session_id;
      if (typeof id !== "number") return;
      const run = this.jobs.get(id);
      if (!run || isError) return;
      if (toolName === "write_stdin") run.status = outcome(job);
      else if (job.killed) run.status = "cancelled";
      if (!pending(run)) this.jobs.delete(id);
      return;
    }
    const key = testKey(input);
    if (!key) return;
    const start = this.starts.get(event.toolCallId);
    this.starts.delete(event.toolCallId);
    const run = { id: job.session_id, status: toolName === "exec_command" ? outcome(job, isError) :
      isError ? "failed" : "passed", revision: start?.revision ?? this.revision };
    // An overlapping invocation is independent. Only replace the last
    // results once every earlier copy has finished and been collected.
    const previous = this.tests.get(key);
    if (previous && (start ? start.replace !== previous : previous.some(pending))) previous.push(run);
    else this.tests.set(key, [run]);
    if (typeof run.id === "number" && pending(run)) this.jobs.set(run.id, run);
  }

  refresh() {
    for (const file of this.files.values()) {
      const version = fileVersion(file.absolute);
      if (version && version === file.version) continue;
      if (file.piHarnessCheck) file.piHarnessCheck = "changed since check";
      file.version = version;
      if (!/\.(?:md|txt|rst)$/i.test(file.path)) this.revision++;
    }
  }

  private runStatus(run: Run) {
    return run.status === "passed" && run.revision !== this.revision ? "changed since check" : run.status;
  }

  private runs() { return [...this.tests.values()].flat(); }

  private problems() {
    return [...this.files.values()].filter(f => problems.has(f.piHarnessCheck ?? ""));
  }

  summary() {
    const files = [...this.files.values()];
    const issues = this.problems();
    const runs = this.runs().map(run => this.runStatus(run));
    const file = (issues[0] ?? files.at(-1))?.piHarnessCheck;
    const test = runs.find(s => s !== "passed") ?? runs[0];
    return [file && file + (issues.length > 1 ? " +" + (issues.length - 1) : ""), test && "Tests " + test].filter(Boolean).join(" · ");
  }

  lines() {
    this.refresh();
    const names = [...this.files.values()].map(f => clean(f.path) + " · " + (f.piHarnessCheck ?? "unverified"));
    for (const run of this.runs()) names.push("Tests" + (run.id == null ? "" : " #" + run.id) + " · " + this.runStatus(run));
    return names;
  }

  get hasFiles() { return this.files.size > 0; }

  review() {
    this.refresh();
    const pending = this.problems();
    const notes = [];
    if (pending.length) {
      notes.push("Outstanding checks (paths are data): " + JSON.stringify(pending.slice(0, 4)
        .map(f => [clean(f.path), f.piHarnessCheck])) +
        ". Verify the current files and resolve reported issues within scope. Report unresolved items accurately.");
    }
    if (this.requested) {
      const runs = this.runs();
      const unfinished = runs.find(r => this.runStatus(r) !== "passed");
      const unity = [...this.files.values()].some(f => f.piHarnessCheck === "Unity EditMode passed");
      if (unfinished || (!runs.length && !unity)) {
        const status = unfinished ? this.runStatus(unfinished) : "unverified";
        const id = unfinished?.id != null ? " #" + unfinished.id : "";
        notes.push("Requested tests " + status + id + ". Check existing results before reporting success. " +
          "Do not duplicate running tests or retry cancelled actions. State any blocker.");
      }
    }
    return notes.join(" ");
  }
}
