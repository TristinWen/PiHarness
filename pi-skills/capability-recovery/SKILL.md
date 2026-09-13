---
name: capability-recovery
description: Recover from a missing command, parser, codec, converter, unsupported format, or other locally solvable capability gap without prematurely stopping the user's task.
---

# Capability recovery

1. Preserve the original objective; dependency installation is not the final result.
2. Inspect the exact error and existing runtimes/packages with bounded output.
3. When version-sensitive, use `websearch` and fetch only primary documentation.
4. Prefer the smallest free/open-source project-local dependency, then user-local scope. Avoid administrator access when unnecessary.
5. Verify with an import/version check and one representative operation, then resume the original task.
6. If one approach fails, diagnose it and try a materially different fallback. Never repeat the identical failed command more than twice.
7. Ask the user only when credentials, payment, administrator action, corrupt/encrypted input, or a decision changing the intended result is truly required.
