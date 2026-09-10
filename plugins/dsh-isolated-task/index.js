import { spawn } from 'node:child_process'
import { defineTool } from '@deepseek-ai/dsh-tools'

function runRouter(config, task, workspace, signal) {
  return new Promise((resolve, reject) => {
    const child = spawn(config.pythonCommand ?? 'py.exe', [
      ...(config.pythonArgs ?? ['-3.11']),
      config.routerPath,
      '--json',
      '--workspace', workspace,
      '--timeout', String(config.routerTimeoutSeconds ?? 180),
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
        task: { type: 'string', required: true, description: 'A complete standalone task including necessary paths, constraints, and requested output.' },
      },
      output: {
        schema: { type: 'string' },
        render: (_args, value) => [{ type: 'text', text: value }],
      },
      timeoutMs: config.timeoutMs ?? 190000,
      async execute(args, exec) {
        const workspace = exec.agent?.session.header.cwd ?? process.cwd()
        const result = await runRouter(config, args.task, workspace, exec.signal)
        return `[isolated session ${result.sessionId}; ${result.elapsedMs} ms]\n${result.result}`
      },
    }))
  },
}
