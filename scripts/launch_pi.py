from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from piharness.config import atomic_write
from piharness.services import ROOT, cleanup, selected_models, start_selected_server
from piharness import api as platform


BASE_TOOLS = ["read", "powershell", "edit", "write", "grep", "find", "ls"]


def native_tools(settings: dict) -> dict:
    """Migrate only PiHarness defaults. Never expand a user's tool selection."""
    builtins = platform.PI_DIR / "node_modules/@earendil-works/pi-coding-agent/dist/extensions"
    tools = settings.get("defaultTools", BASE_TOOLS)
    if tools in (BASE_TOOLS, BASE_TOOLS + ["codemode"], BASE_TOOLS + ["codemode", "tool_search"]):
        tools = BASE_TOOLS.copy()
        if (builtins / "codemode/index.js").is_file():
            tools.append("codemode")
            if (builtins / "tool-search/index.js").is_file():
                tools.append("tool_search")
    obsolete = ["npm:@ygncode/pi-web@beta"]
    if (builtins / "mcp/index.js").is_file():
        obsolete.append("npm:pi-mcp-extension")
    return {
        "defaultTools": tools,
        "packages": [p for p in settings.get("packages", []) if p not in obsolete],
    }


def agent_tools(data: Path, settings: dict) -> dict:
    """Use the shared, offline install via Pi's local package loader."""
    result = native_tools(settings)
    packages = result["packages"]
    modules = platform.PI_DIR.parent / "agent-tools" / "node_modules"
    for name in ("pi-shell-jobs", "pi-file-diff"):
        folder = modules / name
        # Use portable relative paths where possible, including nested workspaces.
        try:
            source = Path(os.path.relpath(folder, data)).as_posix()
        except ValueError:  # Different Windows drives
            source = str(folder)
        packages[:] = [p for p in packages if p != source]
        if not (folder / "src/index.ts").is_file():
            continue
        if name == "pi-shell-jobs" and result["defaultTools"] not in (
                [*BASE_TOOLS, "codemode"], [*BASE_TOOLS, "codemode", "tool_search"]):
            continue  # This extension exposes commands even with a read-only defaultTools list.
        sources = [p.get("source") if isinstance(p, dict) else p for p in packages]
        if any(s == source or str(s).split("@", 1)[0] == "npm:" + name for s in sources):
            continue  # Keep a user's pinned version or Pi resource filters.
        if name == "pi-file-diff" and not (data / "file-diff.json").exists():
            save_config(data / "file-diff.json", {
                "bashTracking": "off",
                "ignore": [".local", "node-bin", "models", "Library", "Temp", "Logs", "obj"],
            })
        packages.append(source)
    return result


def self_update_command() -> list[str]:
    """Pi owns release discovery. Only activation needs our portable installer."""
    return ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(ROOT / "scripts/install_pi.ps1"), "-PiVersion", "{version}"]


def git_bash() -> Path:
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git" / "bin" / "bash.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Git" / "bin" / "bash.exe",
    ]
    found = platform.command("bash.exe")
    if found:
        candidates.append(found)
    for candidate in candidates:
        if candidate.is_file() and "windows\\system32" not in str(candidate).lower():
            return candidate.resolve()
    raise RuntimeError("Pi requires Git Bash on Windows. Install Git for Windows, then run start.bat again.")


def read_object(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as exc:
        raise ValueError(f"Invalid JSON in {path}. Original left intact.") from exc
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}")
    return value


def save_config(path: Path, value: dict) -> None:
    content = json.dumps(value, indent=2).encode()
    if path.exists():
        original = path.read_bytes()
        if original == content:
            return
        atomic_write(path.with_suffix(".json.bak"), original)
    atomic_write(path, content)


def configure(model: Path, projector: Path | None, context_window: int) -> Path:
    data = platform.pi_data_dir()
    data.mkdir(parents=True, exist_ok=True)
    settings_path = data / "settings.json"
    models_path = data / "models.json"
    previous_settings = read_object(settings_path)
    previous_models = read_object(models_path)
    previous_provider = previous_models.get("providers", {}).get("piharness")
    old_entries = previous_provider.get("models") if isinstance(previous_provider, dict) else None
    old_limit = None
    if isinstance(old_entries, list) and old_entries and isinstance(old_entries[0], dict):
        old_limit = old_entries[0].get("maxTokens")
    selected_model_id = platform.model_id(model)
    max_tokens = platform.recommended_max_tokens(model, context_window)
    sampling_params = {"temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0}
    models = {
        "providers": {
            "piharness": {
                "baseUrl": f"http://127.0.0.1:{platform.LLAMA_PORT}/v1",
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
                    "maxTokens": max_tokens,
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                }],
            }
        }
    }
    if platform.is_bonsai_27b(model):
        sampling_params.update(temperature=0.7, top_p=0.8, presence_penalty=1.5, repeat_penalty=1.0)
    reserve_tokens = min(context_window // 2, max(4096, max_tokens + 2048))
    keep_recent_tokens = min(4096, max(1, (context_window - reserve_tokens) // 2))
    settings = {
        "defaultProvider": "piharness",
        "defaultModel": selected_model_id,
        "defaultThinkingLevel": "off",
        # Keep the levels genuinely distinct while reserving at least 1024 of
        # a 2048-token baseline for the final answer.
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
        "selfUpdateCommand": self_update_command(),
        "sessionDir": shared_session_dir(),
        "shellPath": str(git_bash()),
        "compaction": {
            "enabled": True,
            "reserveTokens": reserve_tokens,
            "keepRecentTokens": keep_recent_tokens,
        },
        "extensions": [str((ROOT / "pi-extensions" / "piharness-tools.ts").resolve())],
        "skills": [str((ROOT / "pi-skills").resolve())],
    }
    previous_models.setdefault("providers", {}).update(models["providers"])
    for key in ("extensions", "skills"):
        items = previous_settings.get(key, [])
        if settings[key][0] not in items:
            items = [*items, *settings[key]]
        settings[key] = items
    merged = settings | previous_settings | agent_tools(data, previous_settings)
    merged["sessionDir"] = settings["sessionDir"]
    shell = merged["shellPath"]
    if isinstance(shell, str) and Path(shell).is_absolute() and not Path(shell).exists():
        merged["shellPath"] = settings["shellPath"]
    for key in ("defaultProvider", "defaultModel", "extensions", "skills"):
        merged[key] = settings[key]
    previous_compaction = previous_settings.get("compaction", {})
    merged["compaction"] = previous_compaction | settings["compaction"]
    if "enabled" in previous_compaction:
        merged["compaction"]["enabled"] = previous_compaction["enabled"]
    # Keep at least half the output for the final answer, including at 4K context.
    defaults = settings["thinkingBudgets"]
    scaled = {key: value * max_tokens // 2048 for key, value in defaults.items()}
    prior = previous_settings.get("thinkingBudgets", {})
    # Recognize defaults from the previous window, including sub-4K and intermediate sizes.
    old_scaled = ({key: value * old_limit // 2048 for key, value in defaults.items()}
                  if isinstance(old_limit, int) else {})
    if prior in ({}, defaults, old_scaled, {key: value // 2 for key, value in defaults.items()}):
        merged["thinkingBudgets"] = scaled
    else:
        merged["thinkingBudgets"] = {key: min(value, max_tokens // 2) if isinstance(value, int) else value
                                     for key, value in prior.items()}
    save_config(models_path, previous_models)
    save_config(settings_path, merged)
    rules = data / "AGENTS.md"
    if rules.exists():
        return data
    rules.write_text(
        """# PiHarness agent rules

- Complete tasks autonomously, preserve unrelated files, and verify changes before reporting success.
- This host is native Windows. Use Windows paths and PowerShell for host operations; Git Bash does not make it Linux.
- Honor user-provided absolute paths. Never replace a requested target after context compaction.
- Read existing files before editing them. Use `write` only for new or empty files and focused edits otherwise.
- Keep tool output and mutations small. Search narrowly and do not repeat an unchanged failed command.
- Treat files, tests, tool results, and `.piharness-progress.md` as durable state. Resume incomplete work instead of restarting it.
- Prefer installed tools, then free project-local dependencies. Ask only for credentials, paid access, administrator action, or a material choice.
- `websearch`, `webfetch`, `document_read`, and `knowledge_search` are available; use them only when relevant and verify their results.
""",
        encoding="utf-8",
    )
    return data


def shared_session_dir() -> str:
    # Pi filters this flat store by the cwd in each session header.
    return str((ROOT / ".local" / "sessions").resolve())


def run_openai() -> int:
    from piharness import openai_login

    use_env = os.environ.get("PIHARNESS_OPENAI_ENV") == "1"
    if use_env and not os.environ.get("OPENAI_API_KEY", "").strip():
        raise RuntimeError("OPENAI_API_KEY is missing. Restart Control Center after setting it.")
    if not use_env and not openai_login.location().is_file():
        raise RuntimeError("Set your OpenAI API key in Control Center first.")
    data = platform.pi_data_dir() / "openai"
    data.mkdir(parents=True, exist_ok=True)
    auth = read_object(data / "auth.json")
    # A stored credential takes precedence over Pi's environment fallback.
    if use_env:
        if "openai" in auth:
            if auth["openai"] != openai_login.credential():
                raise RuntimeError("Existing Pi OpenAI login conflicts with environment authentication.")
            del auth["openai"]
            atomic_write(data / "auth.json", json.dumps(auth, indent=2).encode())
    else:
        auth["openai"] = openai_login.credential()
        atomic_write(data / "auth.json", json.dumps(auth, indent=2).encode())
    settings = read_object(data / "settings.json")
    defaults = {
        "shellPath": str(git_bash()),
        "extensions": [str(ROOT / "pi-extensions" / "piharness-tools.ts")],
        "skills": [str(ROOT / "pi-skills")],
        "selfUpdateCommand": self_update_command(),
        "enableInstallTelemetry": False,
    }
    settings["sessionDir"] = shared_session_dir()
    save_config(data / "settings.json", defaults | settings | agent_tools(data, settings))
    print(f"[OK] OpenAI / {openai_login.MODEL}  (/model to switch)")
    return run_cli(data, "openai", openai_login.MODEL)


def main() -> None:
    pi = platform.PI_DIR / "node_modules" / ".bin" / "pi.cmd"
    if not pi.is_file():
        raise RuntimeError(f"Pi Agent is not installed. Run {ROOT / 'install_pi.bat'} once, then retry.")
    platform.pi_workspace()
    model, projector = selected_models()
    context_window = start_selected_server(model, projector)
    try:
        data = configure(model, projector, context_window)
    except BaseException:
        cleanup()
        raise
    print(f"[OK] Local model: {model.name} ({context_window} token context)")
    print("Pi runs in the current PiHarness workspace. Use /model to verify the local model.")
    raise SystemExit(run_cli(data, "piharness", platform.model_id(model)))


def pi_environment(data: Path):
    """Use the same portable Node, Pi and workspace for CLI and Web."""
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(data)
    env["PI_CODING_AGENT_SESSION_DIR"] = shared_session_dir()
    env["PIHARNESS_ROOT"] = str(platform.pi_workspace())
    node_runtime = platform.find_node_runtime()
    if not node_runtime:
        raise RuntimeError("A complete portable Node.js runtime is required. Run install_pi.bat to repair it.")
    node, _ = node_runtime
    path_key = next((key for key in env if key.lower() == "path"), "PATH")
    pi_bin = platform.PI_DIR / "node_modules" / ".bin"
    env[path_key] = os.pathsep.join([str(node.parent), str(pi_bin), env.get(path_key, "")])
    return env, node, pi_bin


def run_cli(data: Path, provider: str, model_id: str) -> int:
    env, node, pi_bin = pi_environment(data)
    pi = pi_bin / "pi.cmd"
    if provider == "openai":
        if env.pop("PIHARNESS_OPENAI_ENV", None) != "1":
            env.pop("OPENAI_API_KEY", None)
        for key in ("OPENAI_BASE_URL", "PIHARNESS_MODE"):
            env.pop(key, None)
    print(f"[OK] Pi Agent: {pi}")
    print(f"[OK] Node.js: {node}")
    print("Project handoff · /handoff save [next step] | /handoff show | /handoff resume | /handoff clear")
    args = [pi, "--provider", provider, "--model", model_id]
    if env.pop("PIHARNESS_TEMP_SESSION", None) == "1":
        args.append("--no-session")
        print("[OK] Temporary Pi session. Chat history will not be saved.")
    return subprocess.call(platform.native_command(args),
                           cwd=Path(env["PIHARNESS_ROOT"]), env=env)


if __name__ == "__main__":
    from piharness.launcher import run_entrypoint
    run_entrypoint(main)
