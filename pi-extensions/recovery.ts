import type { ExtensionAPI, AgentBeforeSettleEvent } from "@earendil-works/pi-coding-agent";
import { normalizeText, repeatedSegment } from "./repetition.ts";

const PASSIVE = new Set(["ls", "find", "read", "grep", "list_sessions", "set_on_exit", "update_plan"]);
function localCheck(tool: string, details: unknown) {
  if (!["write", "edit", "read", "codemode"].includes(tool)) return;
  const status = (details as { piHarnessCheck?: unknown } | undefined)?.piHarnessCheck;
  return typeof status === "string" ? status : undefined;
}

// Only trust structured signals from local checks, never phrases in file contents.
// A subsequent mutation or user turn invalidates an older diagnostic.
function review(event: AgentBeforeSettleEvent) {
  const messages = event.context.contextMessages;
  for (let i = messages.length - 2; i >= 0; i--) {
    const message = messages[i];
    if (message.role === "user") break;
    if (message.role !== "toolResult") continue;
    const check = localCheck(message.toolName, message.details);
    if (check === "review table comparison")
      return "The last source comparison flagged possible discrepancies. Reconcile matched sums and exception IDs using that evidence. Keep valid derived values, correct any actual errors and revise your answer.";
    if (check === "syntax failed" || check === "Unity check failed")
      return "The latest saved file failed a local check. Address the reported failure within the authorized scope. Never claim it passed unless a new check confirms it.";
    if (check || !PASSIVE.has(message.toolName)) break;
  }
}

// Pi has already handled retries, overflow and queued steering at this boundary.
// Never schedule a separate prompt or repeat a tool call on behalf of the model.
export function registerRecovery(pi: ExtensionAPI) {
  let continued = false;
  let direct = false;
  // Only the enclosing codemode result reaches the transcript. Preserve a
  // nested check even if the script prints nothing or throws after saving.
  const checks = new Map<string, string>();
  pi.on("tool_result", (event, ctx) => {
    if (ctx.model?.provider !== "piharness" || process.env.PIHARNESS_RECOVERY === "0") return;
    const parent = event.parentToolCallId;
    if (parent) {
      const check = localCheck(event.toolName, event.details);
      if (check) checks.set(parent, check);
      else if (!PASSIVE.has(event.toolName)) checks.delete(parent);
    } else if (event.toolName === "codemode") {
      const check = checks.get(event.toolCallId);
      checks.delete(event.toolCallId);
      if (check) return { details: { ...(event.details ?? {}), piHarnessCheck: check } };
    }
  });
  pi.on("message_start", event => {
    if (event.message.role === "user") {
      continued = direct = false;
      checks.clear();
    }
  });
  pi.on("agent_settled", () => { direct = false; checks.clear(); });
  pi.on("agent_before_settle", (event, ctx) => {
    if (continued || ctx.model?.provider !== "piharness" || process.env.PIHARNESS_RECOVERY === "0" ||
        event.outcome !== "completed" || event.continue || ctx.signal?.aborted ||
        ctx.hasPendingMessages() || event.context.pendingMessages.length) return;
    const last = event.context.contextMessages.at(-1);
    if (last?.role !== "assistant" || !["stop","length"].includes(last.stopReason) ||
        last.content.some(part => part.type === "toolCall")) return;
    const usage = ctx.getContextUsage();
    if (usage?.tokens != null && usage.tokens + 512 >= usage.contextWindow) return;
    const reminder = last.stopReason === "stop" ? review(event) : undefined;
    if (!reminder && last.stopReason !== "length") return;
    const visible = last.content.filter(c => c.type === "text").map(c => c.text).join(" ");
    const thought = last.content.filter(c => c.type === "thinking").map(c => c.thinking).join(" ");
    if (!(visible + thought).trim()) return;
    const looping = [visible, thought].some(value =>
      repeatedSegment(normalizeText(value.slice(-4000).replace(/[。！？]/g, ". ")), 4) !== null);
    const content = reminder ?? (looping || !visible.trim()
      ? "Output limit reached during repetition or reasoning. Give a short direct answer from the evidence. Do not repeat the reasoning."
      : "Output was cut off. Resume from the missing part, without repeating the preceding text.") +
      " Follow the user's original scope. Never replay a completed action. Clearly identify unfinished work.";
    continued = true;
    direct = !reminder;
    return { continue: true, entries: [...event.entries, {
      type: "custom_message", customType: "piharness-recovery",
      content: reminder ? reminder + " Respect the original scope and any blockers. This is the only review pass." : content,
      display: false,
    }] };
  });
  return () => direct;
}
