from __future__ import annotations

import os
import sys
from pathlib import Path

from piharness import api
from piharness.launcher import LaunchPlan, MODES
from piharness.models import launch_default


available_models = api.available_models


def choose_model(default: Path | None = None) -> Path:
    models = available_models()
    if default and default not in models:
        models.append(default)
    number = str(models.index(default) + 1) if default else ""
    print("\nModel:")
    for index, model in enumerate(models, 1):
        print(f"  [{index}] {model.name}" + (" (default)" if model == default else ""))
    print(f"  [{len(models) + 1}] Browse for another GGUF...")
    while True:
        prompt = f"Select model number (default {number}): " if number else "Select model number: "
        choice = input(prompt).strip() or number
        if choice.isdigit() and 1 <= int(choice) <= len(models):
            return models[int(choice) - 1]
        if choice == str(len(models) + 1):
            selected = api.choose_gguf("Select a GGUF model", api.MODELS)
            if api.valid_gguf(selected, projector=False):
                return selected
            print("No valid model selected.")
            continue
        print("Invalid selection. Try again.")


matching_projectors = api.matching_projectors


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
            selected = api.choose_gguf("Select a compatible mmproj GGUF", model.parent)
            if selected is None:
                continue
            if api.valid_gguf(selected, projector=True):
                return selected
            print("Expected a GGUF with an mmproj filename marker.")
        elif choice.isdecimal() and 2 <= int(choice) < browse:
            return projectors[int(choice) - 2]
        else:
            print("Invalid selection. Try again.")


def main() -> None:
    if sys.argv[1:] == ["--configured"]:
        if os.environ.get("PIHARNESS_MODE") == "openai":
            from piharness.launcher import ensure_runtime
            import launch_pi
            ensure_runtime("1")
            status = launch_pi.run_openai()
            if status:
                input("Press Enter to close...")
            raise SystemExit(status)
        model, projector = api.resolve_models()
        mode = os.environ["PIHARNESS_MODE"]
    elif not sys.argv[1:]:
        api.print_manual_layout()
        api.ensure_default_models()
        default, context = launch_default()
        model = choose_model(default)
        if model == default and context and not (os.getenv("CTX_SIZE") or os.getenv("PIHARNESS_PROFILE")):
            os.environ["CTX_SIZE"] = context
        projector = choose_projector(model)
        print(f"Selected model: {model.name}")
        print(f"Vision projector: {projector.name if projector else 'OFF'}")
        for key, (label, _) in MODES.items():
            print(f"  [{key}] {label}")
        mode = input("Select (default 1): ").strip() or "1"
    else:
        raise ValueError("Unknown launcher arguments")
    status = LaunchPlan(model, projector, mode).run()
    if "--configured" in sys.argv and (mode == "5" or status):
        input("Press Enter to close...")
    raise SystemExit(status)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        if "--configured" in sys.argv:
            input("Press Enter to close...")
        raise SystemExit(1)
