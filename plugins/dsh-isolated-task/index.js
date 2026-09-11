import { spawn } from 'node:child_process'
import { defineTool } from '@deepseek-ai/dsh-tools'

function runRouter(config, task, workspace, signal) {
  return new Promise((resolve, reject) => {
    const child = spawn(config.pythonCommand ?? 'py.exe', [
      ...(config.pythonArgs ?? ['-3.11']),
      config.routerPath,
      '--json',
      '--workspace', workspace,
      '--timeout', String(config.routerTimeoutSeconds ?? 900),
      task,
    ], {
      windowsHide: true,
      stdio: ['ignore', 'pipe', 'pipe'],
    })
    let stdout = ''
    let stderr = ''
    const limit = config.maxOutputChars ?? 8192
    const collect = (current, chunk) => (current + chunk).slice(-limit)
    child.stdout.on('data', chunk => { stdout = collect(stdout, chunk.toString('utf8')) })
    child.stderr.on('data', chunk => { stderr = collect(stderr, chunk.toString('utf8')) })
    const abort = () => {
      if (process.platform === 'win32' && child.pid) {
        spawn('taskkill.exe', ['/pid', String(child.pid), '/t', '/f'], { windowsHide: true, stdio: 'ignore' })
      } else {
        child.kill()
      }
    }
    signal.addEventListener('abort', abort, { once: true })
    child.on('error', reject)
    child.on('close', code => {
      signal.removeEventListener('abort', abort)
      if (signal.aborted) return reject(new Error('isolated task was canceled'))
      if (code !== 0) return reject(new Error(stderr.trim() || `isolated task exited with code ${code}`))
      try {
        resolve(JSON.parse(stdout))
      } catch {
        reject(new Error(`isolated task returned invalid JSON: ${stdout.slice(-500)}`))
      }
    })
  })
}

export default {
  name: 'dsh-isolated-task',
  inject: ['tools'],
  apply(ctx, config) {
    ctx.tools.register(defineTool({
      name: 'isolated_task',
      description: 'Run a self-contained one-shot task in a fresh minimal session so its intermediate tool calls do not consume this conversation context. Use for independent Git history/status queries, file inspection or statistics, ffprobe/media checks, format conversion, and bounded analysis that does not need prior chat decisions. Do not use for tiny direct answers, follow-ups depending on conversation history, or edits that must share an ongoing decision chain.',
      parameters: {
        task: { type: 'string', description: 'One complete standalone task including necessary paths, constraints, and requested output.' },
        subtasks: {
          type: 'array',
          items: { type: 'string' },
          description: 'For a broad but separable request, provide 2-3 independent standalone subtasks. They run sequentially in fresh sessions to avoid GPU contention. Do not combine with task.',
        },
      },
      output: {
        schema: { type: 'string' },
        render: (_args, value) => [{ type: 'text', text: value }],
      },
      timeoutMs: config.timeoutMs ?? 930000,
      async execute(args, exec) {
        const workspace = exec.agent?.session.header.cwd ?? process.cwd()
        const tasks = args.subtasks ?? (args.task ? [args.task] : [])
        if (args.task && args.subtasks) throw new Error('provide task or subtasks, not both')
        if (tasks.length === 0) throw new Error('task or subtasks is required')
        if (tasks.length > 3) throw new Error('subtasks accepts at most 3 items')
        const results = []
        for (const task of tasks) {
          if (typeof task !== 'string' || !task.trim()) throw new Error('every isolated task must be non-empty text')
          const result = await runRouter(config, task, workspace, exec.signal)
          results.push(`[isolated session ${result.sessionId}; ${result.elapsedMs} ms]\n${result.result.slice(0, 1800)}`)
        }
        return results.join('\n\n---\n\n')
      },
    }))
  },
}
