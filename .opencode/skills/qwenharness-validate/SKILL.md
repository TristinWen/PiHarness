---
name: qwenharness-validate
description: Validate QwenHarness changes with syntax checks, resolved OpenCode configuration, HTTP health, model/API/tool tests, GPU evidence, and bounded performance measurements.
compatibility: opencode
---

# QwenHarness validation

Choose the strongest applicable checks; do not claim an unchecked capability works.

1. Run Python compilation for every changed Python file and `node --check` for changed JavaScript.
2. Run `git diff --check` and inspect `git status --short`.
3. Resolve the generated OpenCode config with the same environment used by `scripts/launch_opencode.py`; confirm provider, model, permissions, plugin, and MCP entries.
4. If services are running, verify ports belong to this repository and check `/health`, `/props`, `/v1/models`, and the OpenCode HTTP endpoint.
5. Test text output for an exact short response and ensure no thinking block is exposed.
6. For search changes, execute `scripts/web_search.py` with Chinese input and verify URLs and decoded Chinese output through the plugin path.
7. For agent changes, test a short ordinary task and a bounded Goal task. Confirm short tasks do not auto-loop and Goal tasks stop with evidence.
8. Record latency, token usage when available, GPU memory, and any validation that could not be run.

Never start concurrent model sessions on this single-GPU setup. Run inference checks sequentially.
