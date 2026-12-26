# Optional Serena language server

In a trusted source workspace, ask Pi a question such as “Which functions call subtotal in billing.py?” or “Find the compiler errors in Checkout.cs.” No slash command is required. On an existing installation with Serena, PiHarness makes `semantic_check` discoverable when it finds source files, project manifests, `src` or `Assets` among the first 256 entries at the project root.

The model chooses when to query definitions, cross-file references or diagnostics. Only the first query starts a server through [Pi's native MCP registration](https://github.com/earendil-works/pi/blob/v1.12.0/packages/coding-agent/docs/extensions.md#mcp-servers). Queries reuse the connection until the session ends or the server has been idle for 120 seconds. Set `PIHARNESS_SERENA_IDLE_SECONDS` to 1–600 to change this interval. Set `PIHARNESS_SERENA=0` to disable automatic registration. An untrusted project, missing runtime, disabled MCP integration or explicit Serena configuration leaves the automatic tool out. Pi can still use file search and project checks.

## One-time installation

For a new machine without [Serena 2.1.0](https://github.com/oraios/serena/releases/tag/v2.1.0), use Python 3.11 and [uv](https://docs.astral.sh/uv/) from the PiHarness directory. This installs the optional package into `.local/serena/env`. Restart PiHarness after installation.

```powershell
py -3.11 scripts/semantic_check.py --install
```

## Optional manual configuration

Only use this if you want Pi to manage a persistent configuration. Existing Serena configurations, including disabled entries, take precedence over automatic connections. This command prepares separate metadata in `.local/serena/projects` and prints a disabled entry for one project.

```powershell
py -3.11 scripts/semantic_check.py --project 'D:\Code\MyProject'
```

1. Merge the printed `mcpServers.serena` entry into the trusted project's `.pi/mcp.json`. For a new file use the entire printed JSON. Preserve any existing servers. The helper does not edit Pi settings. Keep machine-specific absolute paths out of commits. Generate a new entry if either directory moves.
2. Launch Pi in that project and trust it only if you have reviewed it. If Pi is already running, use `/reload`. Open `/mcp` and enable `serena` when needed. The first connection may download the selected language backend.
3. Ask about a specific symbol. The optional `/skill:semantic-check` command shows usage guidance.
4. Disable the server in `/mcp` after use. Pi saves this choice. If left enabled, Pi will start the server again in future sessions for that workspace. Closing Pi stops the stdio connection.

## C# and Unity

Automatic connections check `DOTNET_ROOT`, the executable search path, a portable `dotnet` directory beside PiHarness and the user's `.dotnet` installation. Only the child server receives the selected SDK path. If an SDK is missing, the agent can inspect source files and use available project checks.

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

Run this opt-in test in a separate PowerShell session with Pi and Serena installed. It checks a manual configuration and an isolated automatic session with a scripted model, a real language server and a one-second idle timeout. It also verifies the untrusted and explicitly disabled cases.

```powershell
$env:PIHARNESS_TEST_SERENA='1'
py -3.11 -B -m unittest discover -s tests -p test_semantic_check.py -v
```
