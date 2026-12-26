import { createHash } from "node:crypto";
import type { ContextEvent, TurnEndEvent } from "@earendil-works/pi-coding-agent";

const READ_ONLY = new Set([
  "ls", "read", "grep", "find", "document_read", "knowledge_search", "unity_index", "project_brief", "repo_map", "session_recall", "webfetch", "websearch",
]);
const MAX_PERIOD = 4;

// Project the latest identical large lookup once, without changing Pi's session
// entries, message IDs, images, or the input/result pairs used for compaction.
export function compactLookups(messages: ContextEvent["messages"]) {
  const seen = new Set<string>();
  let projected: typeof messages | undefined;
  for (let i = messages.length - 1; i >= 0; i--) {
    const message = messages[i];
    if (message.role === "user" || message.role === "compactionSummary") break;
    if (message.role !== "toolResult") continue;
    if (!READ_ONLY.has(message.toolName)) break;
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

// This list only classifies observations. It never grants permissions or
// executes a command. Pipelines and compound shell actions remain opaque.
function inspecting(name: string, command: unknown) {
  if (READ_ONLY.has(name)) return true;
  if (typeof command !== "string" || /[;|&<>$`\r\n(){}]/.test(command)) return false;
  if (name === "powershell") return /^\s*(?:Get-(?:Item|Content|ChildItem|Location|Command|FileHash|Process)|Test-Path|Resolve-Path|Select-String|where\.exe)(?:\s|$)/i.test(command);
  return name === "bash" && /^\s*(?:pwd|ls|cat|head|tail|which|wc)(?:\s|$)/.test(command);
}


// Count complete turns, not individual calls. A single parallel batch cannot
// trip the guard. A successful edit or unknown action may change the world.
function fingerprint({ message, toolResults }: TurnEndEvent) {
  if (message.role !== "assistant" || !toolResults.length) return;
  const calls = message.content.filter(part => part.type === "toolCall");
  if (calls.length !== toolResults.length) return;
  const results = new Map(toolResults.map(result => [result.toolCallId, result]));
  const hashes: string[] = [];
  const evidence: string[] = [];
  const tools = new Set<string>();
  let failed = 0;
  for (const call of calls) {
    const result = results.get(call.id);
    if (!result || (!result.isError && !inspecting(call.name, call.arguments.command))) return;
    const args = Object.keys(call.arguments).sort().map(key => [key, call.arguments[key]]);
    tools.add(call.name);
    const hash = createHash("sha256");
    for (const part of result.content) {
      hash.update(part.type).update(part.type === "text" ? part.text : part.data);
    }
    const digest = hash.digest("hex");
    const input = JSON.stringify([call.name, args, result.isError]);
    hashes.push(createHash("sha256").update(input).update(digest).digest("hex"));
    // New query strings and command spellings don't imply new information.
    // A requested page or another source, however, can legitimately look alike.
    const first = result.content[0];
    const empty = !first || (first.type === "text" && /^(?:no (?:results?|matches|files)(?: found)?[.!]?|\(no output\)|未找到匹配项)?$/i.test(first.text.trim()));
    if (result.isError) failed++;
    else if (["read", "document_read"].includes(call.name)) evidence.push(hashes.at(-1)!);
    else if (!empty) evidence.push(digest);
  }
  return { key: hashes.sort().join(""), evidence, tools, allFailed: failed === calls.length };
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

  status() {
    return `Tools / 调用 ${this.calls} · Errors / 失败 ${this.errors} · File edits / 写入 ${this.changes} · Consecutive inspections / 连续检查 ${this.inspected} · No new evidence / 无新增证据 ${this.stale}`;
  }

  limitThinking() {
    return this.inspected >= 6 || this.stale >= 3 || this.repeats > 0;
  }

  reset() {
    this.calls = this.errors = this.changes = 0;
    this.resetEvidence();
  }

  private resetEvidence() {
    this.turns = [];
    this.seen.clear();
    this.lastTools.clear();
    this.stale = this.inspected = this.failures = 0;
    this.repeats = 0;
  }

  observe(event: TurnEndEvent) {
    if (!event.toolResults.length) return;
    for (const result of event.toolResults) {
      this.calls++;
      if (result.isError) this.errors++;
      else if (["write", "edit"].includes(result.toolName)) this.changes++;
    }
    const turn = fingerprint(event);
    if (!turn) return this.resetEvidence();
    this.inspected++;
    this.lastTools = turn.tools;
    this.stale = turn.evidence.some(digest => !this.seen.has(digest)) ? 0 : this.stale + 1;
    this.failures = turn.allFailed ? this.failures + 1 : 0;
    for (const digest of turn.evidence) {
      this.seen.add(digest);
      if (this.seen.size > 128) this.seen.delete(this.seen.values().next().value!);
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

  recover(body: Record<string, unknown>) {
    if (!Array.isArray(body?.messages)) return;
    const checkpoint = this.inspected > 0 && this.inspected % 6 === 0;
    if (!this.repeats && this.stale < 3 && !checkpoint) return;
    const final = this.repeats === 3 || this.stale >= 6;
    const hint = final
      ? "No further progress. Answer now without tools. State what is verified, what remains unfinished and the exact blocker. Do not claim unperformed actions."
      : this.failures >= 3
        ? "Multiple tools failed. Identify the common cause (path, permissions, missing dependency or invalid input). Do not repeat the failing action. Use a supported alternative or report the blocker."
        : this.repeats || this.stale >= 3
          ? "Results are unchanged or empty. Stop repeating searches. Switch method, use the evidence to complete the authorized task, or report what is missing."
          : "Review the evidence collected. Identify the remaining gap, then take the smallest permitted step that resolves it. If complete, answer now.";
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
      if (this.stale >= 3 && Array.isArray(body.tools) && (!body.tool_choice || body.tool_choice === "auto")) {
        const tools = body.tools.filter(t => !this.lastTools.has(t?.function?.name) || !READ_ONLY.has(t?.function?.name));
        if (tools.some(t => READ_ONLY.has(t?.function?.name))) return { ...body, messages, tools };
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
