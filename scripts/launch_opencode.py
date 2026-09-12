from __future__ import annotations

import json
import os
import sys
import webbrowser
from pathlib import Path

from llama_chat_common import ROOT, selected_models, start_selected_server
import restore


def configure(model: Path, context_window: int) -> Path:
    output_limit = 4096 if context_window >= 24576 else 3072 if context_window >= 16384 else 2048
    config = ROOT / ".local" / "opencode.json"
    config.write_text(json.dumps({
        "$schema": "https://opencode.ai/config.json",
        "model": f"qwen-local/{restore.MODEL_ID}",
        "small_model": f"qwen-local/{restore.MODEL_ID}",
        "compaction": {
            "auto": True,
            "prune": True,
            "reserved": output_limit,
        },
        "instructions": [str((ROOT / ".opencode" / "qwenharness-instructions.md").resolve())],
        "plugin": [[
            "@prevalentware/opencode-goal-plugin@0.1.48",
            {
                "auto_continue": True,
                "defer_while_tasks_active": True,
                "max_auto_turns": 32,
                "min_continue_interval_seconds": 5,
                "max_turn_time": 600,
                "max_task_block_seconds": 900,
                "max_prompt_failures": 3,
                "default_token_budget": None,
                "max_goal_duration_seconds": 14400,
                "no_progress_token_threshold": 128,
                "max_no_progress_turns": 2,
                "restricted_agents": ["plan"],
                "allow_goal_execution_from_plan": False,
            },
        ]],
        "provider": {
            "qwen-local": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "QwenHarness local llama.cpp",
                "options": {
                    "baseURL": f"http://127.0.0.1:{restore.LLAMA_PORT}/v1",
                    "apiKey": "local-only",
                },
                "models": {
                    restore.MODEL_ID: {
                        "name": model.name,
                        "attachment": True,
                        "modalities": {
                            "input": ["text", "image"],
                            "output": ["text"],
                        },
                        "limit": {"context": context_window, "output": output_limit},
                    }
                },
            }
        },
        "permission": {
            "read": {"*": "allow", "*.pdf": "deny", "*.PDF": "deny"},
            "edit": "allow",
            "bash": {
                "*": "allow",
                "* && *": "deny",
                "* || *": "deny",
                "*pdf*": "deny",
                "*PDF*": "deny",
            },
            "websearch": "allow",
            "webfetch": "allow",
            "document_read": "allow",
            "skill": "allow",
            "task": "deny",
            "todowrite": "deny",
            "lsp": "deny",
            "question": "deny",
            "doom_loop": "deny",
            "external_directory": "allow",
            "create_goal": "allow",
            "get_goal": "allow",
            "get_goal_history": "allow",
            "list_all_goals": "allow",
            "update_goal": "allow",
            "update_goal_status": "allow",
            "update_goal_objective": "allow",
            "clear_goal": "allow",
        },
    }, indent=2), encoding="utf-8")
    return config


def main() -> None:
    model, projector = selected_models()
    if not model:
        raise RuntimeError("No saved model selection found; start from start.bat")
    context_window = min(int(os.getenv("CTX_SIZE", str(restore.MAX_CONTEXT_SIZE))), restore.MAX_CONTEXT_SIZE)
    start_selected_server(model, projector)
    restore.ensure_python_dependencies()
    restore.ensure_opencode_plugins()
    resumed_goal_sessions = restore.migrate_legacy_goal_budgets()
    opencode = restore.install_opencode()
    config = configure(model, context_window)
    env = os.environ.copy()
    env["OPENCODE_CONFIG"] = str(config)
    env["OPENCODE_CONFIG_CONTENT"] = "{}"
    # OpenCode hides its built-in free search for custom providers unless this
    # flag is enabled. The local DDGS plugin remains available under the same
    # tool name and takes precedence, without requiring an API key.
    env["OPENCODE_ENABLE_EXA"] = "1"
    url = f"http://127.0.0.1:{restore.OPENCODE_PORT}/"
    if not restore.port_open(restore.OPENCODE_PORT):
        restore.spawn(
            [str(opencode), "serve", "--hostname", "127.0.0.1", "--port", str(restore.OPENCODE_PORT)],
            "opencode.log",
            "opencode-error.log",
            env,
        )
        restore.wait_http(url)
    for session_id in resumed_goal_sessions:
        if not session_id:
            continue
        restore.spawn(
            [str(opencode), "run", "--attach", url, "--session", session_id,
             "Continue the active Goal from its persisted checkpoint now. Do not ask whether to continue."],
            f"goal-resume-{session_id}.log", f"goal-resume-{session_id}-error.log", env,
        )
        print(f"Resumed legacy-limited Goal in its existing session: {session_id}")
    print(f"OpenCode Web UI ready with local llama.cpp model: {model.name}")
    print(f"OpenCode Web UI: {url}")
    webbrowser.open(url)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
