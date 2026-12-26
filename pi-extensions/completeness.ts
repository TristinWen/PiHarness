/*
 * Path filters and marker patterns from pi-vigilant 0.9.2, lib/completeness.ts
 * https://github.com/brunoj/pi-vigilant

MIT License

Copyright (c) 2026 Bruno Jakic, Ai Applied

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
*/

export type CompletenessCategory =
  | "stub"
  | "fabricated-data"
  | "unverified-fact";


interface Pattern {
  category: CompletenessCategory;
  marker: string;
  re: RegExp;
}

/**
 * Deliberately precise. Every pattern here has to survive being read by an
 * agent that is tired and wants to move on: a noisy guard gets ignored, and
 * then the real stubs ship.
 */
const PATTERNS: Pattern[] = [
  // ── stub: the code admits it is not real ──────────────────────────────
  { category: "stub", marker: "TODO", re: /\bTODO\b/ },
  { category: "stub", marker: "FIXME", re: /\bFIXME\b/ },
  { category: "stub", marker: "XXX", re: /\bXXX\b/ },
  {
    category: "stub",
    marker: "not implemented",
    re: /\b(?:not|un)[ -]implemented\b|NotImplemented\w*|\bE_NOTIMPL\b/i,
  },
  {
    // "placeholder" as prose, not as an HTML/attribute name (placeholder="…").
    category: "stub",
    marker: "placeholder",
    re: /\bplaceholder\b(?!\s*[:=])/i,
  },
  { category: "stub", marker: "coming soon", re: /\bcoming soon\b/i },
  {
    category: "stub",
    marker: "stubbed out",
    re: /\bstub\b(?:ed|s|bed)?\b(?!\s*[:=])|\btemporar(?:y|ily) (?:hardcod|return|wired|implement)/i,
  },

  // ── fabricated data: invented content standing in for real content ────
  { category: "fabricated-data", marker: "lorem ipsum", re: /\blorem\s+ipsum\b/i },
  {
    category: "fabricated-data",
    marker: "placeholder person",
    re: /\b(?:John|Jane)\s+Doe\b|\bJohn\s+Smith\b|\b(?:foo|bar|baz)@\w+\.\w{2,}\b/i,
  },
  {
    category: "fabricated-data",
    marker: "example domain",
    re: /\b(?:www\.)?example\.(?:com|org|net)\b|@example\.(?:com|org|net)\b/i,
  },
  { category: "fabricated-data", marker: "ACME", re: /\bACME\b/ },
  {
    category: "fabricated-data",
    marker: "placeholder phone/address",
    re: /\b555[- ]?\d{3,4}\b|\+\s?1[- ]?555\b|\b123\s+Main\s+St(?:reet)?\b/i,
  },
  {
    category: "fabricated-data",
    marker: "fake data set",
    re: /\b(?:fake|dummy|mock|sample|seed|stub|test|dummy)[ _-]?(?:data|records?|users?|rows?|items?|entries|payload|response|content|products?|orders?)\b/i,
  },

  // ── unverified facts: a hole where a real fact should be ──────────────
  {
    category: "unverified-fact",
    marker: "TBD",
    re: /\bTBD\b|\bTBC\b|\bTO\s+BE\s+DECIDED\b/i,
  },
  { category: "unverified-fact", marker: "???", re: /\?\?\?/ },
  {
    category: "unverified-fact",
    marker: "fill-in hole",
    re: /\[\s*(?:insert|add|fill|put|write|supply)\b[^\]\n]{0,40}\]/i,
  },
  {
    category: "unverified-fact",
    marker: "credential hole",
    re: /\bYOUR_[A-Z0-9_]{3,}\b|<your[-_][a-z0-9_-]{2,}>|\b(?:API_KEY|TOKEN|SECRET|PASSWORD)_HERE\b/i,
  },
];

// ─── What is out of scope for the scan ─────────────────────────────────────

/** Fakes at a test seam are correct practice — flagging them kills the guard. */
const TEST_PATH_RE =
  /(^|\/)(?:tests?|__tests?__|spec|specs|fixtures?|__mocks__|cypress|playwright)(\/|$)|\.(?:test|spec)\.[^.]+$|(^|\/)(?:test|conftest)[_./][^.]*$|_test\.(?:go|py|rb)$|^test_/i;

const DEPENDENCY_PATH_RE =
  /(^|\/)(?:node_modules|vendor|\.venv|venv|target|dist|build|out|coverage|\.git|\.cache|\.next|\.nuxt|site-packages|egg-info)(\/|$)/;

const GENERATED_RE =
  /(?:\.min\.(?:js|css)$|\.lock$|package-lock\.json$|yarn\.lock$|pnpm-lock\.yaml$|composer\.lock$|Cargo\.lock$|poetry\.lock$|uv\.lock$|\.svg$|\.map$|\.snap$|snapshot)/i;

/** Docs are covered by the documentation rule; prose legitimately quotes these words. */
const DOC_EXT_RE = /\.(?:md|markdown|rst|txt|adoc|changes|license|notice)$/i;

/** Only text that can plausibly contain the deliverable's behaviour. */
const SCANNABLE_EXT_RE =
  /\.(?:ts|tsx|js|jsx|mjs|cjs|py|go|rs|java|kt|kts|rb|php|cs|c|h|cpp|hpp|cc|swift|scala|clj|ex|exs|erl|lua|pl|dart|vue|svelte|astro|html|htm|css|scss|less|sql|sh|bash|zsh|ps1|yaml|yml|toml|ini|env|proto|graphql|gql|r|rmd|jl|zig|nim|ml|hs|tf|hcl)$/i;

export function isScannablePath(relPath: string): boolean {
  const p = relPath.replace(/\\/g, "/");
  if (TEST_PATH_RE.test(p)) return false;
  if (DEPENDENCY_PATH_RE.test(p)) return false;
  if (GENERATED_RE.test(p)) return false;
  if (DOC_EXT_RE.test(p)) return false;
  return SCANNABLE_EXT_RE.test(p);
}

// PiHarness adapter. Scan only the submitted changes, never the entire worktree.
// Match counts exclude markers carried over from the replaced text.
export function checkChanges(input: Record<string, unknown>, writing: boolean) {
  const changes = writing ? [{ newText: input.content }] : Array.isArray(input.edits) ? input.edits : [input];
  const findings = new Set<string>();
  for (const change of changes) {
    if (typeof change?.newText !== "string") continue;
    const old = typeof change.oldText === "string" ? change.oldText.split(/\r?\n/) : [];
    const added = change.newText.split(/\r?\n/);
    for (const { marker, re } of PATTERNS) {
      const hits = added.filter((line: string) => re.test(line)).length;
      if (hits && hits > old.filter((line: string) => re.test(line)).length) findings.add(marker);
      if (findings.size >= 4) break;
    }
    if (findings.size >= 4) break;
  }
  if (findings.size) return "Review possible incomplete work in this change (" + [...findings].join(", ") +
    "). Check against the request. Keep intentional examples and do not invent data or credentials.";
}
