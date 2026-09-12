from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from llama_chat_common import ROOT, available_models, start_selected_server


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
        return override
    return "8192" if model.stat().st_size > 6_500_000_000 else "24576"


def harness_url() -> str:
    log = ROOT / ".local" / "logs" / "deepseek-harness.log"
    if log.is_file():
        matches = re.findall(r"http://127\.0\.0\.1:3080/\?token=\S+", log.read_text(encoding="utf-8", errors="replace"))
        if matches:
            return matches[-1]
    return "http://127.0.0.1:3080"


def main() -> None:
    models, projectors = available_models()
    if not models:
        raise RuntimeError(f"No GGUF model found in {ROOT / 'models' / 'source'}")
    model = choose(models, "Available models:")
    projector = matching_projector(model, projectors)
    save_selection(model, projector)
    ctx = context_size(model)
    print(f"\nSelected model: {model.name}")
    print(f"Vision projector: {projector.name if projector else 'OFF (text only)'}")
    print(f"Context size: {ctx}")

    print("\nLaunch mode:")
    print("  [1] CLI chat")
    print("  [2] llama.cpp web UI")
    print("  [3] QwenHarness agent")
    mode = input("Select: ").strip()
    scripts = {"1": "launch_llama_cli_chat.py", "2": "launch_llama_ui_chat.py"}
    env = os.environ.copy()
    env.update({"QWENHARNESS_USE_SAVED_SELECTION": "1", "CTX_SIZE": ctx})
    os.environ["CTX_SIZE"] = ctx
    if mode in scripts:
        raise SystemExit(subprocess.call([sys.executable, str(ROOT / "scripts" / scripts[mode])], cwd=ROOT, env=env))
    if mode != "3":
        raise RuntimeError("Invalid launch mode.")

    start_selected_server(model, projector)
    result = subprocess.run([sys.executable, str(ROOT / "restore.py")], cwd=ROOT, env=env)
    if result.returncode:
        raise RuntimeError("Harness startup failed. Check .local/logs.")
    url = harness_url()
    print(f"Opening: {url}")
    webbrowser.open(url)
    time.sleep(3)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
