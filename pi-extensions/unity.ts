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
      cwd: home, signal, windowsHide: true, timeout: 60000, encoding: "utf8", maxBuffer: 65536,
    }, (error, stdout, stderr) => {
      if (error) reject(new Error(stderr.trim().slice(-600) || error.message));
      else resolve(stdout.trim());
    });
  });
}

export function registerUnity(pi: ExtensionAPI, home: string, run = unityBridge) {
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
    } catch (err) {
      if (ctx.signal?.aborted) return;
      report = "File saved. Unity quick check unavailable: " + String(err).slice(0, 600);
    }
    return { content: [...event.content, { type: "text" as const, text: report }] };
  });
}
