from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from llama_chat_common import ROOT
import restore


def choose_projector() -> Path | None:
    projector = restore.DEFAULT_MMPROJ
    if not projector.is_file():
        print(f"Vision projector unavailable: {projector}")
        return None
    print(f"\nMatching vision projector: {projector.name}")
    print("  [1] Enable vision (recommended for image input)")
    print("  [2] Disable vision (faster loading and more free memory)")
    default = "2"
    while True:
        choice = input(f"Select (default {default}): ").strip() or default
        if choice == "1":
            return projector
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
    model = restore.DEFAULT_MODEL
    projector = choose_projector()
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
