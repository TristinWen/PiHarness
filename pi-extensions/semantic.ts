import { existsSync, opendirSync, readFileSync, realpathSync, statSync } from "node:fs";
import path from "node:path";
import { Type } from "@earendil-works/pi-ai";
import * as sdk from "@earendil-works/pi-coding-agent";

const queries = {
  definition: "find_symbol",
  references: "find_referencing_symbols",
  diagnostics: "get_diagnostics_for_file",
};
const fallback = "Serena unavailable. Use grep and read for source, project checks for diagnostics. Do not retry this request.";
type Python = (script: string, args: string[], signal?: AbortSignal) => Promise<sdk.McpServerConfig>;

function sourceTree(cwd: string) {
  // Check only the top level. No recursive discovery or language server on launch.
  const dir = opendirSync(cwd);
  try {
    for (let i = 0; i < 256; i++) {
      const item = dir.readSync();
      if (!item) break;
      if (item.isFile() && /^(?:package\.json|Cargo\.toml|pyproject\.toml|go\.mod|pom\.xml|.+\.(?:csproj|slnx?|cs|py|[jt]sx?|java|go|rs|cpp|c|rb|php))$/i.test(item.name)) return true;
      if (item.isDirectory() && /^(src|Assets)$/i.test(item.name)) return true;
    }
    return false;
  } finally {
    dir.closeSync();
  }
}

function configured(cwd: string) {
  // Existing servers (including disabled ones) belong exclusively to /mcp.
  for (const folder of [sdk.getAgentDir(), path.join(cwd, ".pi")]) {
    const file = path.join(folder, "mcp.json");
    if (!existsSync(file)) continue;
    const config = JSON.parse(readFileSync(file, "utf8").replace(/^\uFEFF/, ""));
    for (const [name, server] of Object.entries<any>(config.mcpServers ?? {})) {
      if (/^serena$/i.test(name) || /(?:^|[\\/ ])serena(?:\.exe)?(?: |$)/i.test([server?.command, ...(server?.args ?? [])].join(" "))) return true;
    }
  }
  return false;
}

export function registerSemantic(pi: sdk.ExtensionAPI, root: string, python: Python) {
  const idleSeconds = Number(process.env.PIHARNESS_SERENA_IDLE_SECONDS) || 120;
  let timer: NodeJS.Timeout | undefined;
  let starting: Promise<void> | undefined;
  let registered = false;
  let closed = false;
  const active = new Set<string>();

  function stop() {
    clearTimeout(timer);
    if (registered) pi.unregisterMcpServer("serena");
    registered = false;
  }

  // Use Pi's pending namespace and nested calls, retaining its MCP transport,
  // argument validation, cancellation, permission hooks and tool filters.
  async function connect(cwd: string, signal?: AbortSignal) {
    if (registered) return;
    if (configured(cwd) || pi.getMcpServers().some(server => server.name === "serena")) throw Error(fallback);
    const config = await python("semantic_check.py", ["--session", cwd], signal);
    if (closed || signal?.aborted) throw Error(fallback);
    pi.registerMcpServer("serena", config);
    registered = true;
    try {
      // Pi delivers mcp_servers_change asynchronously after registration.
      await new Promise(resolve => setImmediate(resolve));
      await pi.getPendingNamespaces().find(n => n.namespace.name === "mcp__serena")?.ready;
    } catch (error) {
      stop();
      throw error;
    }
  }

  pi.on("session_shutdown", () => {
    closed = true;
    active.clear();
    stop();
  });
  pi.on("session_start", (_event, ctx) => {
    closed = false;
    if (!ctx.isProjectTrusted?.() || process.env.PIHARNESS_SERENA === "0" ||
        !existsSync(path.join(root, ".local/serena/env/Scripts/serena.exe")) ||
        !pi.getCommands().some(c => c.name === "mcp" && c.sourceInfo.path === "builtin:mcp")) return;
    try {
      if (!sourceTree(ctx.cwd) || configured(ctx.cwd) || pi.getMcpServers().some(s => s.name === "serena")) return;
    } catch { return; } // Inaccessible workspace or ambiguous MCP configuration
    pi.registerTool(sdk.defineTool({
      name: "semantic_check", label: "Serena", exposure: "deferred",
      description: "Find a code symbol definition, cross-file references or file diagnostics in the trusted workspace with Serena. Starts on demand.",
      parameters: Type.Object({
        action: Type.Union([Type.Literal("definition"), Type.Literal("references"), Type.Literal("diagnostics")]),
        path: Type.String({ description: "Existing source file relative to the workspace" }),
        symbol: Type.Optional(Type.String({ description: "Required except for diagnostics, e.g. Wallet/Spend" })),
      }),
      async execute(_id, params, signal, _onUpdate, context) {
        if (closed || !context.isProjectTrusted()) throw Error(fallback);
        const symbol = params.symbol?.trim();
        if (params.action !== "diagnostics" && !symbol) throw Error("Specify the symbol name.");
        const cwd = realpathSync(context.cwd);
        const file = realpathSync(path.resolve(cwd, params.path));
        const relative = path.relative(cwd, file);
        if (path.isAbsolute(relative) || relative.startsWith(".." + path.sep) || !statSync(file).isFile())
          throw Error("Choose a source file inside the workspace.");
        try {
          starting ??= connect(cwd, signal).finally(() => { starting = undefined; });
          await starting;
          const name = "mcp__serena__" + queries[params.action];
          if (closed || !context.tools.some(t => t.name === name)) throw Error(fallback);
          const arg = params.action === "references" ? { name_path: symbol } :
            params.action === "definition" ? { name_path_pattern: symbol } : {};
          const call = await context.executeTool(name, { relative_path: relative.replaceAll("\\", "/"), ...arg });
          if (!call.isError) return call.result;
        } catch (error) {
          if (signal?.aborted) throw error;
        }
        throw Error(fallback);
      },
    }));
  });
  pi.on("tool_execution_start", event => {
    if (event.toolName === "semantic_check" || (registered && event.toolName.startsWith("mcp__serena__"))) {
      active.add(event.toolCallId);
      clearTimeout(timer);
    }
  });
  pi.on("tool_execution_end", event => {
    if (active.delete(event.toolCallId) && !active.size && registered && !closed)
      timer = setTimeout(stop, Math.max(1, Math.min(idleSeconds, 600)) * 1000).unref();
  });
}
