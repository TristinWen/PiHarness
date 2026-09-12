---
name: qwenharness-release
description: Safely commit and push verified QwenHarness changes while excluding models, runtimes, downloads, logs, databases, secrets, and unrelated user files.
compatibility: opencode
---

# QwenHarness release

1. Inspect the complete diff and worktree status.
2. Confirm no GGUF, runtime binary, archive, `.local` state, database, log, secret, or unrelated user file is staged. Tracked placeholder/readme files under `.local/downloads` are allowed.
3. Run the relevant checks from the `qwenharness-validate` skill.
4. Stage only intended files and use a concise conventional commit message.
5. Push the current branch only when the user requested it.
6. Verify the remote branch resolves to the new commit and report the commit hash and validation results.

Never rewrite history, force-push, or discard existing changes unless the user explicitly requests it.
