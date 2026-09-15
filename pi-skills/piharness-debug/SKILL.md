---
name: pi-harness-debug
description: Diagnose PiHarness infrastructure and application/runtime failures encountered during agent work, using precise root-error evidence and focused verification.
---

# PiHarness diagnosis

1. Read `README.md` and inspect `git status` before editing.
2. Check ports 18080, 18081 and 30141 and identify owners. Stop only processes whose executable/command line belongs to this repository or Pi Web.
3. Inspect bounded tails of `.local/logs`; check `.local/model-selection.json` without deleting GGUF files.
4. Check llama `/health`, `/props`, `/v1/models` and `nvidia-smi` before restarting.
5. Test one hypothesis at a time, apply the smallest fix, and rerun the exact failed check.
6. Treat growing `.part` files as resumable. Report root cause separately from symptoms with exact evidence.

## General debugging workflow

1. Reproduce the failure before editing whenever reproduction is safe and practical.
2. Capture the earliest root error instead of diagnosing from downstream symptoms. Prefer evidence containing a source file, line, column, stack trace, failed request, command output, or test failure.
3. If the first result is only a summary, request or inspect its detailed diagnostic record before guessing.
4. Read only the source region and configuration directly relevant to that root error.
5. State one falsifiable hypothesis, make one focused change, and run the smallest check that can confirm or reject it.
6. If the check fails, use the new evidence to change the hypothesis. Do not repeat an identical call or broaden the investigation without evidence.
7. Stop when the original failure is resolved and the relevant verification passes; do not continue unrelated cleanup or refactoring.
