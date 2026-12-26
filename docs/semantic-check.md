# Optional Serena language server

Use this for symbol lookup, cross-file references and diagnostics in trusted source trees. The ordinary PiHarness launch does not install Serena or start a server. [Pi's native MCP integration](https://github.com/earendil-works/pi/blob/v1.12.0/packages/coding-agent/docs/mcp.md#control-tool-exposure) supplies the three queries when you opt in. The explicit `/skill:semantic-check` command is a short usage guide. No extra model is required.

## Set up a workspace

From the PiHarness directory, use Python 3.11 and [uv](https://docs.astral.sh/uv/). The first command installs [serena-agent 2.1.0](https://github.com/oraios/serena/releases/tag/v2.1.0) into `.local/serena/env`. The second prepares separate metadata in `.local/serena/projects` and prints a disabled configuration for one existing project.

```powershell
py -3.11 scripts/semantic_check.py --install
py -3.11 scripts/semantic_check.py --project 'D:\Code\MyProject'
```

1. Merge the printed `mcpServers.serena` entry into the trusted project's `.pi/mcp.json`. For a new file use the entire printed JSON. Preserve any existing servers. The helper does not edit Pi settings. Keep machine-specific absolute paths out of commits. Generate a new entry if either directory moves.
2. Launch Pi in that project and trust it only if you have reviewed it. If Pi is already running, use `/reload`. Open `/mcp` and enable `serena` when needed. The first connection may download the selected language backend.
3. Use `/skill:semantic-check` with a question about a specific symbol. For a Python project, for example, ask which functions call `subtotal` in `billing.py`.
4. Disable the server in `/mcp` after use. Pi saves this choice. If left enabled, Pi will start the server again in future sessions for that workspace. Closing Pi stops the stdio connection.

## C# and Unity

[Roslyn](https://github.com/oraios/serena/blob/v2.1.0/docs/02-usage/050_configuration.md) needs the .NET 10 runtime to start. Loading a project also requires a compatible SDK and MSBuild. If `dotnet --list-sdks` is empty, simple symbol lookup may work while reference searches and diagnostics incorrectly return no results. When a suitable SDK is installed elsewhere, pass its root directory, replacing both paths in the example.

```powershell
py -3.11 scripts/semantic_check.py --project 'D:\Code\MyGame' --dotnet-root 'D:\Tools\dotnet'
```

The generated configuration selects that SDK for the Serena subprocess only. It does not install an SDK or change the system PATH. Merge the new entry and reload Pi. Keep Unity's generated solution and project files up to date. Check a known cross-file reference before interpreting empty results. Use actual Unity builds and EditMode tests for validation.

## Scope and requirements

- The entry starts a local Python MCP subprocess and language server. The dashboard, GUI and REPL are disabled. [Serena's classic tools](https://oraios.github.io/serena/01-about/035_tools.html) are restricted to `find_symbol`, `find_referencing_symbols` and `get_diagnostics_for_file`. Pi hides every other operation. Servers and project toolchains still run with your OS permissions.
- Python uses Pyright via uvx on the existing interpreter. The PiHarness portable Node directory should be on PATH, as in Pi's normal launcher. Language backends may fetch dependencies on first use. Each project has its own Serena home, including a separate cache of language servers.
- The configured response budget is 6,000 characters. Narrow the path or symbol when a result exceeds it. A diagnostic is an observation from the active language server. An unavailable server cannot establish that a file is error free.

## Verify locally

Run this opt-in test in a separate PowerShell session with Pi and Serena installed. It creates an isolated Python fixture, loads the disabled entry through Pi, enables only the test connection in memory and checks all three query results without inference.

```powershell
$env:PIHARNESS_TEST_SERENA='1'
py -3.11 -B -m unittest discover -s tests -p test_semantic_check.py -v
```
