from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from llama_chat_common import selected_models

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import restore


def native_cli(model: Path) -> Path:
    executable = restore.PRISM_LLAMA_DIR / "llama-cli.exe"
    if executable.is_file() and (executable.parent / "ggml-cuda.dll").is_file():
        return executable.resolve()
    raise RuntimeError(f"Bonsai 2 requires the complete PrismML runtime in {restore.PRISM_LLAMA_DIR}")


def main() -> int:
    model, projector = selected_models()
    executable = native_cli(model)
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
        *restore.llama_model_args(model),
    ]
    if projector:
        command.extend(["--mmproj", str(projector)])

    print(f"Model: {model.name}")
    print(f"Vision: {projector.name if projector else 'OFF'}")
    print("Reasoning: OFF")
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
