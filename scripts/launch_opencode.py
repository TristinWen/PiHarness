from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

from llama_chat_common import ROOT, selected_models, start_selected_server
import restore


def stop_existing_opencode() -> None:
    if not restore.port_open(restore.OPENCODE_PORT):
        return
    root_pattern = str(ROOT).replace("'", "''")
    script = (
        f"$c=Get-NetTCPConnection -LocalPort {restore.OPENCODE_PORT} -State Listen -ErrorAction SilentlyContinue; "
        "$p=if($c){Get-CimInstance Win32_Process -Filter ('ProcessId='+$c.OwningProcess)}; "
        f"if(-not $p -or ($p.ExecutablePath+' '+$p.CommandLine) -notlike '*{root_pattern}*opencode*'){{exit 2}}; "
        "Stop-Process -Id $p.ProcessId -Force"
    )
    result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script])
    if result.returncode:
        raise RuntimeError(f"Port {restore.OPENCODE_PORT} belongs to another program; refusing to stop it.")
    for _ in range(30):
        if not restore.port_open(restore.OPENCODE_PORT):
            return
        time.sleep(.2)
    raise RuntimeError("The previous OpenCode server did not stop.")


def configure(model_name: str, model_id: str, api_base: str, context_window: int, attachment: bool) -> Path:
    output_limit = 4096 if context_window >= 24576 else 3072 if context_window >= 16384 else 2048
    config = ROOT / ".local" / "opencode.json"
    config.write_text(json.dumps({
        "$schema": "https://opencode.ai/config.json",
        "model": f"local-engine/{model_id}",
        "small_model": f"local-engine/{model_id}",
        "compaction": {
            "auto": True,
            "prune": True,
            "reserved": output_limit,
        },
        "instructions": [str((ROOT / ".opencode" / "qwenharness-instructions.md").resolve())],
        "plugin": [],
        "provider": {
            "local-engine": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "QwenHarness local llama.cpp",
                "options": {
                    "baseURL": api_base,
                    "apiKey": "local-only",
                },
                "models": {
                    model_id: {
                        "name": model_name,
                        "attachment": attachment,
                        "modalities": {
                            "input": ["text", "image"] if attachment else ["text"],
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
        },
    }, indent=2), encoding="utf-8")
    return config


def main() -> None:
    engine = os.getenv("QWENHARNESS_ENGINE", "llama")
    context_window = min(int(os.getenv("CTX_SIZE", str(restore.MAX_CONTEXT_SIZE))), restore.MAX_CONTEXT_SIZE)
    if engine == "freetoken":
        from freetoken_common import start_server
        model = Path(os.environ["FREETOKEN_MODEL"]).resolve()
        start_server(model)
        model_name = model.name
        model_id = os.getenv("QWENHARNESS_MODEL_ID", model.name)
        api_base = f"http://127.0.0.1:{restore.FREETOKEN_PORT}/v1"
        attachment = False
    else:
        model, projector = selected_models()
        start_selected_server(model, projector)
        model_name = model.name
        model_id = restore.MODEL_ID
        api_base = f"http://127.0.0.1:{restore.LLAMA_PORT}/v1"
        attachment = projector is not None
    restore.ensure_python_dependencies()
    opencode = restore.install_opencode()
    config = configure(model_name, model_id, api_base, context_window, attachment)
    env = os.environ.copy()
    env["OPENCODE_CONFIG"] = str(config)
    env["OPENCODE_CONFIG_CONTENT"] = "{}"
    # OpenCode hides its built-in free search for custom providers unless this
    # flag is enabled. The local DDGS plugin remains available under the same
    # tool name and takes precedence, without requiring an API key.
    env["OPENCODE_ENABLE_EXA"] = "1"
    url = f"http://127.0.0.1:{restore.OPENCODE_PORT}/"
    stop_existing_opencode()
    restore.spawn(
        [str(opencode), "serve", "--hostname", "127.0.0.1", "--port", str(restore.OPENCODE_PORT)],
        "opencode.log",
        "opencode-error.log",
        env,
    )
    restore.wait_http(url)
    print(f"OpenCode Web UI ready with {engine} model: {model_name}")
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
