---
name: semantic-check
description: Check a symbol, references or diagnostics in a trusted codebase with the optional Serena language server.
disable-model-invocation: true
---

# Targeted code checks

For a trusted code project, prefer `semantic_check` when available. Use `tool_search` to discover it if needed. Pass a workspace-relative source file as `path`, an `action` of `definition`, `references` or `diagnostics`, and a `symbol` for definitions or references. The first query starts the server. It stops automatically after two minutes of inactivity by default.

For manually managed servers, use the configured MCP tools directly.

- `mcp__serena__find_symbol` takes `name_path_pattern` and an optional project-relative `relative_path`. Request the body only for the relevant symbol.
- `mcp__serena__find_referencing_symbols` takes the exact `name_path` and definition file's `relative_path`.
- `mcp__serena__get_diagnostics_for_file` takes a source file's `relative_path`. Compare diagnostics before and after changes.

Start with one definition or file. Use forward slashes for paths, limit results with `max_answer_chars` and avoid a full repository dump. Keep edits in Pi's normal editing tools and validate with the project's actual tests. Unity projects still require compilation and EditMode verification.

For C#, check a known cross-file reference. A runtime-only dotnet installation can start Roslyn yet leave the project unloaded. Empty diagnostics under those conditions are inconclusive. The setup guide covers selecting an existing SDK with `--dotnet-root`.

If the tools are absent or a server fails to start, continue with file search, reads and compiler checks. Do not enable disabled servers, install dependencies or change configuration for a read-only task.
