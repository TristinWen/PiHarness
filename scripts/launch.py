from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from llama_chat_common import ROOT, available_models
from clean_sessions_auto import main as clean_old_sessions
import restore


def choose(items: list[Path], title: str) -> Path:
    print(f"\n{title}")
    for index, item in enumerate(items, 1):
        size = item.stat().st_size / (1024 ** 3)
        print(f"  [{index}] {item.name}  ({size:.2f} GB)")
    while True:
        raw = input("Select: ").strip()
        if raw.isdigit() and 1 <= int(raw) <= len(items):
            return items[int(raw) - 1]
        print("Invalid selection. Try again.")


def model_family(name: str) -> str:
    if name.lower().startswith("rvn-"):
        return "qwen3.8"
    match = re.search(r"qwen\s*([0-9]+(?:\.[0-9]+)?)", name.lower())
    return f"qwen{match.group(1)}" if match else ""


def matching_projector(model: Path, projectors: list[Path]) -> Path | None:
    family = model_family(model.name)
    matches = [item for item in projectors if family and family in item.name.lower().replace(" ", "")]
    if len(matches) == 1:
        return matches[0]
    return None


def save_selection(model: Path, projector: Path | None) -> None:
    target = ROOT / ".local" / "model-selection.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"model": str(model), "mmproj": str(projector) if projector else ""}, indent=2), encoding="utf-8")


def context_size(model: Path) -> str:
    override = os.getenv("CTX_SIZE")
    if override:
        return str(restore.context_size(model))
    return str(restore.recommended_context_size(model))


def main() -> None:
    print("Cleaning old Pi Agent sessions...")
    try:
        clean_old_sessions()
    except OSError as error:
        print(f"[WARN] Session cleanup failed; startup will continue: {error}")

    restore.print_manual_layout()
    models, projectors = available_models()
    if not models:
        raise RuntimeError(f"No GGUF model found in {ROOT / 'models' / 'source'}")
    model = choose(models, "Available models:")
    projector = matching_projector(model, projectors)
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
    env = os.environ.copy()
    env.update({"PIHARNESS_ENGINE": "llama", "PIHARNESS_USE_SAVED_SELECTION": "1", "CTX_SIZE": ctx})
    os.environ["CTX_SIZE"] = ctx
    if mode == "1":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_pi.py")], cwd=ROOT, env=env))
    if mode == "2":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_pi_web.py")], cwd=ROOT, env=env))
    if mode == "3":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_llama_cli_chat.py")], cwd=ROOT, env=env))
    if mode == "4":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_llama_ui_chat.py")], cwd=ROOT, env=env))
    raise RuntimeError("Invalid launch mode.")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
