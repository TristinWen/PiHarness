from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from llama_chat_common import selected_models

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import restore


def native_cli() -> Path:
    override = os.getenv("LLAMA_CLI_EXE")
    candidates = [Path(override)] if override else []
    candidates.extend(restore.LLAMA_DIR.glob("**/llama-cli.exe"))
    candidates.extend((restore.LOCAL / "llama.cpp").glob("**/llama-cli.exe"))
    for executable in candidates:
        if executable.is_file() and list(executable.parent.glob("*cuda*.dll")):
            return executable.resolve()
    raise RuntimeError("llama-cli.exe is missing from the installed llama.cpp runtime. Run deploy.cmd to repair it.")


def main() -> int:
    model, projector = selected_models()
    executable = native_cli()
    command = [
        str(executable),
        "--model", str(model),
        "--ctx-size", str(restore.context_size(model)),
        "--n-gpu-layers", "99",
        "--cache-type-k", "q4_0",
        "--cache-type-v", "q4_0",
        "--flash-attn", "on",
        "--jinja",
        "--color", "on",
        "--reasoning-effort", "medium",
        *restore.llama_model_args(model),
    ]
    if projector:
        command.extend(["--mmproj", str(projector)])

    print(f"Model: {model.name}")
    print(f"Vision: {projector.name if projector else 'OFF'}")
    print("Starting native llama.cpp CLI. Press Ctrl+C to exit.\n")
    return subprocess.call(command, cwd=executable.parent)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
        raise SystemExit(130)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
