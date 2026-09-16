from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from llama_chat_common import ROOT, available_models
from clean_sessions_auto import main as clean_old_sessions
import restore


def choose(items: list[Path], title: str) -> Path:
    items = sorted(items, key=lambda item: (item.resolve() != restore.DEFAULT_MODEL.resolve(), item.name.lower()))
    print(f"\n{title}")
    for index, item in enumerate(items, 1):
        size = item.stat().st_size / (1024 ** 3)
        default = " (default)" if item.resolve() == restore.DEFAULT_MODEL.resolve() else ""
        print(f"  [{index}] {item.name}  ({size:.2f} GB){default}")
    while True:
        raw = input("Select (default 1): ").strip() or "1"
        if raw.isdigit() and 1 <= int(raw) <= len(items):
            return items[int(raw) - 1]
        print("Invalid selection. Try again.")


def matching_projector(model: Path, projectors: list[Path]) -> Path | None:
    matches = [item for item in projectors if restore.projector_matches(model, item)]
    if len(matches) == 1:
        return matches[0]
    return None


def choose_projector(model: Path, projectors: list[Path]) -> Path | None:
    projector = matching_projector(model, projectors)
    if not projector:
        print("Vision projector: unavailable for this model")
        return None
    print(f"\nMatching vision projector: {projector.name}")
    print("  [1] Enable vision (recommended for image input)")
    print("  [2] Disable vision (faster loading and more free memory)")
    while True:
        choice = input("Select (default 1): ").strip() or "1"
        if choice == "1":
            return projector
        if choice == "2":
            return None
        print("Invalid selection. Try again.")


def save_selection(model: Path, projector: Path | None) -> None:
    target = ROOT / ".local" / "model-selection.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"model": str(model), "mmproj": str(projector) if projector else ""}, indent=2), encoding="utf-8")


def context_size(model: Path) -> str:
    override = os.getenv("CTX_SIZE")
    if override:
        return str(restore.context_size(model))
    return str(restore.recommended_context_size(model))


def run_installer(script_name: str) -> None:
    script = ROOT / "scripts" / script_name
    print(f"\nMissing runtime detected. Installing with {script.name}...")
    result = subprocess.run(
        [restore.powershell_command(), "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)],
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
    if mode in {"1", "2"}:
        restore.ensure_powershell_runtime()


def ensure_user_model_choice() -> None:
    if restore.DEFAULT_MODEL.is_file():
        return
    print("\nThe default Ornith model is not present in models/source.")
    print("  [1] Download the default model automatically (about 5.8 GB)")
    print("  [2] I will download and place the model manually (default)")
    choice = input("Select (default 2): ").strip() or "2"
    if choice not in {"1", "2"}:
        raise RuntimeError("Invalid model download choice.")
    restore.ensure_default_models(download_missing=choice == "1")


def main() -> None:
    print("Cleaning old Pi Agent sessions...")
    try:
        clean_old_sessions()
    except OSError as error:
        print(f"[WARN] Session cleanup failed; startup will continue: {error}")

    restore.print_manual_layout()
    ensure_user_model_choice()
    models, projectors = available_models()
    if not models:
        raise RuntimeError(f"No GGUF model found in {ROOT / 'models' / 'source'}")
    model = choose(models, "Available models:")
    projector = choose_projector(model, projectors)
    save_selection(model, projector)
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
    llama_reasoning = "off"
    if mode == "3":
        print("\nReasoning mode:")
        print("  [1] Off (default)")
        print("  [2] Low")
        print("  [3] Medium")
        reasoning_choice = input("Select (default 1): ").strip() or "1"
        reasoning_modes = {"1": "off", "2": "low", "3": "medium"}
        if reasoning_choice not in reasoning_modes:
            raise RuntimeError("Invalid reasoning mode.")
        llama_reasoning = reasoning_modes[reasoning_choice]
    ensure_runtime(mode)
    env = os.environ.copy()
    env.update({
        "PIHARNESS_ENGINE": "llama",
        "PIHARNESS_USE_SAVED_SELECTION": "1",
        "PIHARNESS_LLAMA_REASONING": llama_reasoning,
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
