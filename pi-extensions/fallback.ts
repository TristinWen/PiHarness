import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// Let the model pick an alternative from its existing tools. Never repeat a
// side effect, synthesize a command, or forward local data to another service.
const alternatives = new Map([
  ["semantic_check", ["grep", "read", "unity_index", "find"]],
  ["unity_index", ["grep", "find", "read"]],
  ["repo_map", ["find", "ls", "grep", "read"]],
  ["project_brief", ["ls", "find", "read"]],
  ["codemode", ["read", "grep", "find", "ls"]],
  ["tool_search", ["read", "grep", "find", "ls"]],
  ["browser_check", ["webfetch"]],
  ["webfetch", ["browser_check"]],
]);

export function registerFallback(pi: ExtensionAPI, denied: (name: string) => unknown) {
  const unavailable = new Set<string>();
  const reset = () => unavailable.clear();
  pi.on("before_agent_start", reset);
  pi.on("message_start", event => { if (event.message.role === "user") reset(); });
  pi.on("session_shutdown", reset);

  pi.on("tool_result", event => {
    const name = event.toolName;
    const options = alternatives.get(name);
    if (!options || !pi.getActiveTools) return;
    const info = event.details as { loaded?: string[]; rendering?: string } | undefined;
    const incomplete = (name === "webfetch" && info?.rendering?.includes("possibly incomplete")) ||
      (name === "tool_search" && info?.loaded?.length === 0);
    if (!event.isError && !incomplete) {
      unavailable.delete(name);
      return;
    }
    const error = event.content.filter(c => c.type === "text").map(c => c.text).join(" ");
    if (event.isError && /cancel|abort|blocked|permission|denied|not approved|not allowed|forbidden|credentials|unauthori|read.only|refus|trusted|explicit|only open|workspace|权限|拒绝|取消/i.test(error)) return;
    // Browser fallback is for rendering or missing executables only. A failed
    // HTTP request, credential check or rejected action must stay rejected.
    if (name === "webfetch" && !incomplete) return;
    if (name === "browser_check" && (event.input.click || event.input.fill ||
        !/not installed|not found|missing|unavailable|executable/i.test(error))) return;
    const active = pi.getActiveTools();
    unavailable.add(name);
    const use = options.filter(n => active.includes(n) && !unavailable.has(n) && !denied(n));
    if (!use.length) return;
    const caution = name === "semantic_check" ? " Text matches are candidates, not language-server diagnostics." :
      name === "webfetch" ? " Only open a URL supplied directly by the user." :
      name === "browser_check" ? " Static text only, without clicks or a claim of rendered behavior." :
      name === "codemode" ? " Check partial results before continuing. Never repeat completed writes." : "";
    return { content: [...event.content, { type: "text" as const, text:
      "Use a direct alternative if relevant: " + use.join(", ") + ". Keep the original scope." + caution }] };
  });

  // Only omit the failed capability when at least one safe alternative is
  // already present on this request. Pi keeps the actual tool set unchanged.
  pi.on("before_provider_request", event => {
    if (!unavailable.size) return;
    const body = event.payload as Record<string, unknown>;
    if (!Array.isArray(body.tools) || (body.tool_choice && body.tool_choice !== "auto")) return;
    const name = (t: any) => t.function?.name ?? t.name;
    const usable = new Set(body.tools.map(name).filter(n => !unavailable.has(n)));
    const tools = body.tools.filter(tool => !unavailable.has(name(tool)) ||
      !alternatives.get(name(tool))?.some(alt => usable.has(alt) && !denied(alt)));
    if (tools.length && tools.length < body.tools.length) {
      unavailable.clear();
      return { ...body, tools };
    }
  });
}
