import { execFile } from "node:child_process";
import { readFileSync } from "node:fs";
import path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

const PACKAGE = "@earendil-works/pi-coding-agent";
const STABLE = /^(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}$/;
const USAGE = "/pi-version  ·  /pi-version latest  ·  /pi-version install x.y.z";

function version(metadata: { name?: unknown; version?: unknown }) {
  if (metadata?.name !== PACKAGE || typeof metadata.version !== "string" || !STABLE.test(metadata.version)) {
    throw new Error("Invalid Pi package name or stable version.");
  }
  return metadata.version;
}

function installed(home: string) {
  const file = path.join(home, ".local/pi/node_modules", PACKAGE, "package.json");
  return version(JSON.parse(readFileSync(file, "utf8")));
}

export function runtimeHint(home: string) {
  let current = "unverified";
  try { current = installed(home); } catch { /* Keep sessions usable during a repair. */ }
  return "PiHarness on " + process.platform + " / " + process.arch + ", Node " + process.version +
    ". Managed Pi Agent " + current + " (" + PACKAGE + "). The workspace is independent of the host installation. " +
    "For Pi runtime maintenance use user commands /pi-version, /pi-version latest, /pi-version install x.y.z. " +
    "Do not infer a global install or claim a version change without verification.";
}

async function latest() {
  const response = await fetch("https://registry.npmjs.org/@earendil-works%2fpi-coding-agent/latest", {
    signal: AbortSignal.timeout(12000), redirect: "error",
  });
  if (!response.ok) throw new Error("npm registry HTTP " + response.status);
  return version(await response.json());
}

function install(home: string, target: string) {
  return new Promise<void>((resolve, reject) => {
    // Let the staged installer finish activation or rollback even if Pi is interrupted.
    execFile("powershell.exe", ["-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
      "-File", path.join(home, "scripts/install_pi.ps1"), "-PiVersion", target], {
      cwd: home, windowsHide: true, encoding: "utf8",
    }, (error, stdout, stderr) => {
      if (!error && stdout.includes("PI_AGENT_READY")) return resolve();
      const hint = stderr.includes("activate staged runtime")
        ? "Close other Pi sessions and retry from PowerShell."
        : "Check npm connectivity and installer output.";
      reject(new Error("Pi installation failed. " + hint + " scripts/install_pi.ps1 -PiVersion " + target));
    });
  });
}

export function registerPiVersion(pi: ExtensionAPI, home: string, activate = install) {
  let busy = false;
  // This is a user command only. Never expose installation as a model tool.
  pi.registerCommand?.("pi-version", {
    description: "Pi Agent 版本 · Installed version and explicit updates  " + USAGE,
    async handler(args, ctx) {
      const action = args.trim();
      try {
        const current = installed(home);
        if (!action) return ctx.ui.notify("Pi Agent · 已安装 " + current + "\n" + USAGE, "info");
        if (action === "latest") {
          const remote = await latest();
          const command = remote === current ? "" : "\n/pi-version install " + remote;
          return ctx.ui.notify("Pi Agent · 已安装 " + current + " · npm latest " + remote + command, "info");
        }
        const target = /^install[ \t]+(\S+)$/.exec(action)?.[1];
        if (!target || !STABLE.test(target)) return ctx.ui.notify(USAGE, "warning");
        if (busy) return ctx.ui.notify("Pi installation already in progress.", "warning");
        if (target === current) return ctx.ui.notify("Pi Agent · 已安装 " + current, "info");
        busy = true;
        try {
          await ctx.waitForIdle();
          ctx.ui.notify("Pi Agent · 正在安装 " + target, "info");
          await activate(home, target);
          if (installed(home) !== target) throw new Error("Pi activation verification failed.");
          ctx.ui.notify("Pi Agent · 已安装 " + target + " · 请重启 Pi 生效 / Restart Pi to use it.", "info");
        } finally {
          busy = false;
        }
      } catch (err) {
        ctx.ui.notify("Pi Agent · " + String(err).slice(0, 400), "error");
      }
    },
  });
}
