import type { ExtensionAPI, AgentBeforeSettleEvent } from "@earendil-works/pi-coding-agent";
import { normalizeText, repeatedSegment } from "./repetition.ts";
import { messageText } from "./compaction.ts";
import { problems, statuses, TaskChecks } from "./verification.ts";

const PASSIVE = new Set(["ls", "find", "read", "grep", "list_sessions", "set_on_exit", "update_plan"]);
function localCheck(tool: string, details: unknown) {
  if (!["write", "edit", "read", "codemode"].includes(tool)) return;
  const status = (details as { piHarnessCheck?: unknown } | undefined)?.piHarnessCheck;
  return typeof status === "string" && statuses.has(status) ? status : undefined;
}

// Only trust structured signals from local checks, never phrases in file contents.
// Fallback for prior sessions or anonymous tools without a file identity.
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
export function registerRecovery(pi: ExtensionAPI, readReview?: () => string | undefined,
    sourceReview?: (answer:string)=>string|undefined) {
  let continued = false;
  let direct = false;
  const task = new TaskChecks();
  pi.on("tool_call", (event, ctx) => {
    if (ctx.model?.provider === "piharness") task.begin(event);
  });
  pi.on("tool_execution_end", event => task.end(event.toolCallId));
  // Only the enclosing codemode result reaches the transcript. Preserve a
  // nested check even if the script prints nothing or throws after saving.
  const checks = new Map<string, string>();
  pi.on("tool_result", (event, ctx) => {
    if (ctx.model?.provider !== "piharness") return;
    const files = task.observe(event, ctx.cwd);
    const parent = event.parentToolCallId;
    if (parent) {
      const check = localCheck(event.toolName, event.details);
      if (check) checks.set(parent, check);
      else if (!PASSIVE.has(event.toolName)) checks.delete(parent);
    } else if (event.toolName === "codemode") {
      const check = files?.find(file => problems.has(file.piHarnessCheck ?? ""))?.piHarnessCheck
        ?? (files ? files.at(-1)?.piHarnessCheck : checks.get(event.toolCallId));
      checks.delete(event.toolCallId);
      if (check || files) return { details: { ...(event.details ?? {}),
        ...(check && { piHarnessCheck: check }), ...(files && { piHarnessFiles: files }) } };
    }
  });
  function reset(prompt = "") {
    continued = direct = false;
    task.reset(prompt);
    checks.clear();
  }
  pi.on("before_agent_start", event => {
    if (event.messageType !== "custom") reset(event.prompt);
  });
  pi.on("message_start", event => {
    if (event.message.role === "user") reset(messageText(event.message.content));
    else if (event.message.role === "custom" && event.message.customType === "shell-jobs-completed")
      task.wake(event.message.details);
  });
  pi.on("session_tree", () => reset());
  pi.on("session_shutdown", () => reset());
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
    const reminder = last.stopReason === "stop"
      ? [task.review(), !task.hasFiles && review(event), readReview?.(), sourceReview?.(messageText(last.content))].filter(Boolean).join(" ") || undefined
      : undefined;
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
  return Object.assign(() => direct, { checks: task });
}
