from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from llama_chat_common import ROOT
import restore
import benchmark


def available_models() -> list[Path]:
    return restore.available_models()


def choose_model() -> Path:
    models = available_models()
    print("\nModel:")
    for index, model in enumerate(models, 1):
        print(f"  [{index}] {model.name}")
    print(f"  [{len(models) + 1}] Browse for another GGUF...")
    while True:
        choice = input("Select model number: ").strip()
        if choice.isdigit() and 1 <= int(choice) <= len(models):
            return models[int(choice) - 1]
        if choice == str(len(models) + 1):
            selected = restore.choose_gguf("Select a GGUF model", restore.MODELS)
            if restore.valid_gguf(selected, projector=False):
                return selected
            print("No valid model selected.")
            continue
        print("Invalid selection. Try again.")


matching_projectors = restore.matching_projectors


def choose_projector(model: Path) -> Path | None:
    projectors = matching_projectors(model)
    print("\nVision:")
    print("  [1] Off (text only, default)")
    for index, projector in enumerate(projectors, 2):
        print(f"  [{index}] On ({projector.name})")
    browse = len(projectors) + 2
    print(f"  [{browse}] Select a projector manually...")
    while True:
        choice = input("Select (default 1): ").strip() or "1"
        if choice == "1":
            return None
        if choice == str(browse):
            selected = restore.choose_gguf("Select a compatible mmproj GGUF", model.parent)
            if selected is None:
                continue
            if restore.valid_gguf(selected, projector=True):
                return selected
            print("Expected a GGUF with an mmproj filename marker.")
        elif choice.isdecimal() and 2 <= int(choice) < browse:
            return projectors[int(choice) - 2]
        else:
            print("Invalid selection. Try again.")


def run_installer(script_name: str) -> None:
    script = ROOT / "scripts" / script_name
    print(f"\nMissing runtime detected. Installing with {script.name}...")
    result = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
        cwd=ROOT,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Automatic installation failed ({script.name}, exit {result.returncode}).")


def ensure_runtime(mode: str) -> None:
    pi_command = restore.PI_DIR / "node_modules" / ".bin" / "pi.cmd"
    node_ready = restore.find_node_runtime() is not None
    if mode in {"1", "2"} and (not node_ready or not pi_command.is_file()):
        run_installer("install_pi.ps1")
    if mode == "2" and restore.find_pi_web_command() is None:
        run_installer("install_pi_web.ps1")


def main() -> None:
    restore.print_manual_layout()
    restore.ensure_default_models()
    model = choose_model()
    projector = choose_projector(model)
    ctx = str(benchmark.planned_context(model, projector))
    restore.print_hardware_profile(model, int(ctx))
    print(f"\nSelected model: {model.name}")
    print(f"Vision projector: {projector.name if projector else 'OFF (text only)'}")
    print(f"Context size: {ctx}")

    print("\nRun mode:")
    print("  [1] Pi Agent CLI (recommended)")
    print("  [2] Pi Agent Web")
    print("  [3] Llama CLI")
    print("  [4] Llama Web")
    print("  [5] Benchmark selected model")
    mode = input("Select (default 1): ").strip() or "1"
    if mode == "5":
        benchmark.run(model, projector)
        return
    if mode not in {"1", "2", "3", "4"}:
        raise RuntimeError("Invalid launch mode.")
    ensure_runtime(mode)
    env = os.environ.copy()
    env.update({
        "PIHARNESS_ENGINE": "llama",
        "PIHARNESS_MODEL": str(model),
        "PIHARNESS_MANUAL_PAIR": "1" if projector and projector not in matching_projectors(model) else "0",
        "PIHARNESS_MMPROJ": str(projector) if projector else "",
        "PIHARNESS_VISION": "1" if projector else "0",
        "PIHARNESS_AUTO_CTX": "0" if os.getenv("CTX_SIZE") or os.getenv("PIHARNESS_PROFILE") else "1",
        "CTX_SIZE": ctx,
    })
    if mode == "1":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_pi.py")], cwd=ROOT, env=env))
    if mode == "2":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_pi_web.py")], cwd=ROOT, env=env))
    if mode == "3":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_llama_cli_chat.py")], cwd=ROOT, env=env))
    if mode == "4":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_llama_ui_chat.py")], cwd=ROOT, env=env))
    raise RuntimeError("Unsupported launch mode.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
