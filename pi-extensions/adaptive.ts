import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

// A per-request ceiling, not a new Pi thinking level. No model or settings
// changes, classifiers, or follow-up requests just to decide how to reason.
function taskBudget(prompt: string) {
  if (/不(?:要|用)思考|关闭思考|\b(?:no thinking|without reasoning)\b/i.test(prompt)) return 0;
  if (/排查|调试|根因|重构|死锁|竞态|内存泄漏|回归失败|多文件|跨模块|\b(?:debug|diagnose|root cause|refactor|deadlock|race condition|memory leak|multi-file)\b/i.test(prompt)) return 384;
  if (/修复|实现|修改|改写|编写|纠错|核对|对账|\b(?:fix|implement|edit|rewrite|reconcile|patch)\b/i.test(prompt) &&
      !/只读|不要修改|不修改|\b(?:read.only|do not edit)\b/i.test(prompt)) return 128;
  return 0;
}

export function registerAdaptive(pi: ExtensionAPI) {
  let enabled = process.env.PIHARNESS_AUTO_THINKING === "1";
  let cap = 0;
  const disable = () => { enabled = false; cap = 0; };
  pi.on("thinking_level_select", disable);
  pi.on("session_shutdown", disable);
  pi.registerCommand?.("adaptive", {
    description: "Bonsai adaptive reasoning · 自适应推理 /adaptive [on|off|status]",
    async handler(args, ctx) {
      const mode = args.trim().toLowerCase();
      if (!["", "on", "off", "status"].includes(mode)) return ctx.ui.notify("/adaptive [on|off|status]", "info");
      if (mode === "on" && pi.getThinkingLevel() !== "off")
        return ctx.ui.notify("Pi has a manual thinking level · 请先将 Pi 思考档位设为 off", "warning");
      if (mode === "on" || mode === "off") {
        if (!ctx.isIdle()) return ctx.ui.notify("Wait for the current run · 请等待当前任务结束", "warning");
        enabled = mode === "on";
        cap = 0;
      }
      ctx.ui.notify("Bonsai 自适应推理 · Adaptive reasoning " + (enabled ? "on" : "off"), "info");
    },
  });
  return {
    start(prompt = "") { cap = enabled ? taskBudget(prompt) : 0; },
    limit(ctx: ExtensionContext, body: Record<string, unknown>, calls: number) {
      if (!cap || calls > 2 || (calls && cap <= 128) || pi.getThinkingLevel() !== "off") return 0;
      const usage = ctx.getContextUsage?.();
      const remaining = usage?.tokens == null ? Infinity : usage.contextWindow - usage.tokens;
      const max = Number(body.max_tokens ?? body.max_completion_tokens ?? ctx.model?.maxTokens ?? 2048);
      // Keep room for the visible answer even in small windows.
      const limit = Math.min(calls ? 128 : cap, max - 512, remaining - 1024);
      return limit >= 64 ? Math.floor(limit) : 0;
    },
  };
}
