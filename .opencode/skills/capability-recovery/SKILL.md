---
name: capability-recovery
description: Recover from missing commands, libraries, parsers, converters, unsupported file formats, and other locally solvable capability gaps without prematurely asking the user.
compatibility: opencode
---

# Capability recovery

Use this workflow whenever the original task is blocked because a tool, library, parser, codec, converter, or format handler is unavailable.

1. Preserve the original objective. Do not turn dependency installation into the final result.
2. Inspect what is already available: relevant executables, language runtimes, package modules, file type, and exact error. Keep output bounded.
3. If the correct solution is uncertain or version-sensitive, use `websearch`, then `webfetch` the official project or package documentation. Prefer reputable free/open-source software that needs no API key or account.
4. Choose the smallest reversible installation scope: existing project environment first, then the current user environment. Avoid admin/system-wide changes when a local package works.
5. On Windows, use native PowerShell syntax and explicit launchers such as `py -3.11 -m pip`; do not emit Bash operators or Unix redirections. Ensure subprocess text is decoded as UTF-8 or returned through JSON when non-ASCII output matters.
6. Install only the required package, pin a compatible major version when practical, and never disable signature/TLS/security checks. Do not install an unknown package solely because its name resembles the missing command.
7. Verify the capability with an import/version check and one small representative operation. Then immediately retry and complete the original task.
8. If the first option fails, diagnose its actual error and try one materially different free fallback. Do not repeat the same installation or command unchanged.
9. Pause only after practical free options and fallbacks are exhausted, or when progress truly requires credentials, payment, administrator approval, a missing/corrupt/encrypted input, or a user decision that changes the result. Report the attempted options and exact blocker.

Examples include installing a PDF/text parser, archive reader, image codec, media probe, document converter, linter, test runner, or language package. These are examples, not a fixed allowlist.
