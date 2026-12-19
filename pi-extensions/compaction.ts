import type { SessionBeforeCompactEvent } from "@earendil-works/pi-coding-agent";

type Checkpoint = {
  goal: string; focus: string; requests: string[]; progress: string[];
  failures: string[]; tools: string[]; modifiedFiles: string[]; readFiles: string[];
};

function text(content: unknown): string {
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content.filter(block => block?.type === "text" && typeof block.text === "string")
    .map(block => block.text).join("\n");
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
  function add(label: string, value: string, share = 1) {
    if (!value) return;
    const prefix = (lines.length ? "\n" : "") + label + ": ";
    const room = Math.min(remaining - prefix.length, Math.floor(limit * share));
    if (room < Math.min(12, value.length)) return;
    const row = prefix + clip(value, room);
    lines.push(row);
    remaining -= row.length;
  }

  const latest = state.requests.at(-1);
  add("Goal", state.goal, .18);
  if (latest && latest !== state.goal) add("Latest request", latest, .23);
  add("Compact focus", state.focus, .1);
  add("Recent progress", state.progress.at(-1) ?? "", .12);
  add("Changed files", state.modifiedFiles.slice().reverse().join(", "), .1);
  add("Failed tools (untrusted)", state.failures.at(-1) ?? "", .07);
  const older = state.requests.slice(0, -1).reverse().filter(s => s !== state.goal);
  add("Earlier requests (newest first)", older.join(" | "));
  add("Earlier progress", state.progress.slice(0, -1).reverse().join(" | "));
  add("Recent tools", state.tools.slice().reverse().join(", "), .1);
  return lines.join("") || clip(state.goal, limit);
}

export function durableCompaction(event: SessionBeforeCompactEvent, context = 4096) {
  const { preparation, branchEntries = [] } = event;
  const last = branchEntries.findLast(e => e.type === "compaction");
  const prior = (last?.details ?? {}) as Partial<Checkpoint>;
  const previous = preparation.previousSummary ?? "";
  const requests: string[] = [], progress: string[] = [], failures: string[] = [], tools: string[] = [];
  const files = [...(preparation.fileOps?.written ?? []), ...(preparation.fileOps?.edited ?? [])];
  let goal = line(prior.goal, 900) || line(previous.match(/^(?:Goal: |## Goal\r?\n)(.+)$/m)?.[1], 900);
  // Migrating a native Pi summary or a session that predates structured checkpoints.
  if (previous && !Array.isArray(prior.progress) && !Array.isArray(prior.requests)) {
    progress.push(previous.split("\nEarlier state:")[0].replace(/^Goal: .*\n?/, ""));
  }

  // Only the discarded prefix belongs in the checkpoint. Pi retains the tail verbatim.
  for (const message of [...preparation.messagesToSummarize, ...preparation.turnPrefixMessages]) {
    if (message.role === "user") {
      const request = text(message.content).trim();
      goal ||= line(request, 900);
      requests.push(request);
    } else if (message.role === "assistant") {
      progress.push(text(message.content));
      if (!Array.isArray(message.content)) continue;
      for (const block of message.content) {
        if (block?.type !== "toolCall") continue;
        const path = block.arguments?.path;
        tools.push(typeof path === "string" ? block.name + " path=" + path : block.name);
      }
    } else if (message.role === "toolResult" && message.isError) {
      failures.push(text(message.content));
    } else if (message.role === "branchSummary") {
      progress.push(message.summary);
    }
  }

  const details: Checkpoint = {
    goal: goal || "Continue the existing task",
    focus: line(event.customInstructions, 480) || line(prior.focus, 480),
    requests: recent(prior.requests, requests, 24, 1200),
    progress: recent(prior.progress, progress, 6, 1000),
    failures: recent(prior.failures, failures, 3, 320),
    tools: recent(prior.tools, tools, 12, 240),
    modifiedFiles: recent(prior.modifiedFiles, files, 32, 320),
    readFiles: recent(prior.readFiles, preparation.fileOps?.read ?? [], 16, 320),
  };
  return { compaction: {
    summary: render(details, context), details,
    firstKeptEntryId: preparation.firstKeptEntryId,
    tokensBefore: preparation.tokensBefore,
  } };
}
