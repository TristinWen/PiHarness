import { spawn } from "node:child_process"
import { tool } from "@opencode-ai/plugin"
import path from "node:path"
import { fileURLToPath } from "node:url"

const HARNESS_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..")

const repeatedShellCalls = new Map()

function guardRepeatedShellCall(input, output) {
  if (input.tool !== "bash") return
  const command = String(output.args?.command ?? "").trim().replace(/\s+/g, " ")
  if (!command) return
  const key = input.sessionID ?? "unknown"
  const previous = repeatedShellCalls.get(key)
  const repeats = previous?.command === command ? previous.repeats + 1 : 1
  repeatedShellCalls.set(key, { command, repeats })
  if (repeats >= 3) {
    throw new Error("Repeated shell command blocked after two identical executions. Inspect the prior output, change the command or hypothesis, or pause the Goal with the concrete blocker.")
  }
}

function runPythonTask(root, workspace, task) {
  return new Promise((resolve, reject) => {
    const script = path.join(root, "scripts", "opencode_task.py")
    const child = spawn("py.exe", ["-3.11", script, "--json", "--workspace", workspace, task], {
      cwd: root,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    })
    let stdout = ""
    let stderr = ""
    child.stdout.on("data", chunk => { stdout += chunk.toString("utf8").slice(-12000) })
    child.stderr.on("data", chunk => { stderr += chunk.toString("utf8").slice(-4000) })
    child.on("error", reject)
    child.on("close", code => {
      if (code !== 0) {
        reject(new Error(stderr.trim() || `isolated OpenCode exited with code ${code}`))
        return
      }
      try {
        const result = JSON.parse(stdout.trim().split(/\r?\n/).at(-1))
        resolve(`[isolated task ${result.sessionId}; temporary OpenCode session deleted; ${result.elapsedMs} ms]\n${result.result}`)
      } catch {
        reject(new Error(`isolated OpenCode returned invalid JSON: ${stdout.slice(-1000)}`))
      }
    })
  })
}

function runWebSearch(root, query, maxResults, region, signal) {
  return new Promise((resolve, reject) => {
    const script = path.join(root, "scripts", "web_search.py")
    const child = spawn("py.exe", ["-3.11", script, "--max-results", String(maxResults), "--region", region, query], {
      cwd: root,
      windowsHide: true,
      stdio: ["ignore", "pipe", "pipe"],
    })
    let stdout = ""
    let stderr = ""
    const timer = setTimeout(() => child.kill(), 30000)
    const abort = () => child.kill()
    signal?.addEventListener("abort", abort, { once: true })
    child.stdout.on("data", chunk => { stdout += chunk.toString("utf8") })
    child.stderr.on("data", chunk => { stderr += chunk.toString("utf8") })
    child.on("error", reject)
    child.on("close", code => {
      clearTimeout(timer)
      signal?.removeEventListener("abort", abort)
      if (code !== 0) {
        reject(new Error(stderr.trim() || `web search exited with code ${code}`))
        return
      }
      try {
        const data = JSON.parse(stdout)
        if (!data.results.length) {
          resolve(`No results found for: ${data.query}`)
          return
        }
        resolve(data.results.map((item, index) => {
          const published = item.published ? `\nPublished: ${item.published}` : ""
          return `[${index + 1}] ${item.title}\nURL: ${item.url}${published}\n${item.snippet}`
        }).join("\n\n"))
      } catch {
        reject(new Error(`web search returned invalid JSON: ${stdout.slice(-1000)}`))
      }
    })
  })
}

function extractContent(sourcePath, maxChars, signal) {
  return new Promise((resolve, reject) => {
    const script = path.join(HARNESS_ROOT, "scripts", "extract_content.py")
    const child = spawn("py.exe", ["-3.11", script, "--max-chars", String(maxChars), sourcePath], {
      cwd: HARNESS_ROOT, windowsHide: true, stdio: ["ignore", "pipe", "pipe"],
    })
    let stdout = ""
    let stderr = ""
    const abort = () => child.kill()
    signal?.addEventListener("abort", abort, { once: true })
    child.stdout.on("data", chunk => { stdout += chunk.toString("utf8") })
    child.stderr.on("data", chunk => { stderr += chunk.toString("utf8") })
    child.on("error", reject)
    child.on("close", code => {
      signal?.removeEventListener("abort", abort)
      if (code !== 0) return reject(new Error(stderr.trim() || `content extraction exited with code ${code}`))
      try {
        const data = JSON.parse(stdout)
        const fallback = data.needsVisionOcr
          ? `\nLow text density: inspect these rendered pages one at a time with vision/OCR, persist each page's findings, and never reload completed pages: ${data.renderedPages.join(", ")}`
          : ""
        resolve(`[content cache=${data.cache}; hit=${data.cacheHit}; truncated=${data.truncated}]${fallback}\n${data.text}`)
      } catch (error) {
        reject(new Error(`content extraction returned invalid JSON: ${error.message}`))
      }
    })
  })
}

export const QwenHarnessPlugin = async () => ({
  "tool.execute.before": async (input, output) => {
    guardRepeatedShellCall(input, output)
  },
  "chat.params": async (_input, output) => {
    output.options.chat_template_kwargs = { enable_thinking: false }
    output.maxOutputTokens = Math.min(output.maxOutputTokens ?? 4096, 4096)
  },
  tool: {
    document_read: tool({
      description: "Extract text from a local document into a persistent hash-addressed UTF-8 cache. Use this instead of read for PDFs or other large/binary documents; repeated calls reuse the cache across compaction. Missing free parser adapters should be added through capability-recovery.",
      args: {
        path: tool.schema.string().describe("Absolute path to the source file."),
        maxChars: tool.schema.number().int().min(1000).max(100000).optional().describe("Maximum returned characters; default 50000."),
      },
      async execute(args, context) {
        return extractContent(args.path, args.maxChars ?? 50000, context.abort)
      },
    }),
    websearch: tool({
      description: "Search the public web for current information using DuckDuckGo. Free and requires no API key. Returns titles, URLs, and snippets; use webfetch to read a result in detail.",
      args: {
        query: tool.schema.string().describe("Search query."),
        numResults: tool.schema.number().int().min(1).max(10).optional().describe("Number of results (default 5, maximum 10)."),
        region: tool.schema.string().optional().describe("DuckDuckGo region, for example wt-wt or cn-zh (default wt-wt)."),
      },
      async execute(args, context) {
        return runWebSearch(HARNESS_ROOT, args.query, args.numResults ?? 5, args.region ?? "wt-wt", context.abort)
      },
    }),
    isolated_task: tool({
      description: "Run a self-contained one-shot task in a fresh OpenCode session so intermediate tool calls do not consume this conversation context. Use for independent Git queries, file inspection/statistics, ffprobe/media checks, format conversion, and bounded analysis. Do not use for tasks that depend on the current conversation or ongoing edit decisions.",
      args: {
        task: tool.schema.string().optional().describe("One complete standalone task including paths, constraints, and output requirements."),
        subtasks: tool.schema.array(tool.schema.string()).max(3).optional().describe("Up to three independent tasks; they run sequentially in fresh sessions."),
      },
      async execute(args, context) {
        if (args.task && args.subtasks) throw new Error("provide task or subtasks, not both")
        const tasks = args.subtasks ?? (args.task ? [args.task] : [])
        if (!tasks.length) throw new Error("task or subtasks is required")
        const workspace = context.directory
        const results = []
        for (const task of tasks) {
          if (!task.trim()) throw new Error("every isolated task must be non-empty")
          results.push(await runPythonTask(HARNESS_ROOT, workspace, task))
        }
        return results.join("\n\n---\n\n")
      },
    }),
  },
  "experimental.session.compacting": async (_input, output) => {
    output.prompt = `
You are writing a compact continuation checkpoint for a coding agent.

The next agent turn will automatically continue the user's unfinished task. Produce only one concise checkpoint from the supplied conversation; do not answer the user, do not perform another compaction, and do not emit tool calls or JSON.

Do not repeat the words "objective" or "object" as a template, filler, or loop. Do not copy the conversation. Preserve exact paths, identifiers, commands, errors, constraints, and acceptance criteria when they matter.

Use exactly these labels:
TASK: the user's current request and acceptance criteria
CONSTRAINTS: decisions, preferences, and safety limits
COMPLETED: verified work and evidence
IN PROGRESS: unfinished work or the current diagnosis
NEXT ACTION: one imperative action the agent must execute immediately after compaction
FILES: relevant paths and why they matter

TASK is a continuation checkpoint for the current conversation, not evidence that the optional Goal plugin contains an active Goal. The NEXT ACTION must tell the continuing agent to resume execution of the original request. If work remains, never choose "summarize again", call get_goal merely to discover the task, or ask the user merely because compaction occurred. Keep the checkpoint short and actionable. Do not mention this checkpoint or the compaction process in the checkpoint itself.
`
    output.context.push(`
QwenHarness continuation rules:
- Preserve the user's exact goal, acceptance criteria, constraints, and next concrete action.
- After automatic compaction, the synthetic Continue message is a control signal: immediately execute NEXT ACTION for the original user request.
- Conversation attachments may be removed by compaction, but filesystem paths and cached artifacts remain valid. Re-scan the absolute paths listed in FILES and continue; never infer an empty workspace or request re-attachments solely from missing conversation attachments.
- The TASK/checkpoint is authoritative continuation state even when the Goal plugin reports no active Goal. Ordinary tasks are not required to exist in the Goal plugin. Never replace or discard checkpoint state based on get_goal.
- Do not summarize again, repeat the objective, output "object" as filler, or wait for a new user message solely because compaction occurred.
- Keep tool output bounded and do not include hidden reasoning.
`)
  },
})
