---
name: piharness-debug
description: Diagnose PiHarness model selection, listener, launch and inference failures.
---

# PiHarness diagnosis

1. Inspect `git status` and the relevant troubleshooting section of the PiHarness README. Resolve PiHarness paths from the installation, independent of the selected workspace.
2. Check ports 18080, 18081 and 30141 and identify owners. Stop only processes whose executable/command line belongs to this repository or Pi Web.
3. Compare `default_model` in `.local/desktop.json` with `.local/logs/listener.json` and bounded log tails. A stored preference may differ from the running model.
4. Check llama `/health`, `/props`, `/v1/models` and `nvidia-smi` before restarting.
5. Test one hypothesis at a time, apply the smallest fix, and rerun the exact failed check.
6. Treat growing `.part` files as resumable. Report root cause separately from symptoms with exact evidence.
