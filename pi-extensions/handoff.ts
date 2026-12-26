import { createHash, randomUUID } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, realpathSync, renameSync, statSync, unlinkSync, writeFileSync } from "node:fs";
import path from "node:path";
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";
import { keyPassages, messageText, restriction } from "./compaction.ts";
import { BranchWork, clean, clip, continuation, redactHistory, workNotes } from "./continuity.ts";
export { redactHistory };

function remember(list: string[], value: string, max: number) {
  if (!value) return;
  const index = list.indexOf(value);
  if (index !== -1) list.splice(index, 1);
  list.push(value);
  if (list.length > max) list.shift();
}

export function buildHandoff(entries: any[], next: string, cwd?: string) {
  let goal = "", pending = "";
  const progress: string[] = [], files: string[] = [], failures: string[] = [];
  const constraints: string[] = [], limits: string[] = [];
  const addNotes = (values: unknown) => {
    if (!Array.isArray(values)) return;
    for (const value of values) {
      const text = clean(value, 240);
      if (restriction.test(text)) remember(limits, text, 8);
      remember(constraints, text, 6);
    }
  };
  const work = new BranchWork(cwd);
  const addProgress = (value: unknown) => remember(progress, clean(value, 360), 3);
  const addFile = (value: unknown) => remember(files, work.file(value), 16);

  // buildContextEntries() supplies the active branch in context order, with retained turns
  // after the latest compaction. Earlier handoffs contribute structured fields only.
  for (const entry of entries) {
    if (entry?.type === "custom_message" && entry.customType === "piharness-handoff") {
      const data = entry.details?.handoff ?? entry.details;
      if (!data) continue;
      work.restore(data.work);
      goal ||= clean(data.goal);
      pending = clean(data.next) || pending;
      addNotes(data.constraints);
      if (typeof data.progress === "string") data.progress.split("\n").slice(-3).forEach(addProgress);
      if (Array.isArray(data.files)) data.files.slice(-16).forEach(addFile);
      if (Array.isArray(data.failures)) {
        for (const item of data.failures.slice(-5)) {
          if (typeof item === "string" && /^(?:[\w.-]{1,64}|(?:read|write|edit) · [^\r\n]+)$/.test(item))
            remember(failures, clean(item, 260), 5);
        }
      }
      continue;
    }
    if (entry?.type === "compaction" || entry?.type === "branch_summary") {
      const details = entry.details ?? {};
      work.restore(details.work);
      const summary = typeof entry.summary === "string" ? entry.summary : "";
      // Older summaries may store raw tool output in details.failures. Use selected fields only.
      goal ||= clean(details.goal) || clean(summary.match(/^(?:Goal: |## Goal\r?\n)(.+)$/m)?.[1]);
      addNotes(details.constraints);
      addNotes(details.restrictions);
      if (Array.isArray(details.progress)) details.progress.slice(-3).forEach(addProgress);
      else addProgress(details.progress ?? summary.match(/^(?:Recent progress: |### Done\r?\n)(.+)$/m)?.[1]);
      if (Array.isArray(details.modifiedFiles)) details.modifiedFiles.slice(-16).forEach(addFile);
      const request = Array.isArray(details.requests) ? details.requests.at(-1) : undefined;
      const latest = clean(request) || clean(summary.match(/^(?:Latest requests?: |## Next Steps\r?\n)(.+)$/m)?.[1]);
      if (latest && !continuation.test(latest)) pending = latest;
      continue;
    }
    if (entry?.type !== "message" || !entry.message) continue;
    const message = entry.message;
    if (message.role === "user") {
      // Extract requirements before shortening a long request for the visible goal.
      const request = redactHistory(messageText(message.content), true);
      addNotes([...keyPassages([request])]);
      const text = clean(request);
      if (!goal) goal = text;
      else if (text && text !== goal && !continuation.test(text)) pending = text;
    } else if (message.role === "assistant") {
      addProgress(messageText(message.content));
      if (!Array.isArray(message.content)) continue;
      for (const block of message.content) {
        if (block?.type === "toolCall") work.start(block);
      }
    } else if (message.role === "toolResult") {
      const { saves, notes, failure } = work.finish(message);
      if (failure) remember(failures, failure, 5);
      for (const row of saves) addFile(row.path);
      notes.forEach(addProgress);
    }
  }
  return { goal, progress: work.progress(progress).join("\n"), files: work.files(files, 16), failures,
    next: clean(next) || (pending !== goal ? pending : ""),
    ...work.snapshot(),
    ...(constraints.length ? { constraints: [...new Set([...limits, ...constraints])] } : {}) };
}

export function renderHandoff(data: ReturnType<typeof buildHandoff>, contextWindow: number): string {
  const limit = Math.max(1, Math.min(4000, Math.floor(contextWindow / 3)));
  const zh = /[\u3400-\u9fff]/.test(data.goal + data.next);
  const title = limit < 240
    ? (zh ? "项目接力 · 仅供历史参考" : "Project handoff · reference only")
    : (zh ? "项目接力 · 仅供历史参考，以当前请求和实际文件为准。"
      : "Project handoff. Historical reference only. Follow the current request and verify the files.");
  const { unresolved, checked } = workNotes(data.work);
  const fields = [
    [zh ? "目标" : "Goal", clean(data.goal), 26],
    [zh ? "下一步" : "Next", clean(data.next), 30],
    [zh ? "历史要求" : "Earlier requests", clean([...(data.constraints ?? [])].reverse()
      .sort((a,b) => Number(restriction.test(b)) - Number(restriction.test(a))).join(" · ")), 24],
    [zh ? "未完成" : "Unfinished", clean(data.work?.open.join(" · ")), 22],
    [zh ? "未确认，先核实" : "Inspect before retry", clean(data.work?.uncertain.join(" · ")), 14],
    [zh ? "待复查" : "Recheck", clean(unresolved.join(" · ")), 14],
    [zh ? "保存时检查" : "Checks at save", clean(checked.join(" · ")), 14],
    [zh ? "进展" : "Progress", clean(data.progress.split("\n").reverse().join(" · "), 1080), 22],
    [zh ? "涉及文件" : "Files", clean([...data.files].reverse().join(" · "), 1200), 14],
    [zh ? "历史失败" : "Failed tools", clean([...data.failures].reverse().join(" · ")), 8],
  ] as const;
  const shown = fields.filter(([, text]) => text);
  // In tight windows drop lower-priority sections before labels crowd out the task itself.
  let budget = limit - title.length - shown.reduce((n, [label]) => n + label.length + 3, 0);
  while (shown.length > 2 && budget < 64) budget += shown.pop()![0].length + 3;
  const total = shown.reduce((n, [, , weight]) => n + weight, 0);
  return clip(title + shown.map(([label, text, weight]) =>
    "\n【" + label + "】" + clip(text, Math.floor(budget * weight / total))).join(""), limit);
}

export type Handoff = ReturnType<typeof buildHandoff>;

// Give a bare "continue" a small reminder beside the current request. Carry
// whole items only, and never read a saved /handoff without a manual resume.
function resumeHint(data: Handoff, bytes: number) {
  const { unresolved } = workNotes(data.work);
  const { open = [], uncertain = [] } = data.work ?? {};
  if (!open.length && !uncertain.length && !unresolved.length) return;
  const zh = /[\u3400-\u9fff]/.test(data.goal + data.next + open.join(""));
  let text = zh ? "仅供历史参考。先核实当前状态，勿自动重放操作，以当前请求为准。"
    : "Historical reference only. Inspect current state before continuing. Never replay actions automatically.";
  const initial = text.length;
  for (const [label, items] of [
    [zh ? "未确认" : "Unconfirmed", uncertain],
    [zh ? "待复查" : "Recheck", unresolved],
    [zh ? "未完成" : "Unfinished", open],
    [zh ? "历史限制" : "Prior limit", [...(data.constraints ?? [])].reverse().filter(s => restriction.test(s))],
    [zh ? "上次请求" : "Last request", [data.next || data.goal]],
  ] as const) {
    for (const item of items) {
      const next = text + "\n" + label + " · " + item;
      if (item && Buffer.byteLength(next) <= bytes) text = next;
    }
  }
  return text.length > initial ? text : undefined;
}

type RecordV1 = {
  schema: 1; id: string; workspace: string; saved: string; model: string;
  handoff: Handoff; stamps: (string | null)[];
};

function fileStamp(root: string, filename: string): string | null {
  // A path came from a historical tool call. Never follow it outside this workspace.
  const inside = (file: string) => {
    const rel = path.relative(root, file);
    return rel !== ".." && !rel.startsWith(".." + path.sep) && !path.isAbsolute(rel);
  };
  try {
    const file = path.resolve(root, filename);
    if (!inside(file)) return null;
    const target = realpathSync.native(file);
    if (!inside(target)) return null;
    const info = statSync(target);
    return info.isFile() ? [info.size, info.mtimeMs].join("/") : null;
  } catch {
    return null;
  }
}

function saveRecord(file: string, record: RecordV1 | ProjectMemory) {
  mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
  const pending = file + "." + randomUUID() + ".tmp";
  try {
    writeFileSync(pending, JSON.stringify(record), { flag: "wx", mode: 0o600 });
    renameSync(pending, file);
  } finally {
    if (existsSync(pending)) unlinkSync(pending);
  }
}

function readRecord(file: string, workspace: string, cwd: string): RecordV1 {
  if (statSync(file).size > 65536) throw new Error("Invalid handoff size");
  const record = JSON.parse(readFileSync(file, "utf8"));
  const data = record?.handoff;
  if (record?.schema !== 1 || record.workspace !== workspace || !data ||
      ![record.id, record.saved, record.model, data.goal, data.progress, data.next].every(v => typeof v === "string") ||
      !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(record.id) ||
      ![data.files, data.failures].every(a => Array.isArray(a) && a.every(v => typeof v === "string")) ||
      data.files.length > 16 || data.failures.length > 5 || !Array.isArray(record.stamps) ||
      !record.stamps.every(s => s === null || typeof s === "string")) throw new Error("Invalid project handoff");
  // Pi persists custom message details as well as visible text. Reapply current field
  // selection and redaction to older records before either can reach a session.
  const entry = { type: "custom_message", customType: "piharness-handoff", details: { handoff: data } };
  const handoff = buildHandoff([entry], data.next, cwd);
  const work = new BranchWork(cwd);
  const files = data.files.map((name: string) => work.file(name));
  if (record.stamps.length !== files.length || files.includes("")) throw new Error("Invalid project handoff");
  // Older records may contain both the absolute and relative path. Keep the
  // stamp belonging to the last spelling of each file instead of shifting it.
  const stamps = handoff.files.map(name => record.stamps[files.lastIndexOf(name)]);
  return { ...record, handoff, stamps };
}

function projectIdentity(cwd: string) {
  const folder = realpathSync.native(cwd);
  const key = process.platform === "win32" ? folder.toLowerCase() : folder;
  return { folder, workspace: createHash("sha256").update(key).digest("hex") };
}

type Note = { key: string; text: string; saved: number };
type ProjectMemory = { schema: 1; workspace: string; notes: Note[] };
const maxNotes = 12;
const stale = (note: Note) => Date.now() - note.saved > 90 * 86400000;
const validKey = (key: unknown): key is string => typeof key === "string"
  && /^[\p{L}\p{N}._-]{1,32}$/u.test(key) && clean(key + "=value") === key + "=value";

function readMemory(file: string, workspace: string): Note[] {
  if (!existsSync(file)) return [];
  if (statSync(file).size > 32768) throw new Error("Invalid project memory size");
  const data = JSON.parse(readFileSync(file, "utf8"));
  if (data?.schema !== 1 || data.workspace !== workspace || !Array.isArray(data.notes) || data.notes.length > maxNotes)
    throw new Error("Invalid project memory");
  return data.notes.map((item: Note) => {
    if (!validKey(item?.key) || !Number.isSafeInteger(item.saved) || item.saved <= 0 || item.saved > Date.now()
        || typeof item.text !== "string" || !item.text.trim() || item.text.length > 300)
      throw new Error("Invalid project note");
    return { key: item.key, text: clean(item.text, 300), saved: item.saved };
  });
}

function registerMemory(pi: ExtensionAPI, root: string) {
  const fileFor = (workspace: string) => path.join(root, ".local", "project-memory", workspace + ".json");
  const enabled = (ctx: ExtensionContext) => ctx.model?.provider === "piharness" && ctx.sessionManager.getSessionFile();
  const usage = "/memory set <key> <note> | show | forget <key> | clear";
  pi.registerCommand?.("memory", {
    description: "Project notes · 项目记忆  " + usage,
    async handler(args, ctx) {
      const notify = (text: string) => ctx.ui.notify(text, "info");
      if (!enabled(ctx)) return notify("仅用于本地非临时会话 · Use a local model with session history enabled.");
      try {
        const { workspace } = projectIdentity(ctx.cwd);
        const file = fileFor(workspace);
        const [action = "show", key, ...words] = args.trim() ? args.trim().split(/\s+/) : [];
        if (action === "clear" && !key) {
          if (existsSync(file)) unlinkSync(file);
          return notify("已清除项目记忆 · Project notes cleared.");
        }
        const notes = readMemory(file, workspace);
        if (action === "show" && !key) {
          return notify(notes.map(n => [new Date(n.saved).toISOString().slice(0, 10), n.key,
            stale(n) ? "(已过期 / stale)" : "", n.text].filter(Boolean).join(" ")).join("\n")
            || "暂无项目记忆 · No project notes. " + usage);
        }
        if (!validKey(key)) return notify(usage);
        const updated = notes.filter(n => n.key !== key);
        if (action === "set" && words.length) {
          if (updated.length >= maxNotes) return notify("已达 12 条上限 · Use /memory forget <key> first.");
          const text = words.join(" ");
          if (text.length > 300) return notify("每条最多 300 字符 · Limit each note to 300 characters.");
          if (clean(text) !== text) return notify("请移除敏感信息和代码块 · Remove credentials and code blocks.");
          updated.unshift({ key, text, saved: Date.now() });
        } else if (action === "forget" && !words.length) {
          if (updated.length === notes.length) return notify("未找到 · Unknown note.");
        } else return notify(usage);
        if (updated.length) saveRecord(file, { schema: 1, workspace, notes: updated });
        else unlinkSync(file);
        return notify(action === "set" ? "已保存项目记忆 · Project note saved." : "已删除 · Project note removed.");
      } catch {
        ctx.ui.notify("项目记忆读写失败 · Cannot access project notes.", "error");
      }
    },
  });

  // This transform runs per request, including after compaction. Do not append notes to
  // session history, the system prompt, automatic handoffs or a cloud provider's input.
  pi.on?.("context", async (event, ctx) => {
    if (!enabled(ctx) || !event.messages.length) return;
    try {
      const { workspace } = projectIdentity(ctx.cwd);
      const notes = readMemory(fileFor(workspace), workspace).filter(n => !stale(n));
      const last = event.messages.at(-1)!;
      const resume = last.role === "user" && continuation.test(messageText(last.content).trim())
        && !!ctx.sessionManager.buildContextEntries;
      if (!notes.length && !resume) return;
      const usage = ctx.getContextUsage();
      const window = usage?.contextWindow || ctx.model?.contextWindow || 4096;
      let used = usage?.tokens;
      if (used == null) {
        const { estimateTokens } = await import("@earendil-works/pi-coding-agent");
        used = event.messages.reduce((n, m) => n + estimateTokens(m), 0);
      }
      const reserve = Math.min(Math.floor(window / 2), Math.max(4096, (ctx.model?.maxTokens ?? 0) + 2048));
      const bytes = Math.min(2048, Math.floor(window / 8), window - used - reserve - 128);
      let text = "Project notes for reference only. Current requests and verified files take precedence.";
      // Keep whole notes. A clipped qualifier could reverse the meaning of a project decision.
      let included = 0;
      for (const note of notes) {
        const next = text + "\n[" + note.key + "] " + note.text;
        if (Buffer.byteLength(next) > bytes) continue;
        text = next;
        included++;
      }
      const room = bytes - (included ? Buffer.byteLength(text) + 32 : 0);
      const hint = resume && room >= 192 ? resumeHint(buildHandoff(ctx.sessionManager.buildContextEntries(), "", ctx.cwd), room) : "";
      if (!included && !hint) return;
      const messages = event.messages.slice();
      if (included) messages.unshift({ role: "custom", customType: "piharness-memory", content: text,
        display: false, timestamp: notes[0].saved });
      if (hint) messages.splice(-1, 0, { role: "custom", customType: "piharness-resume", content: hint,
        display: false, timestamp: last.timestamp });
      return { messages };
    } catch {
      // Missing SDK estimates or corrupt notes must never break a local inference request.
      return;
    }
  });
}

export function registerHandoff(pi: ExtensionAPI, root: string) {
  registerMemory(pi, root);
  pi.registerCommand?.("handoff", {
    description: "Project handoff · 项目接力  /handoff save [next step] | show | resume | clear",
    async handler(args, ctx) {
      const [action = "show", ...words] = args.trim() ? args.trim().split(/\s+/) : [];
      const notify = (text: string) => ctx.ui.notify(text, "info");
      try {
        const { folder, workspace } = projectIdentity(ctx.cwd);
        const file = path.join(root, ".local", "handoffs", workspace + ".json");
        if (action === "save") {
          await ctx.waitForIdle();
          const handoff = buildHandoff(ctx.sessionManager.buildContextEntries(), words.join(" "), ctx.cwd);
          if (!handoff.goal && !handoff.progress && !handoff.next) {
            return notify("当前分支没有可保存的任务 · No task to save on this branch.");
          }
          saveRecord(file, { schema: 1, id: randomUUID(), workspace, saved: new Date().toISOString(),
            model: clean(ctx.model?.id, 120), handoff, stamps: handoff.files.map(name => fileStamp(folder, name)) });
          return notify("已保存本地接力 · Handoff saved. /handoff show");
        }
        if (words.length || !["show", "resume", "clear"].includes(action)) {
          return notify("/handoff save [下一步 / next step] | show | resume | clear");
        }
        if (!existsSync(file)) return notify("当前项目暂无接力 · Use /handoff save [next step]");
        if (action === "clear") {
          unlinkSync(file);
          return notify("已清除本地接力 · Saved handoff cleared.");
        }
        if (action === "resume") await ctx.waitForIdle();
        const record = readRecord(file, workspace, ctx.cwd);
        const { handoff, stamps } = record;
        const changed = handoff.files.filter((name, i) => fileStamp(folder, name) !== stamps[i]);
        const note = changed.length ? "\n保存后有变化 · Changed since save\n" + changed.map(name => clean(name, 240)).join("\n") : "";
        const from = clean(record.model, 120) + " · " + clean(record.saved, 40);
        if (action === "show") {
          return notify(from + "\n" + renderHandoff(handoff, 12000) + note + "\n/handoff resume");
        }
        const entries = ctx.sessionManager.buildContextEntries();
        if (entries.some(e => e.type === "custom_message" && e.customType === "piharness-handoff"
            && (e.details as { id?: string } | undefined)?.id === record.id)) {
          return notify("当前分支已接续 · Already loaded on this branch.");
        }
        const usage = ctx.getContextUsage();
        const window = usage?.contextWindow || ctx.model?.contextWindow || 4096;
        let tokens = usage?.tokens ?? 0;
        if (usage?.tokens == null && entries.length) {
          // Pi cannot report usage immediately after compaction. Count the active summary
          // and retained messages using its own estimator, never the discarded history.
          const { estimateTokens, sessionEntryToContextMessages } = await import("@earendil-works/pi-coding-agent");
          tokens = entries.flatMap(sessionEntryToContextMessages).reduce((n, message) => n + estimateTokens(message), 0);
        }
        const available = window - tokens - Math.min(4096, Math.floor(window / 2));
        if (available < 160) return notify("请在新会话接续 · Resume in a new session.");
        const size = Math.min(window, available * 2);
        const content = renderHandoff(handoff, size) + clip(note, Math.min(480, Math.floor(size / 12)));
        pi.sendMessage({ customType: "piharness-handoff", content, display: true,
          details: { id: record.id, handoff } }, { triggerTurn: false });
      } catch (error) {
        ctx.ui.notify("项目接力失败 · " + clean(String(error), 200), "error");
      }
    },
  });
}
