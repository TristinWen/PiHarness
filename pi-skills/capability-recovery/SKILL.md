---
name: capability-recovery
description: Resolve missing tools, unsupported formats and version-specific library or API errors.
---

# Capability recovery

1. Identify the failed operation and the exact error. Check host_probe for installed tools and nearby path names. Treat previous success as a lead only. For Windows handles verify PID and path with windows_status. For Unity verify the intended project in unity_connect instances. An HTTP listener alone is insufficient. Do not retry a missing license or a denied permission.
2. Inspect relevant manifests, lockfiles, imports and installed versions.
3. For version-specific issues, use `websearch` and `webfetch` on official docs, release notes or upstream code. Match the symbol and version before changing anything.
4. Prefer the smallest free/open-source project-local dependency, then user-local scope. Avoid administrator access when unnecessary.
5. Verify with an import/version check and one representative operation, then resume the original task.
6. If one approach fails, diagnose it and try a materially different fallback. Never repeat the identical failed command more than twice.
7. Ask the user only when credentials, payment, administrator action, corrupt/encrypted input, or a decision changing the intended result is truly required.
