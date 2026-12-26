---
name: semantic-check
description: Check a symbol, references or diagnostics in a trusted codebase with the optional Serena language server.
disable-model-invocation: true
---

# Targeted code checks

Use this skill when a user requests semantic checks. First confirm that the session has the following tools for the intended workspace.

- `mcp__serena__find_symbol` takes `name_path_pattern` and an optional project-relative `relative_path`. Request the body only for the relevant symbol.
- `mcp__serena__find_referencing_symbols` takes the exact `name_path` and definition file's `relative_path`.
- `mcp__serena__get_diagnostics_for_file` takes a source file's `relative_path`. Compare diagnostics before and after changes.

Start with one definition or file. Use forward slashes for paths, limit results with `max_answer_chars` and avoid a full repository dump. Keep edits in Pi's normal editing tools and validate with the project's actual tests. Unity projects still require compilation and EditMode verification.

For C#, check a known cross-file reference. A runtime-only dotnet installation can start Roslyn yet leave the project unloaded. Empty diagnostics under those conditions are inconclusive. The setup guide covers selecting an existing SDK with `--dotnet-root`.

If the tools are absent, use existing code navigation, search and compiler checks. Explain the optional setup in `../../docs/semantic-check.md` relative to this skill directory when relevant. Do not enable servers, install dependencies or change configuration for a read-only task.
