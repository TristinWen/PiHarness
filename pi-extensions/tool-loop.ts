import { createHash } from "node:crypto";
import type { TurnEndEvent } from "@earendil-works/pi-coding-agent";

const READ_ONLY = new Set([
  "ls", "read", "grep", "find", "document_read", "knowledge_search", "unity_index", "session_recall", "webfetch", "websearch",
]);
const MAX_PERIOD = 4;

// Count complete turns, not individual calls. A single parallel batch cannot
// trip the guard. A successful edit or unknown action may change the world.
function fingerprint({ message, toolResults }: TurnEndEvent) {
  if (message.role !== "assistant" || !toolResults.length) return;
  const calls = message.content.filter(part => part.type === "toolCall");
  if (calls.length !== toolResults.length) return;
  const results = new Map(toolResults.map(result => [result.toolCallId, result]));
  const hashes: string[] = [];
  for (const call of calls) {
    const result = results.get(call.id);
    if (!result || (!result.isError && !READ_ONLY.has(call.name))) return;
    const args = Object.keys(call.arguments).sort().map(key => [key, call.arguments[key]]);
    const hash = createHash("sha256").update(JSON.stringify([call.name, args, result.isError]));
    for (const part of result.content) {
      hash.update(part.type).update(part.type === "text" ? part.text : part.data);
    }
    hashes.push(hash.digest("hex"));
  }
  return hashes.sort().join("");
}

export class ToolLoop {
  private turns: string[] = [];
  private repeats = 0;

  reset() {
    this.turns = [];
    this.repeats = 0;
  }

  observe(event: TurnEndEvent) {
    const turn = fingerprint(event);
    if (!turn) return this.reset();
    this.turns.push(turn);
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
    if (!this.repeats || !Array.isArray(body?.messages)) return;
    const final = this.repeats === 3;
    const hint = final
      ? "Repeated tool calls returned unchanged results. Answer now without tools. State what is verified, what remains unfinished and the blocker. Do not claim unperformed actions."
      : "Tool results are unchanged. Stop repeating searches. Use the evidence to complete the task, try a different approach, or report the blocker.";
    const messages = [...body.messages];
    const first = messages[0];
    if (first?.role === "system" && typeof first.content === "string") {
      messages[0] = { ...first, content: first.content + "\n" + hint };
    } else {
      messages.unshift({ role: "system", content: hint });
    }
    if (!final) return { ...body, messages };
    // Change just this outbound completion. Pi's session tool list stays intact.
    const { tools, tool_choice, parallel_tool_calls, ...rest } = body;
    const template = body.chat_template_kwargs;
    return { ...rest, messages, ...(template && typeof template === "object"
      ? { chat_template_kwargs: { ...template, enable_thinking: false }, thinking_budget_tokens: 0 }
      : {}) };
  }
}
