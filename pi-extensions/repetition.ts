/*
 * Pure helpers from pi-anti-doom-loop 0.0.17, extensions/detector.ts
 * https://github.com/irfndi/pi-anti-doom-loop

MIT License

Copyright (c) 2026 irfandi m (join.mantap@gmail.com) / github.com/irfndi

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

/** Collapse runs of whitespace so formatting drift never hides a verbatim loop. */
export function normalizeText(text: string): string {
  return text.trim().replace(/\s+/g, " ");
}

/** Minimum length of a segment worth treating as a repeated loop chunk. */
export const MIN_REPEAT_CHUNK = 16;

/**
 * Returns the first sentence-ish segment that repeats `threshold` times
 * within a single normalized message, or null.
 *
 * Catches growing doom loops where the model self-concatenates the same
 * sentence ("…X…X…X") — the pattern that evaded cross-message verbatim
 * detection in production (each message differs, so no streak forms).
 * Short segments (< MIN_REPEAT_CHUNK) are ignored so pasted logs with
 * repeated one-word lines never false-positive.
 *
 * ':' is deliberately NOT a sentence boundary: status lists like
 * "worker dispatched: a. worker dispatched: b. worker dispatched: c."
 * must stay whole so distinct sentences never count as repeats.
 * Separator-less concatenation ("S:S:S:") is caught by tandemPrefix instead.
 */
export function repeatedSegment(normalized: string, threshold: number): string | null {
  const segments = normalized
    .split(/(?<=[.!?])\s+/)
    .map((s) => s.trim().replace(/[.!?]+$/, ""))
    .filter((s) => s.length >= MIN_REPEAT_CHUNK);
  const counts = new Map<string, number>();
  for (const seg of segments) {
    const n = (counts.get(seg) ?? 0) + 1;
    if (n >= threshold) return seg;
    counts.set(seg, n);
  }
  return tandemPrefix(normalized, threshold);
}

/** Messages longer than this are pasted logs, not loop utterances — skip. */
const TANDEM_MAX_LEN = 2000;
/** Longest repeated block worth scanning (real loop sentences are < 200 chars). */
const TANDEM_MAX_CHUNK = 500;

/**
 * Whole-message consecutive repetition anchored at the start ("S:S:S:",
 * "S: S: S:", regex fragments "X X X"). Returns the stripped block or null.
 * Skips long inputs (pasted logs) and pure-separator blocks.
 */
export function tandemPrefix(normalized: string, threshold: number): string | null {
  if (normalized.length < MIN_REPEAT_CHUNK * threshold) return null;
  if (normalized.length > TANDEM_MAX_LEN) return null;
  const padded = normalized.endsWith(" ") ? normalized : `${normalized} `;
  const maxL = Math.min(TANDEM_MAX_CHUNK, Math.floor((padded.length - 1) / (threshold - 1)));
  for (let len = MIN_REPEAT_CHUNK; len <= maxL; len++) {
    const first = stripBlock(padded.slice(0, len));
    if (first.length < MIN_REPEAT_CHUNK) continue;
    let ok = true;
    for (let k = 1; k < threshold; k++) {
      if (stripBlock(padded.slice(k * len, (k + 1) * len)) !== first) {
        ok = false;
        break;
      }
    }
    if (ok) return first;
  }
  return null;
}

/** Compare blocks ignoring trailing separators so "X:" and "X" unify. */
function stripBlock(block: string): string {
  return block
    .trim()
    .replace(/[.:!?\s]+$/, "")
    .trim();
}
