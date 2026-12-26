import path from "node:path";
import { Type } from "@earendil-works/pi-ai";
import { defineTool, type ExtensionAPI, type ExtensionContext } from "@earendil-works/pi-coding-agent";
import { failedCall } from "./tool-loop.ts";

const clean = (text: string) => text.replace(/[\p{Cc}\p{Cf}]/gu, " ").replace(/\s+/g, " ").trim();
const text = (value: string) => ({ content: [{ type: "text" as const, text: value }], details: {} });
const symbols = { pending: "○", in_progress: "▶", completed: "✓" };
type Step = { step: string; status: keyof typeof symbols };

// Keep only the current request in memory. Never save a sidecar, command, argument list or tool output.
export function registerActivity(pi: ExtensionAPI, loopStatus: () => string) {
  const active = new Map<string, { name: string; file?: string }>();
  const reads = new Set<string>(), writes = new Set<string>();
  let plan: Step[] = [];
  let checks = "", context = "";
  let calls = 0, errors = 0;
  let chinese = false;
  const tr = (en: string, zh: string) => chinese ? zh : en;

  function usage(ctx: ExtensionContext) {
    // Pi computes this from the branch. Refresh once per turn, not per streamed chunk.
    const info = ctx.getContextUsage();
    const limit = info?.contextWindow ?? ctx.model?.contextWindow;
    context = limit ? tr("Context ", "上下文 ") + (info?.tokens ?? "…") + "/" + limit : "";
  }

  function summary() {
    const action = [...active.values()].at(-1);
    const current = action ? clean(action.name).slice(0, 36) + (active.size > 1 ? " +" + (active.size - 1) : "") : "";
    return [current, tr("Calls ", "调用 ") + calls, errors && tr("Errors ", "失败 ") + errors,
      tr("Files read ", "读文件 ") + reads.size, tr("Changed ", "已改 ") + writes.size, checks, context]
      .filter(Boolean).join(" · ");
  }

  const steps = () => plan.map(item => symbols[item.status] + " " + item.step);
  function render(ctx: ExtensionContext) {
    if (!ctx.hasUI) return;
    const current = plan.findIndex(item => item.status === "in_progress");
    const pending = current < 0 ? plan.findIndex(item => item.status === "pending") : current;
    const line = !plan.length ? "" : pending < 0 ? tr("Plan complete", "计划已完成")
      : (pending + 1) + "/" + plan.length + "  " + steps()[pending];
    ctx.ui.setWidget?.("piharness-activity", [line, summary()].filter(Boolean));
  }

  function clear(ctx: ExtensionContext) {
    plan = [];
    checks = context = "";
    calls = errors = 0;
    active.clear();
    reads.clear();
    writes.clear();
    if (ctx.hasUI) ctx.ui.setWidget?.("piharness-activity", undefined);
  }

  pi.on("before_agent_start", (event, ctx) => {
    clear(ctx);
    chinese = event.messageType === "user" && /\p{Script=Han}/u.test(event.prompt);
  });
  pi.on("session_shutdown", (_event, ctx) => clear(ctx));
  pi.on("session_tree", (_event, ctx) => clear(ctx));
  pi.on("turn_start", (_event, ctx) => {
    if (ctx.hasUI) usage(ctx);
    if (calls) render(ctx);
  });
  pi.on("tool_execution_start", (event, ctx) => {
    const name = event.toolName;
    const file = ["read", "edit", "write", "document_read"].includes(name) && typeof event.args?.path === "string"
      ? path.resolve(ctx.cwd, event.args.path) : undefined;
    active.set(event.toolCallId, { name, file });
    calls++;
    render(ctx);
  });
  pi.on("tool_execution_end", (event, ctx) => {
    const item = active.get(event.toolCallId);
    active.delete(event.toolCallId);
    if (failedCall({ toolName: event.toolName, isError: event.isError, details: event.result?.details })) errors++;
    else if (item?.file) {
      const changed = item.name === "edit" || item.name === "write";
      (changed ? writes : reads).add(item.file);
      const check = event.result?.details?.piHarnessCheck;
      if (changed || typeof check === "string") checks = typeof check === "string" ? clean(check).slice(0, 40) : "";
    }
    render(ctx);
  });
  pi.on("agent_settled", (_event, ctx) => {
    active.clear();
    if (ctx.hasUI) ctx.ui.setWidget?.("piharness-activity", undefined);
  });
  pi.registerCommand?.("progress", {
    description: "Current plan, activity and checks · 查看当前计划、进度和检查",
    async handler(_args, ctx) {
      usage(ctx);
      const loop = ctx.model?.provider === "piharness" && calls ? loopStatus() : "";
      ctx.ui.notify([summary(), ...steps(), loop].filter(Boolean).join("\n"), "info");
    },
  });

  pi.registerTool(defineTool({
    name: "update_plan", label: "Task plan",
    description: "Show a short plan for complex work. Replace all steps on update. Only one step can be in progress.",
    executionMode: "sequential",
    parameters: Type.Object({
      plan: Type.Array(Type.Object({
        step: Type.String({ minLength: 1, maxLength: 100 }),
        status: Type.Union([Type.Literal("pending"), Type.Literal("in_progress"), Type.Literal("completed")]),
      }), { minItems: 1, maxItems: 6 }),
    }),
    async execute(_id, params, _signal, _update, ctx) {
      const next = params.plan.map(item => ({ ...item, step: clean(item.step) }));
      if (next.some(item => !item.step) || next.filter(item => item.status === "in_progress").length > 1)
        throw new Error("Use nonempty steps and at most one active step.");
      plan = next;
      render(ctx);
      return text("Plan updated. Continue the task.");
    },
  }));

  pi.registerTool(defineTool({
    name: "request_user_input", label: "Ask user",
    description: "Ask one essential question only when local evidence cannot resolve a material choice. Never request secrets.",
    executionMode: "sequential",
    parameters: Type.Object({
      question: Type.String({ minLength: 1, maxLength: 240 }),
      options: Type.Optional(Type.Array(Type.String({ minLength: 1, maxLength: 80 }), { minItems: 2, maxItems: 4 })),
    }),
    async execute(_id, params, signal, _update, ctx) {
      const question = clean(params.question);
      if (!question) throw new Error("Provide one clear question.");
      if (!ctx.hasUI) return text("No interactive UI. Ask in your response if still necessary.");
      const options = params.options?.map(clean);
      const other = tr("Enter another answer…", "输入其他答案…");
      if (options && (options.some(x => !x || x === other) || new Set(options).size !== options.length))
        throw new Error("Provide distinct nonempty choices.");
      let answer = options ? await ctx.ui.select(question, [...options, other], { signal }) : other;
      if (answer === other && !signal?.aborted) answer = await ctx.ui.input(question, undefined, { signal });
      return answer?.trim() && !signal?.aborted ? text(answer.trim())
        : text("No answer. Do not assume consent or repeat this question.");
    },
  }));
}
