// Only inspect in-memory snapshots. Never load a project's Repomix config, CLI or Git hooks.
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";

const require = createRequire(new URL("../../.local/repo-tools/package.json", import.meta.url));
const { mergeConfigs, parseFile, runSecurityCheck, setLogLevel } = require("repomix");
setLogLevel(-1);
const input = JSON.parse(readFileSync(0, "utf8"));
const config = mergeConfigs(process.cwd(), {}, { output: { compress: true } });
const blocked = new Set((await runSecurityCheck(input)).map(result => result.filePath));
const results = [];
for (const file of input) {
  if (blocked.has(file.path)) continue;
  const summary = await parseFile(file.content, file.path, config);
  // Never fall back to raw source when a grammar is missing or parsing fails.
  if (summary) results.push([file.path, summary.replaceAll("\n⋮----\n", "\n").slice(0, 4000)]);
}
process.stdout.write(JSON.stringify(results));
