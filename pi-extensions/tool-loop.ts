import { originalCommand } from "./windows.ts";
import { createHash } from "node:crypto";
import type { ContextEvent, ToolResultEvent, TurnEndEvent } from "@earendil-works/pi-coding-agent";

const READ_ONLY = new Set([
  "ls", "read", "grep", "find", "document_read", "knowledge_search", "unity_index", "project_brief", "repo_map", "session_recall", "webfetch", "websearch", "semantic_check", "tool_search",
]);
const MAX_PERIOD = 4;

// Keep one full copy per uninterrupted read-only segment, without changing Pi's session
// entries, message IDs, images, or the input/result pairs used for compaction.
export function compactLookups(messages: ContextEvent["messages"]) {
  const history = process.env.PIHARNESS_COMPACT_HISTORY !== "0";
  const seen = new Set<string>();
  let projected: typeof messages | undefined;
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (message.role === "compactionSummary") break;
    if (message.role === "assistant") continue;
    if (message.role !== "toolResult" || !READ_ONLY.has(message.toolName)) {
      // Never match across a user turn, mutation, shell job or custom event.
      if (!history) break;
      seen.clear();
      continue;
    }
    if (message.isError || message.content.length !== 1) continue;
    const part = message.content[0];
    if (part.type !== "text" || part.text.length < 1024) continue;
    const key = message.toolName + "\0" + part.text;
    if (!seen.has(key)) {
      seen.add(key);
      continue;
    }
    projected ??= [...messages];
    projected[i] = { ...message, content: [{
      type: "text", text: "Identical output appears in a later " + message.toolName + " result below.",
    }] };
  }
  if (projected) return { messages: projected };
}

// This only classifies observations, never permissions. All pipeline stages
// and statements must be simple lookups. Leave scripts and redirects opaque.
function inspecting(name: string, command: unknown) {
  command = originalCommand(command);
  if (READ_ONLY.has(name)) return true;
  if (!["powershell", "bash", "exec_command"].includes(name) ||
      typeof command !== "string" || /[&<>$`#(){}]/.test(command)) return false;
  const stages = command.trim().split(/[;|\r\n]+/).map(stage => stage.trim());
  return stages.every(stage =>
    (name !== "bash" && /^(?:Get-(?:Item|Content|ChildItem|Location|Command|FileHash|Process)|Test-Path|Resolve-Path|Select-(?:String|Object)|Sort-Object|Measure-Object|Format-(?:List|Table)|Out-String|where\.exe)(?:\s|$)/i.test(stage)) ||
    (name !== "powershell" && /^(?:pwd|ls|cat|head|tail|which|wc)(?:\s|$)/.test(stage)));
}

type Job = {
  running?: boolean; status?: string; output?: string; output_bytes_total?: number;
  session_id?: number; exit_code?: number; signal?: string; failure_message?: string;
  wake_armed?: boolean; found?: boolean; killed?: boolean; output_replayed?: boolean; sessions?: Job[];
};
type Result = Pick<ToolResultEvent, "toolName" | "isError" | "content"> & { details?: unknown };

// Match just a standalone catalog query (optionally printed or returned).
// Scripts doing calculations or working with stored data also have no child
// calls, so an empty codemode call list alone does not indicate a stall.
function catalogQuery(code: unknown) {
  if (typeof code !== "string" || code.length > 2048) return false;
  const expression = code.trim().replace(/^\/\/ @options:[^\n]*\n/, "").trim()
    .replace(/^(?:(?:const|let|var)\s+\w+\s*=\s*|return\s+|(?:text|console\.log)\(\s*)/, "")
    .replace(/(?:[;\n]\s*(?:(?:text|console\.log)\(\s*\w+\s*\)|return\s+\w+))?;?$/, "");
  return /^(?:await\s+)?(?:(?:api|searchTools|describeTool|describeNamespace)\s*\([^();]*\)|ALL_TOOLS)\s*\)?$/.test(expression);
}

// pi-shell-jobs can return a successful tool invocation with a failed process.
export function failedCall({ toolName, isError, details }: Omit<Result, "content">) {
  if (isError) return true;
  const job = details as Job | undefined;
  if (toolName === "exec_command" || toolName === "write_stdin")
    return !!job?.failure_message || !!job?.signal || (job?.exit_code != null && job.exit_code !== 0);
  return (toolName === "kill_session" || toolName === "set_on_exit") &&
    (job?.found === false || job?.killed === false || job?.status === "too_late");
}

// Small overlapping searches often return the same evidence in different
// orders. Keep bounded hashes of the actual rows, not queries or file contents.
// For long or non-text results retain the conservative full-result identity.
function evidenceRows(name: string, input: Record<string, unknown>, text: string | undefined) {
  if (!text || text.length > 8192) return;
  if (!["ls", "find", "grep", "read", "document_read", "repo_map", "project_brief", "unity_index"].includes(name)) return;
  const page = name === "read" || name === "document_read";
  const scope = JSON.stringify([String(input.path ?? ".").replaceAll("\\", "/").replace(/^\.\//, "") || ".",
    ...(page ? [input.offset ?? (name === "read" ? 1 : 0), input.startPage, input.endPage] : [])]);
  const lines = text.split(/\r?\n/).filter(row => (page || row.trim()) &&
    !(name === "document_read" && row.startsWith("[cache=")));
  if (!lines.length || lines.length > 40) return;
  // Preserve positions and whitespace for source code and paginated reads.
  return (page ? [lines.join("\n")] : lines).map(row =>
    createHash("sha256").update(scope).update("\0").update(row).digest("hex"));
}

// Its chunk ids, clocks, log paths and supervision timers change on every poll.
function observation(name: string, input: Record<string, unknown>, result: Result) {
  const job = result.details as Job | undefined;
  const failed = failedCall(result);
  let output: string | undefined;
  let poll = false;
  if (name === "exec_command" || name === "write_stdin") {
    output = job?.output;
    if (!failed && name === "write_stdin") {
      // Input, completion and attached waits all legitimately affect progress.
      if (input.chars || input.chars_b64 || input.end_stdin) return;
      if (job?.running && input.yield_time_ms === 0) {
        poll = true;
        output = JSON.stringify([job.output_bytes_total, output]);
      } else if (!job?.output_replayed) return;
    } else if (!failed && (job?.running || !inspecting(name, input.cmd))) return;
  } else if (name === "list_sessions" && Array.isArray(job?.sessions)) {
    poll = job.sessions.length > 0;
    output = JSON.stringify(job.sessions.map(s => [s.session_id, s.running, s.exit_code, s.signal, s.wake_armed, s.output_bytes_total]));
  } else if (name === "kill_session" || name === "set_on_exit") {
    if (!failed && (name === "kill_session" || !job?.status?.startsWith("already_"))) return;
    output = JSON.stringify([job?.found, job?.status, job?.wake_armed]);
  } else if (!failed && name === "update_plan") {
    // The acknowledgement is constant even when a step actually advances.
    output = JSON.stringify(input.plan);
  } else if (!failed && name !== "codemode" && !inspecting(name, input.command)) return;

  const hash = createHash("sha256");
  let empty = true;
  for (const part of output == null ? result.content : [{ type: "text" as const, text: output }]) {
    let value = part.type === "text" ? part.text : part.data;
    if (name === "codemode") value = value.replace(/^Script (?:completed|failed)\nWall time [\d.]+ seconds\nOutput:\n/, "");
    hash.update(part.type).update(value);
    if (!/^(?:no (?:results?|matches|files)(?: found)?[.!]?|\(no output\)|未找到匹配项)?$/i.test(value.trim())) empty = false;
  }
  const digest = hash.digest("hex");
  const args = Object.keys(input).sort().map(key => [key, input[key]]);
  const key = createHash("sha256").update(JSON.stringify([name, args, failed])).update(digest).digest("hex");
  // A requested page or another source can legitimately have the same content.
  const text = result.content.length === 1 && result.content[0].type === "text" ? result.content[0].text : undefined;
  const plan = name === "update_plan" && !failed && Array.isArray(input.plan) ? input.plan : undefined;
  const completed = plan?.filter(s => s?.status === "completed").length;
  const evidence = failed || empty || plan ? [] : evidenceRows(name, input, text) ??
    [["read", "document_read"].includes(name) ? key : digest];
  return { name, key, evidence, failed, poll, completed };
}

// Count complete turns, not individual calls. A single parallel batch cannot
// trip the guard. A successful edit or unknown action may change the world.
function fingerprint({ message, toolResults }: TurnEndEvent, nested: Map<string, ReturnType<typeof observation>>) {
  if (message.role !== "assistant" || !toolResults.length) return;
  const calls = message.content.filter(part => part.type === "toolCall");
  if (calls.length !== toolResults.length) return;
  const results = new Map(toolResults.map(result => [result.toolCallId, result]));
  const samples = [];
  let catalogOnly = true;
  for (const call of calls) {
    const result = results.get(call.id);
    if (!result) return;
    if (call.name === "codemode") {
      // Pi exposes only the enclosing script at turn_end. Match its rows to
      // the nested hooks, never parse truncated argument previews or JS.
      const rows = (result.details as { calls?: { id: string }[] } | undefined)?.calls;
      catalogOnly &&= Array.isArray(rows) && !rows.length && catalogQuery(call.arguments.code);
      if (Array.isArray(rows) && rows.length) {
        let shell = false;
        for (const row of rows) {
          const child = nested.get(row.id);
          if (!child) return;
          samples.push(child);
          shell ||= !READ_ONLY.has(child.name);
        }
        // Shell receipts include timestamps, paths and random session ids.
        // Other scripts may derive new data from the same set of reads.
        if (shell) continue;
      }
      if (!result.isError && !Array.isArray(rows)) return;
    } else catalogOnly = false;
    const sample = observation(call.name, call.arguments, result);
    if (!sample) return;
    samples.push(sample);
  }
  return { catalogOnly, key: samples.map(s => s.key).sort().join(""), evidence: catalogOnly ? [] : samples.flatMap(s => s.evidence),
    completed: Math.max(-1, ...samples.map(s => s.completed ?? -1)),
    tools: new Set(samples.map(s => s.name)), allFailed: samples.every(s => s.failed), polling: samples.some(s => s.poll) };
}

export class ToolLoop {
  private turns: string[] = [];
  private repeats = 0;
  private seen = new Set<string>();
  private stale = 0;
  private failures = 0;
  private inspected = 0;
  private lastTools = new Set<string>();
  private calls = 0;
  private errors = 0;
  private changes = 0;
  private polling = false;
  private catalogTurns = 0;
  private completed = -1;
  private stalledTools = new Set<string>();
  private nestedCalls = new Map<string, ReturnType<typeof observation>>();

  nested(event: ToolResultEvent) {
    const sample = observation(event.toolName, event.input, event);
    this.nestedCalls.set(event.toolCallId, sample);
    this.count(event);
  }

  private count(result: Result) {
    this.calls++;
    if (failedCall(result)) this.errors++;
    else if (["write", "edit"].includes(result.toolName)) this.changes++;
  }

  status() {
    return `Tools / 调用 ${this.calls} · Errors / 失败 ${this.errors} · File edits / 写入 ${this.changes} · Consecutive inspections / 连续检查 ${this.inspected} · No new evidence / 无新增证据 ${this.stale}`;
  }

  limitThinking() {
    return this.inspected >= 6 || this.stale >= 3 || this.catalogTurns >= 3 || this.repeats > 0;
  }

  reset() {
    this.calls = this.errors = this.changes = 0;
    this.completed = -1;
    this.resetEvidence();
  }

  private resetEvidence() {
    this.turns = [];
    this.nestedCalls.clear();
    this.polling = false;
    this.catalogTurns = 0;
    this.seen.clear();
    this.stalledTools.clear();
    this.lastTools.clear();
    this.stale = this.inspected = this.failures = 0;
    this.repeats = 0;
  }

  observe(event: TurnEndEvent) {
    if (!event.toolResults.length) return this.nestedCalls.clear();
    const turn = fingerprint(event, this.nestedCalls);
    this.nestedCalls.clear();
    for (const result of event.toolResults) this.count(result);
    if (!turn) return this.resetEvidence();
    this.polling = turn.polling;
    this.catalogTurns = turn.catalogOnly ? this.catalogTurns + 1 : 0;
    this.inspected++;
    this.lastTools = turn.tools;
    const advanced = turn.completed > this.completed || turn.evidence.some(digest => !this.seen.has(digest));
    this.completed = Math.max(this.completed, turn.completed);
    if (advanced) this.stalledTools.clear();
    else for (const name of turn.tools) this.stalledTools.add(name);
    this.stale = advanced ? 0 : this.stale + 1;
    this.failures = turn.allFailed ? this.failures + 1 : 0;
    for (const digest of turn.evidence) {
      this.seen.add(digest);
      if (this.seen.size > 512) this.seen.delete(this.seen.values().next().value!);
    }
    this.turns.push(turn.key);
    if (this.turns.length > 3 * MAX_PERIOD) this.turns.shift();
    this.repeats = 0;
    for (let period = 1; period <= MAX_PERIOD; period++) {
      const recent = this.turns.slice(-period);
      const matches = (n: number) => this.turns.length >= n * period &&
        recent.every((value, i) => value === this.turns.at(i - n * period));
      if (!matches(2)) continue;
      this.repeats = matches(3) ? 3 : 2;
      break;
    }
  }

  private guidance(final: boolean, browsing: boolean) {
    if (final) return "No further progress. Answer now without tools. State what is verified, what remains unfinished and the exact blocker. Do not claim unperformed actions.";
    if (browsing) return "Only tool descriptions were retrieved. Stop searching APIs. Use an available file tool directly with workspace-relative paths (read, ls, find or grep). If only codemode is available, call tools.read or the relevant tool inside it.";
    if (this.polling) return "Session status is unchanged. Collect required output with an empty write_stdin using a positive yield_time_ms. Avoid immediate polls or restarting jobs. A running process is unfinished.";
    if (this.failures >= 3) return "Multiple tools failed. Identify the common cause (path, permissions, missing dependency or invalid input). Do not repeat the failing action. Use a supported alternative or report the blocker.";
    if (this.repeats && this.lastTools.has("update_plan")) return "The plan is unchanged. Work on the next authorized step or report what blocks it. Update the plan only when progress changes.";
    if (this.stale >= 3 && this.stalledTools.size > 1)
      return "Switching tools has left the evidence unchanged. Use the verified facts for the next unfinished step. If blocked, state the specific missing fact. Do not rescan the same files or rewrite the plan.";
    if (this.repeats || this.stale >= 3) return "Results are unchanged or empty. Stop repeating searches. Switch method, use the evidence to complete the authorized task, or report what is missing.";
    return "Review the evidence collected. Identify the remaining gap, then take the smallest permitted step that resolves it. If complete, answer now.";
  }

  recover(body: Record<string, unknown>) {
    if (!Array.isArray(body?.messages)) return;
    const checkpoint = this.inspected > 0 && this.inspected % 6 === 0;
    const browsing = this.catalogTurns >= 3;
    if (!browsing && !this.repeats && this.stale < 3 && !checkpoint) return;
    const final = this.catalogTurns ? this.catalogTurns >= 6 : (!this.polling && this.repeats === 3) || this.stale >= 6;
    const hint = this.guidance(final, browsing);
    const checkpointText = `
Task progress: ${this.calls} calls, ${this.errors} errors, ${this.changes} successful write/edit calls, ${this.stale} turns without new evidence. ` + hint;
    const messages = [...body.messages];
    const first = messages[0];
    if (first?.role === "system" && typeof first.content === "string") {
      messages[0] = { ...first, content: first.content + checkpointText };
    } else {
      messages.unshift({ role: "system", content: checkpointText });
    }
    if (!final) {
      // For one request, drop a stalled lookup only if another read tool
      // remains. Never turn an inspection into a forced write or shell call.
      if ((browsing || this.stale >= 3) && Array.isArray(body.tools) && (!body.tool_choice || body.tool_choice === "auto")) {
        const tools = body.tools.filter(t => browsing ? t?.function?.name !== "codemode"
          : !this.lastTools.has(t?.function?.name) || !READ_ONLY.has(t?.function?.name));
        if (tools.some(t => browsing ? ["read", "ls", "grep", "find"].includes(t?.function?.name)
          : READ_ONLY.has(t?.function?.name))) return { ...body, messages, tools };
      }
      return { ...body, messages };
    }
    // Change just this outbound completion. Pi's session tool list stays intact.
    const { tools, tool_choice, parallel_tool_calls, ...rest } = body;
    if (messages.at(-1)?.role === "tool") {
      messages.push({ role: "user", content: "End of available evidence. Answer in plain language. Do not emit tool markup or claim an unverified result." });
    }
    const template = body.chat_template_kwargs;
    return { ...rest, messages, ...(template && typeof template === "object"
      ? { chat_template_kwargs: { ...template, enable_thinking: false }, thinking_budget_tokens: 0 }
      : {}) };
  }
}
