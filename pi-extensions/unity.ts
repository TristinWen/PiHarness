import { execFile } from "node:child_process";
import { existsSync, realpathSync } from "node:fs";
import path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// Keep checks scoped to the selected Unity workspace. Absolute edits in a
// different project must not cause its code to be compiled or executed.
export function projectRoot(cwd: string): string | undefined {
  let dir = realpathSync.native(cwd);
  for (;;) {
    if (existsSync(path.join(dir, "ProjectSettings", "ProjectVersion.txt")) &&
        existsSync(path.join(dir, "Assets"))) return dir;
    const parent = path.dirname(dir);
    if (dir === parent) return;
    dir = parent;
  }
}

export function unityBridge(home: string, project: string, action: string, value: string, signal?: AbortSignal) {
  return new Promise<string>((resolve, reject) => {
    execFile("py.exe", ["-3.11", "-B", "-E", "-s", "-X", "utf8", path.join(home, "scripts", "unity.py"),
      action, "--", project, value], {
      cwd: home, windowsHide: true,
      // Let the Python owner reap its editor on timeout, even if Pi is interrupted.
      signal: action === "test" ? undefined : signal, timeout: action === "test" ? 330000 : 60000, encoding: "utf8", maxBuffer: 65536,
    }, (error, stdout, stderr) => {
      if (error) reject(new Error(stderr.trim().slice(-600) || error.message));
      else resolve(stdout.trim());
    });
  });
}

export function registerUnity(pi: ExtensionAPI, home: string, run = unityBridge) {
  let trustedProject: string | undefined;
  pi.on("session_shutdown", () => { trustedProject = undefined; });
  pi.registerCommand?.("unity-tests", {
    description: "Run trusted Unity EditMode tests · 在可信项目运行测试  /unity-tests run | on | off",
    async handler(args, ctx) {
      try {
        const action = args.trim();
        if (action === "off") {
          trustedProject = undefined;
          return ctx.ui.notify("Automatic EditMode tests disabled · 已关闭自动测试", "info");
        }
        if (action !== "on" && action !== "run") {
          return ctx.ui.notify("Unity executes project code. Trusted projects only · 只用于可信项目 /unity-tests run | on | off", "info");
        }
        const project = projectRoot(ctx.cwd);
        if (!project) throw new Error("Open a Unity workspace first.");
        if (action === "on") {
          if (ctx.model?.provider !== "piharness" || process.env.PIHARNESS_UNITY_CHECK === "0")
            throw new Error("Enable local Pi and Unity quick checks first.");
          trustedProject = project;
          return ctx.ui.notify("EditMode enabled for this local session · 已启用本次会话自动测试 " + project, "info");
        }
        const result = await run(home, project, "test", "", ctx.signal);
        ctx.ui.notify(result, result.startsWith("Unity EditMode PASS") ? "info" : "warning");
      } catch (err) {
        ctx.ui.notify(String(err), "warning");
      }
    },
  });
  pi.registerCommand?.("unity-index", {
    description: "Find Unity scripts and scene references · 搜索脚本与场景引用  /unity-index [query]",
    async handler(args, ctx) {
      try {
        const project = projectRoot(ctx.cwd);
        if (!project) throw new Error("Open a Unity workspace first.");
        ctx.ui.notify(await run(home, project, "index", args.trim(), ctx.signal), "info");
      } catch (err) {
        ctx.ui.notify(String(err), "warning");
      }
    },
  });
  pi.registerCommand?.("unity-check", {
    description: "Quick C# compile · 检查 Unity 脚本  /unity-check [Assets/path.cs]",
    async handler(args, ctx) {
      try {
        const project = projectRoot(ctx.cwd);
        if (!project) throw new Error("Open a Unity workspace first.");
        const result = await run(home, project, "check", args.trim(), ctx.signal);
        ctx.ui.notify(result, result.includes("check FAIL") ? "warning" : "info");
      } catch (err) {
        ctx.ui.notify(String(err), "warning");
      }
    },
  });

  pi.on("tool_result", async (event, ctx) => {
    if (ctx.model?.provider !== "piharness" || event.isError ||
        !["write", "edit"].includes(event.toolName) || process.env.PIHARNESS_UNITY_CHECK === "0") return;
    const name = event.input.path;
    if (typeof name !== "string" || !/\.cs$/i.test(name)) return;
    let report: string;
    try {
      const project = projectRoot(ctx.cwd);
      if (!project) return;
      const target = realpathSync.native(path.resolve(ctx.cwd, name));
      const relative = path.relative(path.join(project, "Assets"), target);
      if (path.isAbsolute(relative) || relative.split(path.sep)[0] === "..") return;
      report = await run(home, project, "check", target, ctx.signal);
      if (trustedProject === project && report.startsWith("Unity C# quick check PASS") && !ctx.signal?.aborted) {
        try {
          const result = await run(home, project, "test", "", ctx.signal);
          report += "\n" + result;
          if (result.startsWith("Unity EditMode FAIL"))
            report += "\nFix the underlying code using the failing assertions. Keep existing tests intact.";
        } catch (err) {
          report += "\nEditMode unavailable: " + String(err).slice(0, 500);
        }
      }
    } catch (err) {
      if (ctx.signal?.aborted) return;
      report = "File saved. Unity quick check unavailable: " + String(err).slice(0, 600);
    }
    const failed = report.startsWith("Unity C# quick check FAIL") || report.includes("\nUnity EditMode FAIL");
    const status = failed ? "Unity check failed" : report.includes("\nUnity EditMode PASS") ? "Unity EditMode passed"
      : report.startsWith("Unity C# quick check PASS") ? "Unity compile passed" : undefined;
    return { content: [...event.content, { type: "text" as const, text: report }],
      ...(status ? { details: { ...(event.details ?? {}), piHarnessCheck: status } } : {}) };
  });
}
