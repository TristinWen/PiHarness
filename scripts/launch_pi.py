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
    models = {
        "providers": {
            "qwenharness": {
                "baseUrl": f"http://127.0.0.1:{restore.LLAMA_PORT}/v1",
                "apiKey": "local-only",
                "api": "openai-completions",
                "compat": {
                    "supportsDeveloperRole": False,
                    "supportsReasoningEffort": False,
                    "supportsStore": False,
                },
                "models": [{
                    "id": restore.MODEL_ID,
                    "name": model.name,
                    "reasoning": False,
                    # Force Qwen's native chat template to stay out of thinking mode.
                    # samplingParams is merged last by Pi, so this remains effective
                    # even if a session or provider supplies a reasoning preference.
                    "samplingParams": {
                        "chat_template_kwargs": {
                            "enable_thinking": False,
                            "preserve_thinking": False,
                        }
                    },
                    "input": ["text", "image"] if projector else ["text"],
                    "contextWindow": context_window,
                    "maxTokens": min(4096, max(2048, context_window // 6)),
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                }],
            }
        }
    }
    installed_packages = list(previous_settings.get("packages", []))
    pi_web_package = data / "npm" / "node_modules" / "@ygncode" / "pi-web" / "package.json"
    if pi_web_package.is_file() and "npm:@ygncode/pi-web@beta" not in installed_packages:
        installed_packages.append("npm:@ygncode/pi-web@beta")
    settings = {
        "defaultProvider": "qwenharness",
        "defaultModel": restore.MODEL_ID,
        "defaultThinkingLevel": "off",
        "hideThinkingBlock": True,
        "quietStartup": False,
        "enableInstallTelemetry": False,
        "sessionDir": str((data / "sessions").resolve()),
        "shellPath": str(git_bash()),
        "compaction": {
            "enabled": True,
            "reserveTokens": min(6144, max(4096, context_window // 5)),
            "keepRecentTokens": min(8192, max(4096, context_window // 3)),
        },
        "extensions": [str((ROOT / "pi-extensions" / "qwenharness-tools.ts").resolve())],
        "skills": [str((ROOT / "pi-skills").resolve())],
        "packages": installed_packages,
    }
    (data / "models.json").write_text(json.dumps(models, indent=2), encoding="utf-8")
    settings_path.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    (data / "AGENTS.md").write_text(
        """# QwenHarness agent rules

- Complete the user's task autonomously. Do not create or require a goal/todo subsystem and do not ask for confirmation merely to continue.
- Treat every absolute target path from the user as authoritative. Never replace it with the current QwenHarness directory after compaction.
- Before context compaction, preserve the exact objective, constraints, absolute paths, completed work, evidence, and one concrete next action. Resume that next action without rescanning completed inputs.
- Keep tool output small: search narrowly, read files in bounded chunks, and persist large intermediate results to disk. Never reread a large PDF or media file from the beginning after compaction.
- When a needed capability is missing, first look for an installed tool, then use a free/open-source package or a small project-local dependency, verify it, and retry the original task. Ask the user only for credentials, paid access, administrator action, or a choice that changes the intended result.
- Free `websearch`, bounded `webfetch`, and cached `document_read` tools are installed. Search only when current external information is needed, fetch only the most relevant pages, and never substitute web content for a local document.
- If the same shell/PowerShell command fails twice consecutively, the runtime blocks its third identical execution. Inspect the evidence and switch command, tool, parameters, or hypothesis instead of retrying.
- On Windows, use PowerShell-native commands or Git Bash consistently. Preserve unrelated user files and changes.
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
    env["QWENHARNESS_ROOT"] = str(ROOT)
    node_runtime = restore.find_node_runtime()
    if not node_runtime:
        raise RuntimeError("A complete portable Node.js runtime is required. Run install_pi.bat to repair it.")
    node, _ = node_runtime
    path_key = next((key for key in env if key.lower() == "path"), "PATH")
    env[path_key] = str(node.parent) + os.pathsep + env.get(path_key, "")
    print(f"[OK] Pi Agent: {pi}")
    print(f"[OK] Node.js: {node}")
    print(f"[OK] Local model: {model.name} ({context_window} token context)")
    print("Pi runs in the current QwenHarness workspace. Use /model to verify the local model.")
    raise SystemExit(subprocess.call(restore.native_command([pi, "--provider", "qwenharness", "--model", restore.MODEL_ID]), cwd=ROOT, env=env))


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
