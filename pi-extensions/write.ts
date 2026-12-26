import { constants } from "node:fs";
import { lstat, mkdir, open, writeFile } from "node:fs/promises";
import * as sdk from "@earendil-works/pi-coding-agent";

// Pi calls this operation inside its per-path mutation queue after expanding
// file URLs, home-directory aliases and platform-specific paths.
async function writeNewOrEmpty(path: string, content: string) {
  try {
    await writeFile(path, content, { flag: "wx" });
    return;
  } catch (err) {
    if ((err as NodeJS.ErrnoException).code !== "EEXIST") throw err;
  }
  const blocked = new Error("Write blocked. Read the existing file and use a focused edit.");
  const before = await lstat(path);
  if (!before.isFile() || before.size || before.nlink !== 1) throw blocked;
  // Never truncate an existing file. Check the opened file too, in case
  // another process replaced it between the lstat and open.
  const flags = constants.O_WRONLY | constants.O_APPEND | (constants.O_NOFOLLOW ?? 0);
  const handle = await open(path, flags);
  try {
    const current = await handle.stat();
    if (!current.isFile() || current.size || current.nlink !== 1 ||
        current.dev !== before.dev || current.ino !== before.ino) throw blocked;
    await handle.writeFile(content, "utf8");
  } finally {
    await handle.close();
  }
}

export function installWriteGuard(pi: sdk.ExtensionAPI, cwd: string) {
  const current = pi.getAllTools?.().find(t => t.name === "write");
  // SDK-supplied base tools also have a synthetic builtin source, but lack
  // the stock prompt guidelines. Leave those and user replacements alone.
  if (current?.sourceInfo?.path !== "builtin:write" || !current.promptGuidelines?.length ||
      typeof sdk.createWriteToolDefinition !== "function") return;
  const write = sdk.createWriteToolDefinition(cwd, {
    operations: {
      async mkdir(dir) { await mkdir(dir, { recursive: true }); },
      writeFile: writeNewOrEmpty,
    },
  });
  pi.registerTool({
    ...write, defaultActive: false,
    description: "Write a new or empty file, creating parent directories if needed. Read and edit existing content.",
    promptSnippet: "Create or fill empty files",
    promptGuidelines: ["Use write only for new or empty files. Read and edit existing content."],
  });
}
