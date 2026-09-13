from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from llama_chat_common import ROOT, available_models
from freetoken_common import available_models as available_freetoken_models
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


def choose_engine() -> str:
    print("\nInference engine:")
    print("  [1] llama.cpp (GGUF; text + vision)")
    print("  [2] FreeToken (HF/FTW; text-only in this harness)")
    choice = input("Select (default 1): ").strip() or "1"
    if choice not in {"1", "2"}:
        raise RuntimeError("Invalid inference engine.")
    return "llama" if choice == "1" else "freetoken"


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
    restore.print_manual_layout()
    engine = choose_engine()
    if engine == "freetoken":
        ft_models = available_freetoken_models()
        if not ft_models:
            raise RuntimeError(
                f"No FreeToken model found. Put one complete HF/FTW model folder under {restore.FREETOKEN_MODELS}"
            )
        print("\nAvailable FreeToken models:")
        for index, item in enumerate(ft_models, 1):
            total = sum(path.stat().st_size for path in item.rglob("*") if path.is_file()) / 1024**3
            print(f"  [{index}] {item.name}  ({total:.2f} GB)")
        raw = input("Select: ").strip()
        if not raw.isdigit() or not 1 <= int(raw) <= len(ft_models):
            raise RuntimeError("Invalid model selection.")
        model = ft_models[int(raw) - 1]
        ctx = str(min(int(os.getenv("CTX_SIZE", "8192")), 16384))
        print(f"\nSelected model: {model.name}\nContext size: {ctx}")
        print("\nLaunch mode:\n  [1] WebUI chat\n  [2] OpenCode Agent")
        mode = input("Select (default 2): ").strip() or "2"
        env = os.environ.copy()
        env.update({
            "QWENHARNESS_ENGINE": "freetoken", "FREETOKEN_MODEL": str(model),
            "QWENHARNESS_MODEL_ID": model.name, "CTX_SIZE": ctx,
        })
        script = {"1": "launch_freetoken_ui_chat.py", "2": "launch_opencode.py"}.get(mode)
        if not script:
            raise RuntimeError("Invalid launch mode.")
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / script)], cwd=ROOT, env=env))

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

    print("\nLaunch mode:")
    print("  [1] CLI chat")
    print("  [2] llama.cpp web UI")
    print("  [3] OpenCode Agent")
    mode = input("Select (default 3): ").strip() or "3"
    scripts = {"1": "launch_llama_cli_chat.py", "2": "launch_llama_ui_chat.py"}
    env = os.environ.copy()
    env.update({"QWENHARNESS_ENGINE": "llama", "QWENHARNESS_USE_SAVED_SELECTION": "1", "CTX_SIZE": ctx})
    os.environ["CTX_SIZE"] = ctx
    if mode in scripts:
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / scripts[mode])], cwd=ROOT, env=env))
    if mode == "3":
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / "launch_opencode.py")], cwd=ROOT, env=env))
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
