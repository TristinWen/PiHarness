import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// Restrict agent tool calls, not the user's terminal or the host process. An installed
// extension replacing a familiar name (even "read") must not inherit its permission.
const builtins = new Set(["read", "ls", "find", "grep"]);
const local = new Set(["project_brief", "repo_map", "unity_index", "document_read",
  "knowledge_search", "session_recall", "update_plan", "request_user_input"]);

export function registerPlanMode(pi: ExtensionAPI, entry: string) {
  let enabled = false;
  const permitted = () => new Set(pi.getAllTools().filter(({ name, sourceInfo, namespace }) =>
    !namespace && (builtins.has(name) ? sourceInfo.path === "builtin:" + name
      : local.has(name) && sourceInfo.path === entry)).map(tool => tool.name));

  pi.registerCommand?.("plan", {
    description: "Toggle read-only planning · 只读规划  /plan [on|off|status]",
    async handler(args, ctx) {
      const mode = args.trim().toLowerCase();
      if (!["", "on", "off", "status"].includes(mode))
        return ctx.ui.notify("/plan [on|off|status]", "info");
      if (mode !== "status") {
        if (!ctx.isIdle()) return ctx.ui.notify("Wait for the current run · 请等待当前任务结束", "warning");
        enabled = mode === "" ? !enabled : mode === "on";
        ctx.ui.setStatus?.("piharness-plan", enabled ? "只读 · Read only" : undefined);
      }
      ctx.ui.notify(enabled
        ? "只读规划 · Read-only planning · /plan off\n仅限制 Agent 工具，不隔离系统。Agent tools only. No OS sandbox."
        : "只读规划关闭 · Read-only planning off · /plan on", "info");
    },
  });
  pi.on("session_shutdown", (_event, ctx) => {
    enabled = false;
    ctx.ui.setStatus?.("piharness-plan", undefined);
  });
  pi.on("before_agent_start", event => {
    if (enabled) event.systemPromptOptions.promptGuidelines.push(
      "Read-only planning. Inspect local evidence and propose a plan. Do not execute commands, modify files or claim implementation. Only the user can exit via /plan off.");
  });

  // Project the current request, leaving the user's tool selection intact. This reduces
  // invalid model calls. The tool_call check below also covers nested and deferred tools.
  pi.on("before_provider_request", event => {
    if (!enabled) return;
    const body = event.payload as Record<string, unknown>;
    if (!Array.isArray(body?.tools)) return;
    const allowed = permitted();
    const tools = body.tools.filter(tool => allowed.has(tool?.function?.name ?? tool?.name));
    if (tools.length === body.tools.length) return;
    const { tools: _, tool_choice, parallel_tool_calls, ...rest } = body;
    if (!tools.length) return rest;
    return { ...body, tools, tool_choice: typeof tool_choice === "string" ? tool_choice : "auto" };
  });
  return (name: string) => {
    if (enabled && !permitted().has(name))
      return { block: true, reason: "Read-only planning. Use local read tools and report a plan. Only the user can exit with /plan off." };
  };
}
