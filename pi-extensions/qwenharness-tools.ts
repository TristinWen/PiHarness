import { spawn } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { Type } from "@earendil-works/pi-ai";
import { defineTool, type ExtensionAPI } from "@earendil-works/pi-coding-agent";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

function python(script: string, args: string[], signal?: AbortSignal, timeoutMs = 30000): Promise<any> {
  return new Promise((resolve, reject) => {
    const child = spawn("py.exe", ["-3.11", path.join(ROOT, "scripts", script), ...args], {
      cwd: ROOT, windowsHide: true, stdio: ["ignore", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    const timer = setTimeout(() => child.kill(), timeoutMs);
    const abort = () => child.kill();
    signal?.addEventListener("abort", abort, { once: true });
    child.stdout.on("data", chunk => { stdout += chunk.toString("utf8"); });
    child.stderr.on("data", chunk => { stderr += chunk.toString("utf8"); });
    child.on("error", reject);
    child.on("close", code => {
      clearTimeout(timer);
      signal?.removeEventListener("abort", abort);
      if (code !== 0) return reject(new Error(stderr.trim() || stdout.trim() || `${script} exited with ${code}`));
      try { resolve(JSON.parse(stdout)); }
      catch { reject(new Error(`${script} returned invalid JSON: ${stdout.slice(-1000)}`)); }
    });
  });
}

const websearch = defineTool({
  name: "websearch", label: "Web Search",
  description: "Free DuckDuckGo web search. Returns at most five short results. Use only for current/external facts, then webfetch the most relevant page.",
  parameters: Type.Object({
    query: Type.String({ description: "Focused search query" }),
    numResults: Type.Optional(Type.Integer({ minimum: 1, maximum: 5, default: 3 })),
    region: Type.Optional(Type.String({ default: "wt-wt" })),
  }),
  async execute(_id, params, signal) {
    const data = await python("web_search.py", ["--max-results", String(params.numResults ?? 3), "--region", params.region ?? "wt-wt", params.query], signal);
    const text = data.results?.length ? data.results.map((item: any, i: number) =>
      `[${i + 1}] ${item.title}\nURL: ${item.url}${item.published ? `\nPublished: ${item.published}` : ""}\n${item.snippet}`
    ).join("\n\n") : `No results found for: ${params.query}`;
    return { content: [{ type: "text" as const, text }], details: { count: data.results?.length ?? 0 } };
  },
});

const webfetch = defineTool({
  name: "webfetch", label: "Web Fetch",
  description: "Fetch one public URL and extract bounded readable text. Search first; do not fetch many pages or use this for local files.",
  parameters: Type.Object({
    url: Type.String({ description: "HTTP or HTTPS URL" }),
    maxChars: Type.Optional(Type.Integer({ minimum: 1000, maximum: 50000, default: 16000 })),
  }),
  async execute(_id, params, signal) {
    const data = await python("web_fetch.py", ["--max-chars", String(params.maxChars ?? 16000), params.url], signal);
    return { content: [{ type: "text" as const, text: `[${data.contentType}; truncated=${data.truncated}; ${data.url}]\n${data.text}` }], details: data };
  },
});

const documentRead = defineTool({
  name: "document_read", label: "Document Read",
  description: "Extract a local PDF/text document into a persistent hash cache. Repeated calls reuse cached UTF-8 text; use bounded maxChars and never restart a large document after compaction.",
  parameters: Type.Object({
    path: Type.String({ description: "Absolute local path" }),
    maxChars: Type.Optional(Type.Integer({ minimum: 1000, maximum: 100000, default: 30000 })),
  }),
  async execute(_id, params, signal) {
    const data = await python("extract_content.py", ["--max-chars", String(params.maxChars ?? 30000), params.path], signal, 120000);
    const ocr = data.needsVisionOcr ? `\nLow text density. Inspect cached page images one at a time and persist findings: ${data.renderedPages.join(", ")}` : "";
    return { content: [{ type: "text" as const, text: `[cache=${data.cache}; hit=${data.cacheHit}; truncated=${data.truncated}]${ocr}\n${data.text}` }], details: { cache: data.cache, pages: data.renderedPages } };
  },
});

export default function (pi: ExtensionAPI) {
  pi.registerTool(websearch);
  pi.registerTool(webfetch);
  pi.registerTool(documentRead);

  let lastFailed = "";
  let consecutiveFailures = 0;
  const signature = (toolName: string, input: Record<string, unknown>) =>
    `${toolName}:${JSON.stringify(input)}`.replace(/\s+/g, " ").trim();

  pi.on("tool_call", event => {
    if (event.toolName !== "bash" && event.toolName !== "powershell") return;
    const current = signature(event.toolName, event.input);
    if (current === lastFailed && consecutiveFailures >= 2) {
      return {
        block: true,
        reason: "The identical command already failed twice. Do not execute it again: inspect the errors, change the hypothesis/tool/parameters, or report the concrete blocker.",
      };
    }
  });

  pi.on("tool_result", event => {
    if (event.toolName !== "bash" && event.toolName !== "powershell") return;
    const current = signature(event.toolName, event.input);
    if (event.isError) {
      consecutiveFailures = current === lastFailed ? consecutiveFailures + 1 : 1;
      lastFailed = current;
    } else {
      lastFailed = "";
      consecutiveFailures = 0;
    }
  });
}
