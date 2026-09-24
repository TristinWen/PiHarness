from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from llama_chat_common import ROOT, selected_models, start_selected_server
import restore


def git_bash() -> Path:
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Git" / "bin" / "bash.exe",
    ]
    found = restore.command("bash.exe")
    if found:
        candidates.append(found)
    for candidate in candidates:
        if candidate.is_file() and "windows\\system32" not in str(candidate).lower():
            return candidate.resolve()
    raise RuntimeError("Pi requires Git Bash on Windows. Install Git for Windows, then run start.bat again.")


def configure(model: Path, projector: Path | None, context_window: int) -> Path:
    data = restore.PI_DATA
    data.mkdir(parents=True, exist_ok=True)
    previous_settings: dict = {}
    settings_path = data / "settings.json"
    if settings_path.is_file():
        try:
            previous_settings = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    selected_model_id = restore.model_id(model)
    sampling_params = {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0}
    models = {
        "providers": {
            "piharness": {
                "baseUrl": f"http://127.0.0.1:{restore.LLAMA_PORT}/v1",
                "apiKey": "local-only",
                "api": "openai-completions",
                "compat": {
                    "supportsDeveloperRole": False,
                    # llama.cpp's chat template toggles thinking with
                    # chat_template_kwargs.enable_thinking; it does not use
                    # OpenAI's reasoning_effort field.
                    "supportsReasoningEffort": False,
                    "thinkingFormat": "qwen-chat-template",
                    # llama.cpp accepts a per-request reasoning cap. Pi maps
                    # the selected thinking level through thinkingBudgets.
                    "thinkingTokenBudgetField": "thinking_budget_tokens",
                    "supportsStore": False,
                },
                "models": [{
                    "id": selected_model_id,
                    "name": model.name,
                    # Keep reasoning selectable in Pi; the startup setting
                    # below remains off so it is opt-in per session.
                    "reasoning": True,
                    # Pi merges these fields into the OpenAI-compatible request body.
                    "samplingParams": sampling_params,
                    "input": ["text", "image"] if projector else ["text"],
                    "contextWindow": context_window,
                    "maxTokens": restore.recommended_max_tokens(model, context_window),
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                }],
            }
        }
    }
    installed_packages = [
        package for package in previous_settings.get("packages", [])
        if package != "npm:@ygncode/pi-web@beta"
    ]
    if "npm:pi-mcp-extension" not in installed_packages:
        installed_packages.append("npm:pi-mcp-extension")
    max_tokens = restore.recommended_max_tokens(model, context_window)
    reserve_tokens = min(4096, context_window - 1024)
    keep_recent_tokens = min(4096, max(1024, (context_window - reserve_tokens) // 2))
    settings = {
        "defaultProvider": "piharness",
        "defaultModel": selected_model_id,
        "defaultThinkingLevel": "off",
        # Keep the levels genuinely distinct while reserving at least 1024 of
        # the model's 2048 output tokens for the final answer.
        "thinkingBudgets": {
            "minimal": 128,
            "low": 256,
            "medium": 512,
            "high": 1024,
        },
        # Regular mode leaves mouse selection and scrolling to Windows Terminal.
        # Fullscreen enables all-motion mouse reporting, which can leak raw
        # escape sequences when the terminal and TUI lose synchronization.
        "tuiMode": "regular",
        # Show the model's thinking block when /thinking enables it.
        "hideThinkingBlock": False,
        "quietStartup": False,
        "enableInstallTelemetry": False,
        "defaultTools": ["read", "powershell", "edit", "write", "grep", "find", "ls"],
        "sessionDir": str((data / "sessions").resolve()),
        "shellPath": str(git_bash()),
        "compaction": {
            "enabled": True,
            "reserveTokens": reserve_tokens,
            "keepRecentTokens": keep_recent_tokens,
        },
        "extensions": [str((ROOT / "pi-extensions" / "piharness-tools.ts").resolve())],
        "skills": [str((ROOT / "pi-skills").resolve())],
        "packages": installed_packages,
    }
    (data / "models.json").write_text(json.dumps(models, indent=2), encoding="utf-8")
    settings_path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    (data / "AGENTS.md").write_text(
        """# PiHarness agent rules

- Complete the user's task autonomously. Do not create or require a goal/todo subsystem and do not ask for confirmation merely to continue.
- Treat every absolute target path from the user as authoritative. Never replace it with the current PiHarness directory after compaction.
- PiHarness creates a deterministic durable checkpoint during context compaction. Treat that checkpoint as authoritative: resume its exact next action, inspect only the current target and its end when needed, and never restart completed work. Long tasks may use many focused tool calls without requiring a manual "continue" message.
- Recovery is state-based for every task, not only MCP: after compaction or interruption, first identify (a) the current user objective, (b) verified completed work, (c) the exact remaining work, and (d) the single next action. If the remaining work is empty or cannot be stated precisely, stop and report status instead of exploring, reinstalling, reinitializing, or recreating files.
- Treat successful tool results, tests, committed files, and durable checkpoints as completion evidence. Historical assistant plans and stale "next steps" are not proof that work is still pending. Never repeat an operation merely because its earlier explanation was compacted.
- Keep tool output small: search narrowly, read files in bounded chunks, and persist large intermediate results to disk. Never reread a large PDF or media file from the beginning after compaction.
- When a needed capability is missing, first look for an installed tool, then use a free/open-source package or a small project-local dependency, verify it, and retry the original task. Ask the user only for credentials, paid access, administrator action, or a choice that changes the intended result.
- Free `websearch`, bounded `webfetch`, and cached `document_read` tools are installed. Search only when current external information is needed, fetch only the most relevant pages, and never substitute web content for a local document.
- If a tool returns a result that cannot be interpreted or verified, do not repeat the identical call. Use a materially different validation method when available, or report the concrete limitation and stop.
- If the same shell/PowerShell command fails twice consecutively, the runtime blocks its third identical execution. Inspect the evidence and switch command, tool, parameters, or hypothesis instead of retrying.
- This agent always runs on a native Windows PC. The host OS, processes, filesystem, permissions, path rules, and installed applications are Windows, never Linux.
- The `bash` tool is Git for Windows Bash, which is only a compatibility shell. Its presence does not mean the host is Linux. Do not use Linux-only facilities such as `apt`, `sudo`, `systemctl`, `/home`, or Linux process and permission assumptions.
- For Windows files, processes, services, registry, ports, and permissions, prefer PowerShell-native commands and Windows paths such as `D:\\folder\\file`. Resolve project paths dynamically; never hard-code the drive or installation directory unless the user supplied that exact target.
- If PowerShell must be launched from the Bash tool, wrap the PowerShell program in single quotes so Bash cannot expand PowerShell variables such as `$env:PATH`, `$_`, or `$PID`. Never place PowerShell code containing `$` inside Bash double quotes.
- Do not translate a user-provided Windows path into `/mnt`, `/home`, or another Linux path. Git Bash paths such as `/d/folder` are allowed only for commands intentionally executed by Git Bash itself.
- Before claiming that a file was created, changed, moved, or deleted, verify the exact Windows target path. Preserve unrelated user files and changes.
- Durable files are the source of truth for development work; chat history is not a cache. Write useful work to the target file early instead of composing a complete large artifact only in the response or inside a shell command.
- Never call `write` on a path until you have read that exact path in the current task. If a write is blocked because the path already contains data, immediately read that exact path next; do not retry write and do not inspect an unrelated file. Use focused `edit` operations afterward.
- Do not create scratch inspection scripts, backups, or probes under `.local/pi-data`; it is runtime state, not a development target. Use read/grep on the installed files directly or place intentional temporary code under the workspace.
- For a new large HTML page, program, document, configuration, or other artifact, first use the `write` tool to save the smallest valid scaffold. Then use `edit` for small, logically complete sections and verify each saved section with `read`, `grep`, or a relevant test before continuing.
- Keep every `write` or `edit` content payload below 12,000 characters (preferably below 6,000). The runtime rejects larger mutations. Never generate an entire large file in one tool call when it can be built section by section, and never embed a large source file in a PowerShell or Bash command.
- For tasks with several milestones, save a concise `.piharness-progress.md` checkpoint containing the objective, completed files/sections, verification results, and exact next action. Update it after each milestone and remove it after the task is fully verified unless the user wants to keep it.
- After compaction, interruption, or retry, inspect the existing target files and checkpoint first, then continue from the first incomplete section. Never restart from zero or overwrite verified work merely because earlier chat content is no longer visible.
- `write` is for a new or empty file only. An existing non-empty artifact must never be rewritten from scratch; read it and use focused `edit` operations, even when it appears incomplete after compaction.
""",
        encoding="utf-8",
    )
    # Keep the per-session system prompt compact: the detailed safeguards above
    # are installation documentation, while the runtime only needs their core.
    (data / "AGENTS.md").write_text(
        """# PiHarness agent rules

- Complete tasks autonomously, preserve unrelated files, and verify changes before reporting success.
- This host is native Windows. Use Windows paths and PowerShell for host operations; Git Bash does not make it Linux.
- Honor user-provided absolute paths. Never replace a requested target after context compaction.
- Read existing files before editing them. Use `write` only for new or empty files and focused edits otherwise.
- Keep tool output and mutations small. Search narrowly and do not repeat an unchanged failed command.
- Treat files, tests, tool results, and `.piharness-progress.md` as durable state. Resume incomplete work instead of restarting it.
- Prefer installed tools, then free project-local dependencies. Ask only for credentials, paid access, administrator action, or a material choice.
- `websearch`, `webfetch`, and `document_read` are available; use them only when relevant and verify their results.
""",
        encoding="utf-8",
    )
    return data


def main() -> None:
    pi = restore.PI_DIR / "node_modules" / ".bin" / "pi.cmd"
    if not pi.is_file():
        raise RuntimeError(f"Pi Agent is not installed. Run {ROOT / 'install_pi.bat'} once, then retry.")
    restore.ensure_python_dependencies()
    model, projector = selected_models()
    context_window = restore.context_size(model)
    start_selected_server(model, projector)
    data = configure(model, projector, context_window)
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(data)
    env["PIHARNESS_ROOT"] = str(ROOT)
    node_runtime = restore.find_node_runtime()
    if not node_runtime:
        raise RuntimeError("A complete portable Node.js runtime is required. Run install_pi.bat to repair it.")
    node, _ = node_runtime
    path_key = next((key for key in env if key.lower() == "path"), "PATH")
    env[path_key] = os.pathsep.join([str(node.parent), env.get(path_key, "")])
    print(f"[OK] Pi Agent: {pi}")
    print(f"[OK] Node.js: {node}")
    print(f"[OK] Local model: {model.name} ({context_window} token context)")
    print("Pi runs in the current PiHarness workspace. Use /model to verify the local model.")
    raise SystemExit(subprocess.call(restore.native_command([pi, "--provider", "piharness", "--model", restore.model_id(model)]), cwd=ROOT, env=env))


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
