from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from llama_chat_common import ROOT
import restore


def available_models() -> list[Path]:
    return sorted(
        (path.resolve() for path in restore.MODELS.glob("*.gguf") if restore.valid_gguf(path, projector=False)),
        key=lambda path: (path != restore.DEFAULT_MODEL.resolve(), path.name.lower()),
    )


def choose_model() -> Path:
    models = available_models()
    if not models:
        raise RuntimeError(f"No GGUF model found in {restore.MODELS}")
    print("\nModel:")
    for index, model in enumerate(models, 1):
        suffix = " (default)" if model == restore.DEFAULT_MODEL.resolve() else ""
        print(f"  [{index}] {model.name}{suffix}")
    print(f"  [{len(models) + 1}] Browse for another GGUF...")
    while True:
        choice = input("Select (default 1): ").strip() or "1"
        if choice.isdigit() and 1 <= int(choice) <= len(models):
            return models[int(choice) - 1]
        if choice == str(len(models) + 1):
            selected = restore.choose_gguf("Select a GGUF model", restore.MODELS)
            if restore.valid_gguf(selected, projector=False):
                return selected
            print("No valid model selected.")
            continue
        print("Invalid selection. Try again.")


def matching_projectors(model: Path) -> list[Path]:
    projectors = [path.resolve() for path in restore.MODELS.glob("*.gguf") if restore.valid_gguf(path, projector=True)]
    return sorted(
        (path for path in projectors if restore.projector_matches(model, path)),
        key=lambda path: path.name.lower(),
    )


def choose_projector(model: Path) -> Path | None:
    projectors = matching_projectors(model)
    if not projectors:
        print("Vision projector unavailable for this model.")
        return None
    print("\nVision:")
    print(f"  [1] Enable vision with {projectors[0].name}")
    print("  [2] Disable vision (faster loading and more free memory)")
    default = "2"
    while True:
        choice = input(f"Select (default {default}): ").strip() or default
        if choice == "1":
            return projectors[0]
        if choice == "2":
            return None
        print("Invalid selection. Try again.")


def context_size(model: Path) -> str:
    override = os.getenv("CTX_SIZE")
    if override:
        return str(restore.context_size(model))
    return str(restore.recommended_context_size(model))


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
    ctx = context_size(model)
    restore.print_hardware_profile(model)
    print(f"\nSelected model: {model.name}")
    print(f"Vision projector: {projector.name if projector else 'OFF (text only)'}")
    print(f"Context size: {ctx}")

    print("\nRun mode:")
    print("  [1] Pi Agent CLI (recommended)")
    print("  [2] Pi Agent Web")
    print("  [3] Llama CLI")
    print("  [4] Llama Web")
    mode = input("Select (default 1): ").strip() or "1"
    if mode not in {"1", "2", "3", "4"}:
        raise RuntimeError("Invalid launch mode.")
    ensure_runtime(mode)
    env = os.environ.copy()
    env.update({
        "PIHARNESS_ENGINE": "llama",
        "PIHARNESS_MODEL": str(model),
        "PIHARNESS_MMPROJ": str(projector) if projector else "",
        "PIHARNESS_VISION": "1" if projector else "0",
        "CTX_SIZE": ctx,
    })
    os.environ["CTX_SIZE"] = ctx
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
