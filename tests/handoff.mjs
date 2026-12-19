import test from "node:test";
import assert from "node:assert/strict";
import { renderHandoff } from "../pi-extensions/handoff.ts";

test("a nearly full session still receives the goal and next step in both languages", () => {
  // /handoff resume permits as little as 160 available tokens, then passes twice that to render.
  for (const [goal, next] of [["Repair sync", "Re-run tests"], ["修复同步", "重新验证"]]) {
    const data = { goal, next, progress: "x".repeat(1000), files: ["a.js"], failures: ["bash"] };
    for (const size of [320, 400, 512, 4096]) {
      const text = renderHandoff(data, size);
      assert.ok(text.length <= Math.floor(size / 3));
      assert.ok(text.includes(goal) && text.includes(next), text);
      assert.match(text, /reference only|仅供历史参考/);
      assert.doesNotMatch(text, /】(?:\n|$)/);
    }
  }
});
