import type { SessionBeforeCompactEvent } from "@earendil-works/pi-coding-agent";

type Checkpoint = {
  goal: string; focus: string; requests: string[]; constraints: string[]; restrictions: string[]; progress: string[];
  failures: string[]; tools: string[]; modifiedFiles: string[]; readFiles: string[];
};

export function messageText(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content.filter(block => block?.type === "text" && typeof block.text === "string")
    .map(block => block.text).join("\n");
}

// Persist a small fixed vocabulary, never free-form tool output or diagnostics.
export function checkedSave(details: unknown, path: string) {
  const status = (details as {piHarnessCheck?: unknown} | undefined)?.piHarnessCheck;
  if (typeof status === "string" && ["syntax passed","syntax failed","Unity check failed",
      "Unity compile passed","Unity EditMode passed","review table comparison","table comparison available"].includes(status))
    return "At save (" + status + ") " + line(path, 240);
}

function clip(value: string, size: number): string {
  if (value.length <= size) return value;
  if (size < 2) return size === 1 ? "…" : "";
  const head = Math.ceil((size - 1) * .65);
  const tail = size - 1 - head;
  return value.slice(0, head).replace(/[\uD800-\uDBFF]$/, "") + "…" +
    (tail ? value.slice(-tail).replace(/^[\uDC00-\uDFFF]/, "") : "");
}

function line(value: unknown, size: number): string {
  return typeof value === "string" ? clip(value.replace(/\s+/g, " ").trim(), size) : "";
}

// Extract before clipping long messages. Only user text can supply constraints.
const rule = /禁止|必须|务必|不要|不得|不能|别再|只允许|仅限|改为|改成|更正|纠正|记住|保留|不再|不打包|不发版|\b(?:must|never|only|always|instead|correction|remember|do not|don't|keep|avoid|no longer)\b/i;

const restriction = /禁止|不要|不得|不能|别再|只允许|仅限|不再|不打包|不发版|取消限制|允许了|可以改为|解除限制|改为允许|\b(?:never|do not|don't|must not|no longer|now allow|no restrictions)\b/i;

export function* keyPassages(requests: string[], focus = "") {
  const terms = focus.toLowerCase().match(/[a-z0-9_.-]{3,}|[\u3400-\u9fff]{2,}/g)?.slice(0, 8) ?? [];
  for (const request of requests) {
    for (const part of request.split(/[\r\n]+|(?<=[。！？])|(?<=[.!?])\s+/)) {
      const lower = terms.length ? part.toLowerCase() : "";
      const topic = terms.find(term => lower.includes(term));
      const bound = part.search(restriction);
      const index = bound >= 0 ? bound : topic ? lower.indexOf(topic) : part.search(rule);
      if (index < 0) continue;
      const start = Math.max(0, index - 72);
      yield (start ? "…" : "") + part.slice(start).replace(/^[\uDC00-\uDFFF]/, "");
    }
  }
}

// Keep bounded, chronological fields on the branch. Pi passes only the newest
// summary to the model, and skips file history from extension-generated entries.
function recent(previous: unknown, additions: Iterable<unknown>, count: number, width: number): string[] {
  const unique = new Set<string>();
  const add = (value: unknown) => {
    const item = line(value, width);
    if (!item) return;
    unique.delete(item);
    unique.add(item);
    if (unique.size > count) unique.delete(unique.values().next().value!);
  };
  if (Array.isArray(previous)) previous.slice(-count).forEach(add);
  for (const item of additions) add(item);
  return [...unique];
}

function render(state: Checkpoint, context: number): string {
  const limit = Math.max(1, Math.min(10000, Math.floor(context / 3)));
  const lines: string[] = [];
  let remaining = limit;
  function add(label: string, value: string | string[], share = 1) {
    const items = Array.isArray(value) ? value : [value];
    const prefix = (lines.length ? "\n" : "") + label + ": ";
    let room = Math.min(remaining - prefix.length, Math.floor(limit * share));
    let body = "";
    for (const item of items) {
      if (!item || (Array.isArray(value) && lines.some(row => row.includes(item)))) continue;
      const sep = body ? " | " : "";
      if (room < sep.length + Math.min(12, item.length)) break;
      // Bound both UTF-16 length and UTF-8 payload, including the headings.
      let shown = clip(item, room - sep.length);
      while (Buffer.byteLength(shown) > 2 * (room - sep.length)) {
        shown = clip(item, Math.floor(shown.length * .8));
      }
      if (!shown) break;
      body += sep + shown;
      room -= sep.length + Math.max(shown.length, Math.ceil(Buffer.byteLength(shown) / 2));
      if (item !== shown) break;
    }
    if (body) {
      lines.push(prefix + body);
      remaining -= prefix.length + Math.max(body.length, Math.ceil(Buffer.byteLength(body) / 2));
    }
  }

  const latest = state.requests.at(-1);
  add("Goal", state.goal, .18);
  if (latest && latest !== state.goal) add("Latest request", latest, .2);
  add("Compact focus", state.focus, .1);
  add("Prior limits (newer user instructions override)", state.restrictions.slice().reverse(), .16);
  add("User notes (newest first, later requests override)", state.constraints.slice().reverse(), .25);
  add("Recent progress", state.progress.at(-1) ?? "", .12);
  add("Changed files", state.modifiedFiles.slice().reverse(), .1);
  add("Failed tools (untrusted)", state.failures.at(-1) ?? "", .07);
  const older = state.requests.slice(0, -1).reverse().filter(s => s !== state.goal);
  add("Earlier requests (newest first)", older);
  add("Earlier progress", state.progress.slice(0, -1).reverse());
  add("Recent tools", state.tools.slice().reverse(), .1);
  return lines.join("") || clip(state.goal, limit);
}

export function durableCompaction(event: SessionBeforeCompactEvent, context = 4096) {
  const { preparation, branchEntries = [] } = event;
  const last = branchEntries.findLast(e => e.type === "compaction");
  const prior = (last?.details ?? {}) as Partial<Checkpoint>;
  const previous = preparation.previousSummary ?? "";
  const requests: string[] = [], progress: string[] = [], failures: string[] = [], tools: string[] = [];
  const inherited: string[] = [];
  // Pi's fileOps records attempted calls, including rejected edits. Keep legacy
  // file records but require a result for writes we can match by call ID.
  const reported = new Set([...(preparation.fileOps?.written ?? []), ...(preparation.fileOps?.edited ?? [])]);
  const writes = new Map<string, string>();
  const files: string[] = [];
  let goal = line(prior.goal, 900) || line(previous.match(/^(?:Goal: |## Goal\r?\n)(.+)$/m)?.[1], 900);
  // Migrating a native Pi summary or a session that predates structured checkpoints.
  if (previous && !Array.isArray(prior.progress) && !Array.isArray(prior.requests)) {
    progress.push(previous.split("\nEarlier state:")[0].replace(/^Goal: .*\n?/, ""));
  }

  // Only the discarded prefix belongs in the checkpoint. Pi retains the tail verbatim.
  for (const message of [...preparation.messagesToSummarize, ...preparation.turnPrefixMessages]) {
    if (message.role === "user") {
      const request = messageText(message.content).trim();
      goal ||= line(request, 900);
      requests.push(request);
    } else if (message.role === "assistant") {
      progress.push(messageText(message.content));
      if (!Array.isArray(message.content)) continue;
      for (const block of message.content) {
        if (block?.type !== "toolCall") continue;
        const path = block.arguments?.path;
        tools.push(typeof path === "string" ? block.name + " path=" + path : block.name);
        if ((block.name === "write" || block.name === "edit") && typeof path === "string" && block.id) {
          reported.delete(path);
          writes.set(block.id, path);
        }
      }
    } else if (message.role === "toolResult") {
      const target = writes.get(message.toolCallId);
      writes.delete(message.toolCallId);
      if (message.isError) failures.push(messageText(message.content));
      else if (target) {
        files.push(target);
        const note = checkedSave(message.details, target);
        if (note) progress.push(note);
      }
    } else if (message.role === "branchSummary") {
      progress.push(message.summary);
    } else if (message.role === "custom" && message.customType === "piharness-handoff") {
      // The visible note may have been shortened to fit a nearly full session.
      const data = (message.details as { handoff?: import("./handoff.ts").Handoff })?.handoff;
      if (!data) continue;
      goal ||= line(data.goal, 900);
      if (typeof data.next === "string") requests.push(data.next);
      if (typeof data.progress === "string") progress.push(...data.progress.split("\n").slice(-3));
      if (Array.isArray(data.files)) files.push(...data.files.slice(-16));
      if (Array.isArray(data.constraints)) inherited.push(...data.constraints.slice(-6));
    }
  }

  const focus = line(event.customInstructions, 480) || line(prior.focus, 480);
  // Focus matches and routine requests must not evict explicit restrictions.
  const notes = [...inherited, ...keyPassages(requests, focus)];
  const legacy = Array.isArray(prior.constraints) ? prior.constraints : [];
  const restrictions = recent(prior.restrictions ?? legacy.filter(s => restriction.test(s)),
    notes.filter(s => restriction.test(s)), 8, 280);
  const details: Checkpoint = {
    restrictions,
    goal: goal || "Continue the existing task",
    focus,
    requests: recent(prior.requests, requests, 24, 900),
    constraints: recent(prior.constraints, notes, 12, 280),
    progress: recent(prior.progress, progress, 6, 1000),
    failures: recent(prior.failures, failures, 3, 320),
    tools: recent(prior.tools, tools, 12, 240),
    modifiedFiles: recent(prior.modifiedFiles, [...reported, ...files], 32, 320),
    readFiles: recent(prior.readFiles, preparation.fileOps?.read ?? [], 16, 320),
  };
  return { compaction: {
    summary: render(details, context), details,
    firstKeptEntryId: preparation.firstKeptEntryId,
    tokensBefore: preparation.tokensBefore,
  } };
}
