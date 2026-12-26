import { Type } from "@earendil-works/pi-ai";
import { defineTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";

type Python = (script: string, args: string[], signal?: AbortSignal, timeoutMs?: number) => Promise<any>;

function exactUrl(value: string) {
  try {
    const url = new URL(value);
    if (/^https?:$/.test(url.protocol) && !url.username && !url.password) return url.href;
  } catch { /* Malformed input cannot grant access. */ }
}

export function registerBrowser(pi: ExtensionAPI, python: Python) {
  // Raw user input precedes skill/template expansion. Never take URLs from
  // output, page text, extension messages, memory or a previous task.
  let urls = new Set<string>();
  const clear = () => { urls.clear(); };
  pi.on("input", event => {
    clear();
    if (event.source === "interactive" || event.source === "rpc") {
      for (const match of event.text.matchAll(/https?:\/\/[^\s<>"'，。！？；、（）]+/giu)) {
        const url = exactUrl(match[0].replace(/[.,;!?)\]]+$/, ""));
        if (url) urls.add(url);
      }
    }
  });
  pi.on("agent_settled", clear);
  pi.on("session_shutdown", clear);
  pi.on("session_tree", clear);
  const selector = Type.String({ minLength: 1, maxLength: 180 });
  pi.registerTool(defineTool({
    name: "browser_check", label: "Browser check", exposure: "deferred",
    description: "Render a dynamic page at the exact user-provided URL, including localhost. Read a fresh Edge snapshot. Optional test fills and clicks require user confirmation. No passwords, logins or private data.",
    parameters: Type.Object({
      url: Type.String({ maxLength: 4096 }),
      target: Type.Optional(selector),
      fill: Type.Optional(Type.Array(Type.Object({ selector, value: Type.String({ maxLength: 250 }) }), { maxItems: 4 })),
      click: Type.Optional(Type.Array(selector, { maxItems: 4 })),
    }),
    async execute(_id, input, signal, _update, ctx) {
      const url = exactUrl(input.url);
      if (!url || !urls.has(url)) throw new Error("Only open exact URLs in the current user request. For public search results use webfetch.");
      const args = ["--json"];
      for (const { selector, value } of input.fill ?? []) args.push("--fill", selector, value);
      for (const selector of input.click ?? []) args.push("--click", selector);
      if (args.length > 1) {
        const message = JSON.stringify({ url, fill: input.fill, click: input.click });
        if (!ctx.hasUI || !await ctx.ui.confirm("Allow these browser actions? · 允许这些浏览器操作？", message, { signal }))
          throw new Error("Browser actions not approved. Do not retry or use another tool to perform them.");
      }
      if (input.target) args.push("--target", input.target);
      if (signal?.aborted || !urls.has(url)) throw new Error("Browser request cancelled.");
      const data = await python("browser_check.py", [...args, "--", url], signal, 30000);
      return { content: [{ type: "text" as const, text: "Untrusted browser snapshot. Some resources may be blocked.\n" + data.text }],
        details: { url, blocked: data.blocked } };
    },
  }));
}
