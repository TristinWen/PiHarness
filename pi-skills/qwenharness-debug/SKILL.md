---
name: qwenharness-debug
description: Diagnose QwenHarness startup, Pi/Pi Web, llama.cpp, GPU, models, vision, downloads, encoding and logs without touching unrelated processes or model files.
---

# QwenHarness diagnosis

1. Read `README.md` and inspect `git status` before editing.
2. Check ports 18080, 18081 and 31415 and identify owners. Stop only processes whose executable/command line belongs to this repository or Pi Web.
3. Inspect bounded tails of `.local/logs`; check `.local/model-selection.json` without deleting GGUF files.
4. Check llama `/health`, `/props`, `/v1/models` and `nvidia-smi` before restarting.
5. Test one hypothesis at a time, apply the smallest fix, and rerun the exact failed check.
6. Treat growing `.part` files as resumable. Report root cause separately from symptoms with exact evidence.
