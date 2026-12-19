from __future__ import annotations

import subprocess

from piharness import api as platform, hardware, memory, planning
from piharness.config import ROOT
from piharness.runtime import llama_executable, speculative_args
from piharness.services import selected_models


def main() -> int:
    model, projector = selected_models()
    executable = llama_executable("llama-cli.exe")
    ctx = platform.context_size(model, projector)
    policy = planning.InferencePolicy.current()
    gpu = hardware.gpu_memory()
    precision = memory.select_kv(model, projector, ctx, policy.kv, gpu=gpu)
    headroom = planning.pressure(model, projector, ctx, gpu=gpu, precision=precision)
    command = [
        str(executable),
        "--model", str(model),
        "--ctx-size", str(ctx),
        *platform.llama_memory_args(precision=precision),
        *policy.microbatch_args(headroom),
        *speculative_args(executable, policy.speculative),
        "--jinja",
        "--color", "on",
        *platform.llama_model_args(model),
    ]
    if projector:
        command.extend(["--mmproj", str(projector)])

    print(f"Model: {model.name}")
    print(f"Vision: {projector.name if projector else 'OFF'}")
    print("Reasoning: OFF")
    print("Starting native llama.cpp CLI. Press Ctrl+C to exit.\n")
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyboardInterrupt, EOFError):
        print("\nStopped.")
        raise SystemExit(130)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
