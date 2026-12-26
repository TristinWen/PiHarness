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

// Restrict the shortcut to short, informational questions about the installed
// host. Actions, investigations, package comparisons and remote queries retain
// all of their original tools.
export function hostQuestion(text: string) {
  if (text.length > 120 || !/(?:^|[^a-z0-9])(?:pi(?:\s*agent)?|node(?:\.js)?)(?![a-z0-9])/i.test(text)) return false;
  if (!/(?:版本|version)/i.test(text) ||
      !/(?:当前|本机|现在|已安装|多少|告诉我|如何|怎么|current|installed|which|what|how)/i.test(text)) return false;
  const rest = text.replace(/(?:如何|怎么)(?:升级|更新)|how (?:do I |to )(?:upgrade|update)|(?:暂时)?不(?:要)?(?:联网|安装|升级|更新)/gi, "");
  return !/(?:[\\/]|更新|升级|安装(?!的?版本)|联网|从|检查文件|对比|比较|最新|修复|修改|测试|然后|项目|依赖|代码|写|查找|latest|upgrade|update|compare|change|write|project|package|file|test|required|minimum|recommended|compatible|需要|支持|最低|要求|推荐|install\b)/i.test(rest);
}

export function runtimeHint(home: string) {
  let current = "unverified";
  try { current = installed(home); } catch { /* Keep sessions usable during a repair. */ }
  return "PiHarness on " + process.platform + " / " + process.arch + ", Node " + process.version +
    ". Managed Pi Agent " + current + " (" + PACKAGE + "). The workspace is independent of the host installation. " +
    "User commands: /pi-version reads local metadata offline. /pi-version latest checks npm online. /pi-version install x.y.z installs an explicit version online; restart Pi afterwards. " +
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
