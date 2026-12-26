import { lstatSync, opendirSync, readFileSync, realpathSync } from "node:fs";
import path from "node:path";
import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

// Limit discovery to known manifests, top-level names and the test directory.
// Never copy repository text, package script bodies or dynamic commands into
// privileged instructions. Pi already loads applicable AGENTS.md guidance.
function regular(cwd: string, name: string, limit = Infinity) {
  const file = path.join(cwd, name);
  try {
    const info = lstatSync(file);
    return info.isFile() && info.nlink === 1 && info.size <= limit && !path.relative(file, realpathSync.native(file));
  } catch { return false; }
}

function text(cwd: string, name: string) {
  try {
    return regular(cwd, name, 65536) ? readFileSync(path.join(cwd, name), "utf8").replace(/^\uFEFF/, "") : "";
  } catch { return ""; }
}

function filenames(cwd: string, folder = ".") {
  const names: string[] = [];
  try {
    const dir = path.join(cwd, folder);
    if (path.relative(dir, realpathSync.native(dir))) return names;
    const entries = opendirSync(dir);
    try {
      for (let i = 0; i < 256; i++) {
        const entry = entries.readSync();
        if (!entry) break;
        if (entry.isFile()) names.push(entry.name);
      }
    } finally { entries.closeSync(); }
  } catch { /* Missing or inaccessible folders are not evidence. */ }
  return names;
}

function nodeChecks(cwd: string, manifest: string) {
  try {
    const { scripts, packageManager } = JSON.parse(manifest);
    const locks = { "pnpm-lock.yaml": "pnpm", "yarn.lock": "yarn", "package-lock.json": "npm",
      "bun.lock": "bun", "bun.lockb": "bun" };
    const locked = Object.entries(locks).filter(([name]) => regular(cwd, name)).map(([, tool]) => tool);
    const manager = typeof packageManager === "string" ? /^(npm|pnpm|yarn|bun)@/.exec(packageManager)?.[1]
      : new Set(locked).size > 1 ? undefined : locked[0] ?? "npm";
    if (!manager) return;
    const checks = ["test", "check", "typecheck", "lint"].filter(key =>
      typeof scripts?.[key] === "string" && scripts[key].trim() && !/no test specified/i.test(scripts[key]));
    if (checks.length) return checks.map(key => manager + " run " + key).join(", ");
  } catch { /* An invalid manifest must never imply a command. */ }
}

export function projectChecks(cwd: string) {
  const has = (name: string) => regular(cwd, name);
  const files = filenames(cwd);
  const tests = filenames(cwd, "tests");
  const docs = ["AGENTS.md", "README.md"].map(name => text(cwd, name)).join("\n");
  const checks: string[] = [];
  if (has("ProjectSettings/ProjectVersion.txt")) checks.push("Unity C# quick compile and authorized EditMode suite");
  else if (files.some(f => /\.(?:csproj|slnx?)$/i.test(f)))
    checks.push(".NET: select the relevant project, dotnet build --no-restore or dotnet test --no-restore");
  if (has("package.json")) checks.push("Node: " + (nodeChecks(cwd, text(cwd, "package.json")) ?? "inspect package scripts"));
  else if (tests.some(f => /\.(?:mjs|cjs|js)$/.test(f)) && /\bnode --test\b/.test(docs))
    checks.push("Node: node --test on matching tests");
  const pytest = has("pytest.ini") || has("conftest.py") || has("tests/conftest.py") ||
    /\[tool\.pytest\b/.test(text(cwd, "pyproject.toml"));
  if (pytest || has("pyproject.toml") || has("setup.py") || has("requirements.txt") ||
      tests.some(f => /^test.*\.py$/i.test(f)) || files.some(f => f.endsWith(".py"))) {
    const runner = docs.match(/\b(pytest|unittest)\b/i)?.[1]?.toLowerCase();
    const launcher = docs.match(/\bpy -3\.\d{1,2}(?= -m (?:pytest|unittest)\b)/)?.[0] ?? "python";
    const command = runner === "pytest" || (!runner && pytest) ? launcher + " -m pytest" :
      runner === "unittest" ? launcher + " -m unittest discover" + (tests.length ? " -s tests" : "") :
        "inspect test imports for pytest or unittest";
    checks.push("Python: " + command);
  }
  if (has("Cargo.toml")) checks.push("Rust: cargo check --offline, cargo test --offline");
  if (has("CMakeLists.txt")) checks.push(has("build/CMakeCache.txt")
    ? "CMake: cmake --build build, ctest --test-dir build" : "CMake: inspect configured build tree or presets");
  if (!checks.length && files.some(f => /\.(?:docx|xlsx|pptx|pdf|epub|md|txt|rst|csv)$/i.test(f)))
    checks.push("Documents: verify the saved structure and compare claims and totals with source passages");
  if (!checks.length) return;
  const guidance = ["AGENTS.md", "README.md"].filter(has).join(", ");
  return "Workspace signals: " + checks.join(". ") + ". " +
    (guidance ? "Check relevant guidance in " + guidance + ". " : "") +
    "Inspect scripts first. Run only authorized, relevant checks within the user’s scope and report any unverified result.";
}

export function registerProject(pi: ExtensionAPI, denied: (name: string) => unknown) {
  pi.on("before_agent_start", (event, ctx) => {
    if (event.messageType !== "user" || !ctx.isProjectTrusted?.() ||
        !/(?:修改|优化|编写|修复|检查|验证|测试|重构|实现|开发|编译|排查|调试|生成|新增|创建|更新|[Bb]ug|\b(?:fix|test|verify|check|change|add|update|implement|build|debug|refactor|create|edit|develop|review)\b)/i.test(event.prompt) ||
        /(?:只读|不要运行|不运行|不要测试|不测试|不执行|只检查|只看|\b(?:read.only|do not run|skip tests|no tests|without (?:running|tests))\b)/i.test(event.prompt)) return;
    if (!pi.getActiveTools().some(t => ["exec_command", "powershell", "bash"].includes(t) && !denied(t))) return;
    const hint = projectChecks(ctx.cwd);
    if (hint) event.systemPromptOptions.promptGuidelines.push(hint);
  });
}
