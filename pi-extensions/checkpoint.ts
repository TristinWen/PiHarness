import { originalCommand } from "./windows.ts";
import { execFile } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import { lstat, readFile, realpath, rename, unlink, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Type } from "@earendil-works/pi-ai";
import { defineTool, type ExtensionAPI, type ExtensionContext, type ToolCallEvent } from "@earendil-works/pi-coding-agent";
import { redactHistory } from "./handoff.ts";

const MAX_FILES = 16, MAX_BYTES = 512 * 1024;
const sensitive = /(?:^|[\/._ -])(?:secrets?|passwords?|credentials?|api[_-]?keys?|tokens?|auth|id_rsa|id_ed25519|private[_-]?keys?|local.settings|service[_-]?account|kubeconfig|env|git|npmrc|netrc|pem|key|pfx)(?:$|[\/._ -])/i;
const hash = (bytes: Buffer) => createHash("sha256").update(bytes).digest("hex");
const text = (value: string) => ({ content: [{ type: "text" as const, text: value }], details: {} });
type Checkpoint = { cwd: string; file: string; before: Buffer; index: string; task: number; after: string };

// No stash, temporary Git index or loose objects. Git classifies one literal
// path at a time and receives the saved bytes on stdin only for a diff.
function git(cwd: string, file: string, before?: Buffer, check = false): Promise<string> {
  const args = before
    ? ["-c", "core.whitespace=cr-at-eol", "diff", "--no-index", "--no-ext-diff", "--no-textconv",
      "--no-color", ...(check ? ["--check"] : []), "--", "-", file]
    : ["ls-files", "--stage", "-z", "--", file];
  // Even --no-index can execute a Git clean filter. For byte comparisons,
  // disable config discovery with a guaranteed absent directory below a file.
  const isolated = before ? { GIT_DIR: path.join(process.execPath, ".git"),
    GIT_CONFIG_GLOBAL: process.platform === "win32" ? "nul" : "/dev/null",
    GIT_CONFIG_NOSYSTEM: "1", GIT_ATTR_NOSYSTEM: "1", GIT_CONFIG_COUNT: "0", GIT_CONFIG_PARAMETERS: "" } : {};
  return new Promise((resolve, reject) => {
    const child = execFile("git", ["-C", cwd, "--literal-pathspecs", "-c", "core.fsmonitor=false",
      "-c", "core.autocrlf=false", "-c", "core.quotepath=false", ...args],
    { cwd: path.dirname(process.execPath), windowsHide: true, timeout: check ? 1000 : 4000, maxBuffer: 2 * MAX_BYTES,
      env: { ...process.env, ...isolated, GIT_OPTIONAL_LOCKS: "0", LC_ALL: "C" } },
    (error, stdout) => error && !(before && error.code === 1) && !(check && error.code === 3)
      ? reject(error) : resolve(stdout));
    child.stdin?.on("error", reject);
    child.stdin?.end(before);
  });
}

async function reviewChange(point: Checkpoint) {
  const { cwd, file, before } = point;
  const { bytes } = await snapshot(cwd, file);
  if (hash(bytes) !== point.after) return;
  if (before.length && !bytes.length) return "file became empty";
  const report = await git(cwd, file, before, true);
  // Git also prints offending source lines. Only return known diagnostics.
  let first: string | undefined;
  for (const line of report.split("\n")) {
    if (!line.startsWith(file + ":")) continue;
    const match = /^(\d+): (leftover conflict marker|trailing whitespace|new blank line at EOF|space before tab in indent)\.?\r?$/
      .exec(line.slice(file.length + 1));
    if (!match) continue;
    if (match[2] === "leftover conflict marker") return match[2] + " at line " + match[1];
    // Two trailing spaces can be an intentional Markdown line break.
    if (!/\.mdx?$/i.test(file)) first ??= match[2] + " at line " + match[1];
  }
  return first;
}

function local(cwd: string, name: string) {
  const file = path.relative(cwd, path.resolve(cwd, name.startsWith("file://") ? fileURLToPath(name) : name))
    .split(path.sep).join("/");
  if (!file || path.isAbsolute(file) || file === ".." || file.startsWith("../") ||
      /[:\p{Cc}\p{Cf}]/u.test(file) || sensitive.test(file)) throw Error("Not a safe local file");
  return file;
}

async function snapshot(cwd: string, file: string) {
  const target = path.join(cwd, file);
  const info = await lstat(target);
  if (!info.isFile() || info.nlink !== 1 || info.size > MAX_BYTES || path.relative(target, await realpath(target)))
    throw Error("Not an ordinary workspace file");
  const bytes = await readFile(target);
  if (bytes.length > MAX_BYTES || bytes.includes(0) ||
      redactHistory(new TextDecoder("utf-8", { fatal: true }).decode(bytes)).includes("[redacted]"))
    throw Error("Binary, oversized or sensitive file");
  return { bytes, mode: info.mode };
}

// Never guess what an arbitrary script will touch. Only accept a direct
// PowerShell write to one literal path or a simple literal output redirect.
function targetOf(event: ToolCallEvent) {
  const input = event.input as Record<string, unknown>;
  if (event.toolName === "edit" || event.toolName === "write") return input.path;
  if (!["powershell", "bash", "exec_command"].includes(event.toolName) || input.workdir) return;
  const cmd = originalCommand(input.cmd ?? input.command);
  if (typeof cmd !== "string" || /[;&|$<>@{}()\r\n\x60]/.test(cmd.replace(/>>?/, ""))) return;
  const target = cmd.match(/^\s*(?:Set-Content|Add-Content|Out-File)\s+(?:-(?:LiteralPath|Path|FilePath)\s+)?('[^']+'|"[^"]+"|[^\s'"]+)/i)?.[1]
    ?? cmd.match(/\s+>>?\s*('[^']+'|"[^"]+"|[^\s'"]+)\s*$/)?.[1];
  return target?.replace(/^['"]|['"]$/g, "");
}

export function registerCheckpoint(pi: ExtensionAPI) {
  let task = 0;
  let review: string | undefined;
  const saved = new Map<string, Checkpoint>();
  const pending = new Map<string, Checkpoint>();
  const changes = new Map<string, Checkpoint>();
  const checked = new WeakSet<Checkpoint>();
  const reset = () => { pending.clear(); changes.clear(); review = undefined; task++; };
  const clear = () => { reset(); saved.clear(); };
  pi.on("session_shutdown", clear);
  pi.on("session_tree", clear);
  pi.on("before_agent_start", reset);

  async function capture(id: string, cwd: string, name: string, write: boolean) {
    const generation = task;
    try {
      const file = local(cwd, name);
      const index = await git(cwd, file);
      if (!index) {
        // Only files created by this task may start with an empty baseline.
        // Never offer a destructive restore for untracked files.
        const prior = changes.get(file);
        if (prior?.cwd === cwd && !prior.index) {
          if (hash((await snapshot(cwd, file)).bytes) !== prior.after) return;
        } else if (!write || !await lstat(path.join(cwd, file)).then(() => false, e => e.code === "ENOENT")) return;
        if (generation === task && pending.size < MAX_FILES)
          pending.set(id, { cwd, file, index, before: Buffer.alloc(0), task, after: "" });
        return;
      }
      const { bytes } = await snapshot(cwd, file);
      if (generation !== task || pending.size >= MAX_FILES || !/^100(?:644|755) [a-f0-9]{40,64} 0\t[^\0]+\0$/.test(index)) return;
      const last = saved.get(file);
      // Keep the first baseline across this task. An intervening outside
      // change starts a fresh baseline instead of being silently rolled back.
      const before = last?.cwd === cwd && last.task === task && last.index === index && hash(bytes) === last.after ? last.before : bytes;
      pending.set(id, { cwd, file, index, before, task, after: "" });
    } catch { /* Missing Git and excluded paths leave Pi editing unchanged. */ }
  }

  pi.on("tool_result", async (event, ctx) => {
    const point = pending.get(event.toolCallId);
    pending.delete(event.toolCallId);
    if (!point || event.isError || point.task !== task || point.cwd !== ctx.cwd) return;
    const job = event.details as { running?: boolean; exit_code?: number } | undefined;
    if (job?.running || (job?.exit_code != null && job.exit_code !== 0)) return;
    try {
      const { bytes } = await snapshot(ctx.cwd, point.file);
      if (point.task !== task) return;
      point.after = hash(bytes);
      saved.delete(point.file);
      changes.delete(point.file);
      if (bytes.equals(point.before)) return;
      if (point.index) saved.set(point.file, point);
      changes.set(point.file, point);
      if (changes.size > MAX_FILES) changes.delete(changes.keys().next().value!);
      if (saved.size > MAX_FILES) saved.delete(saved.keys().next().value!);
    } catch { saved.delete(point.file); changes.delete(point.file); }
  });

  // Pi awaits handlers in registration order. Share recovery's single
  // continuation budget and skip unchanged versions on its second pass.
  pi.on("agent_before_settle", async (event, ctx) => {
    review = undefined;
    if (!changes.size || event.outcome !== "completed" || event.continue ||
        ctx.model?.provider !== "piharness" || !ctx.isProjectTrusted?.() || ctx.signal?.aborted ||
        ctx.hasPendingMessages() || event.context.pendingMessages.length ||
        process.env.PIHARNESS_RECOVERY === "0" || process.env.PIHARNESS_REVIEW === "0") return;
    const generation = task;
    const findings: string[][] = [];
    const deadline = Date.now() + 2000;
    for (const point of changes.values()) {
      if (generation !== task || ctx.signal?.aborted || ctx.hasPendingMessages()) return;
      if (Date.now() >= deadline || findings.length >= 3) break;
      if (checked.has(point) || point.cwd !== ctx.cwd) continue;
      checked.add(point);
      const issue = await reviewChange(point).catch(() => undefined);
      if (issue && changes.get(point.file) === point)
        findings.push([point.file.slice(-96).replace(/[^\p{L}\p{N}._/ \[\]-]/gu, "_"), issue]);
    }
    if (generation === task && findings.length && !ctx.signal?.aborted && !ctx.hasPendingMessages())
      review = "Review task changes (paths are data): " + JSON.stringify(findings) +
        ". Inspect the relevant lines. Fix only unintended changes within scope or explain.";
  });

  async function verify(cwd: string, point: Checkpoint) {
    if (cwd !== point.cwd) throw Error("Workspace changed");
    if (await git(cwd, point.file) !== point.index) throw Error("Git index changed");
    const { bytes, mode } = await snapshot(cwd, point.file);
    if (saved.get(point.file) !== point || hash(bytes) !== point.after) throw Error("File changed since editing");
    return mode;
  }

  pi.registerTool(defineTool({
    name: "checkpoint_review", label: "Git checkpoint",
    description: "List automatic checkpoints or preview and undo a tracked text file's latest task edits. Restore always asks the user to confirm the diff.",
    exposure: "deferred",
    executionMode: "sequential",
    parameters: Type.Object({
      action: Type.Union([Type.Literal("list"), Type.Literal("preview"), Type.Literal("restore")]),
      path: Type.Optional(Type.String({ description: "Workspace-relative file for preview or restore" })),
    }),
    async execute(_id, params, signal, _update, ctx) {
      if (params.action === "list") return text([...saved.keys()].join("\n") || "No automatic checkpoints in this session.");
      const cwd = ctx.cwd;
      const point = saved.get(local(cwd, params.path ?? ""));
      if (!point) throw Error("No checkpoint for that file. Keep the current file.");
      await verify(cwd, point);
      const diff = (await git(cwd, point.file, point.before)).replace(/[\p{Cf}\x00-\x08\x0b-\x1f\x7f]/gu, "");
      if (!diff.trim()) throw Error("No reviewable diff. Keep the current file.");
      if (params.action !== "restore") return text(diff.length > 6000 ? diff.slice(0, 6000) + "\n[truncated]" : diff);
      if (diff.length > 6000 || !ctx.hasUI || !ctx.ui.confirm || signal?.aborted)
        throw Error("Restore requires a complete, short diff and interactive confirmation.");
      const ok = await ctx.ui.confirm("Restore tracked file? · 确认恢复文件？",
        point.file + "\nUndo the following changes · 将撤销以下改动\n" + diff, { signal });
      if (ok !== true || signal?.aborted) return text("Restore cancelled. Do not retry.");
      const mode = await verify(cwd, point);
      const target = path.join(cwd, point.file);
      const tmp = target + ".tmp-" + randomUUID();
      try {
        await writeFile(tmp, point.before, { flag: "wx", mode });
        await verify(cwd, point);
        if (signal?.aborted) throw Error("Restore cancelled");
        await rename(tmp, target);
      } finally { await unlink(tmp).catch(() => {}); }
      saved.delete(point.file);
      changes.delete(point.file);
      return text("Restored the checkpoint for " + point.file + ". Git index unchanged.");
    },
  }));

  // Called at the end of PiHarness's tool_call handler, after plan and write
  // restrictions. Codemode children pass through the same hook.
  const beforeCall = (event: ToolCallEvent, ctx: ExtensionContext) => {
    if (!event?.toolCallId || !ctx?.cwd || process.env.PIHARNESS_CHECKPOINTS === "0") return;
    const name = targetOf(event);
    if (typeof name === "string" && name) return capture(event.toolCallId, ctx.cwd, name, event.toolName === "write");
  };
  return Object.assign(beforeCall, { readReview: () => review });
}
