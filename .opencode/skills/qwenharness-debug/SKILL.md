---
name: qwenharness-debug
description: Diagnose QwenHarness startup, ports, llama.cpp, OpenCode, GPU, models, vision, downloads, encoding, and logs without damaging unrelated processes or user data.
compatibility: opencode
---

# QwenHarness diagnosis

Use this skill for startup failures, stalled downloads, unhealthy services, model-loading failures, missing vision, encoding problems, or unexpected OpenCode behavior.

1. Read `README.md` and inspect `git status` before changing anything.
2. Check ports 18080, 18081, and 4096 and identify their owning process. Never stop a process unless its command line points inside this repository.
3. Inspect `.local/logs/llama-server.log`, `.local/logs/opencode.log`, and matching error logs with bounded tails.
4. Verify the selected paths in `.local/model-selection.json`; never modify or delete GGUF files during diagnosis.
5. Check `GET /health`, `/props`, and `/v1/models` before restarting.
6. Use `nvidia-smi` to verify actual GPU loading and memory pressure.
7. Test one hypothesis at a time. Apply only the smallest justified fix and repeat the failed check.
8. Report the root cause separately from symptoms and include exact evidence.

For downloads, inspect `.local/downloads/opencode`, `.local/downloads/llama.cpp`, `.local/downloads/models`, and any `.part` files. A growing `.part` file is resumable, not corrupt by definition.
