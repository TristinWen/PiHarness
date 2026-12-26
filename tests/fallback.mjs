import test from "node:test";
import assert from "node:assert/strict";
import { registerFallback } from "../pi-extensions/fallback.ts";

function mock(names = ["semantic_check", "grep", "read"], denied = () => false) {
  const hooks = {};
  registerFallback({ on(name, handler) { hooks[name] = handler; }, getActiveTools() { return names; } }, denied);
  const tools = names.map(name => ({ function: { name } }));
  return {
    fail: (name, message = "backend unavailable", params = {}) => hooks.tool_result({
      toolName: name, input: {}, content: [{ type: "text", text: message }], isError: true, ...params,
    }),
    next: (payload = { tools }) => hooks.before_provider_request({ payload })?.tools.map(t => t.function?.name ?? t.name),
    reset: () => hooks.message_start({ message: { role: "user" } }),
  };
}

test("a failed optional backend offers only current tools for one unforced request", () => {
  const f = mock();
  const result = f.fail("semantic_check");
  assert.match(result.content[1].text, /grep, read/);
  assert.equal(f.next({tools:[{name:"semantic_check"}]}), undefined);
  assert.equal(f.next({tools:[{name:"semantic_check"},{name:"grep"}],tool_choice:"required"}), undefined);
  assert.deepEqual(f.next(), ["grep","read"]);
  assert.equal(f.next(), undefined);
  f.fail("semantic_check");
  f.reset();
  assert.equal(f.next(), undefined);
});

test("no alternate after denial, cancellation, credential issues, mutations or interactive actions", () => {
  const f = mock(["semantic_check","browser_check","webfetch","edit","checkpoint_review","grep"]);
  for (const message of ["Cancelled", "access denied", "Only open user-provided URLs", "Credentials missing",
    "Not approved", "Workspace not trusted", "permission required", "blocked by user"]) {
    assert.equal(f.fail("browser_check", message), undefined);
    assert.equal(f.fail("semantic_check", message), undefined);
  }
  assert.equal(f.fail("browser_check", "browser not found", {input:{ click:["Submit"] }}), undefined);
  for (const name of ["edit", "checkpoint_review", "webfetch"]) assert.equal(f.fail(name), undefined);
  assert.equal(f.next(), undefined);
  const restricted = mock(["webfetch","browser_check"], () => true);
  restricted.fail("browser_check");
  assert.equal(restricted.next(), undefined);
});

test("respond to incomplete pages, missing browsers and empty native discovery without widening scope", () => {
  const f = mock(["webfetch","browser_check","tool_search","read"]);
  const incomplete = {isError:false, details:{rendering:"static, possibly incomplete"}};
  assert.match(f.fail("webfetch", "app shell", incomplete).content[1].text, /browser_check/);
  assert.deepEqual(f.next(), ["browser_check","tool_search","read"]);
  f.reset();
  assert.match(f.fail("browser_check", "browser not installed").content[1].text, /Static text/);
  assert.deepEqual(f.next(), ["webfetch","tool_search","read"]);
  f.fail("tool_search", "", {isError:false, details:{loaded:[]}});
  assert.deepEqual(f.next(), ["webfetch","browser_check","read"]);
  assert.equal(mock(["codemode","write"]).fail("codemode"), undefined);
});
