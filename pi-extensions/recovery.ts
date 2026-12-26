import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";
import { normalizeText, repeatedSegment } from "./repetition.ts";

// Pi has already handled retries, overflow and queued steering at this boundary.
// Never schedule a separate prompt or repeat a tool call on behalf of the model.
export function registerRecovery(pi: ExtensionAPI) {
  let continued = false;
  let direct = false;
  pi.on("message_start", event => {
    if (event.message.role === "user") continued = direct = false;
  });
  pi.on("agent_settled", () => { direct = false; });
  pi.on("agent_before_settle", (event, ctx) => {
    if (continued || ctx.model?.provider !== "piharness" || process.env.PIHARNESS_RECOVERY === "0" ||
        event.outcome !== "completed" || event.continue || ctx.signal?.aborted ||
        ctx.hasPendingMessages() || event.context.pendingMessages.length) return;
    const last = event.context.contextMessages.at(-1);
    if (last?.role !== "assistant" || last.stopReason !== "length" ||
        last.content.some(part => part.type === "toolCall")) return;
    const usage = ctx.getContextUsage();
    if (usage?.tokens != null && usage.tokens + 512 >= usage.contextWindow) return;
    const visible = last.content.filter(c => c.type === "text").map(c => c.text).join(" ");
    const thought = last.content.filter(c => c.type === "thinking").map(c => c.thinking).join(" ");
    if (!(visible + thought).trim()) return;
    const looping = [visible, thought].some(value =>
      repeatedSegment(normalizeText(value.slice(-4000).replace(/[。！？]/g, ". ")), 4) !== null);
    const content = (looping || !visible.trim()
      ? "Output limit reached during repetition or reasoning. Give a short direct answer from the evidence. Do not repeat the reasoning."
      : "Output was cut off. Resume from the missing part, without repeating the preceding text.") +
      " Follow the user's original scope. Never replay a completed action. Clearly identify unfinished work.";
    continued = true;
    direct = true;
    return { continue: true, entries: [...event.entries, {
      type: "custom_message", customType: "piharness-recovery", content, display: false,
    }] };
  });
  return () => direct;
}
