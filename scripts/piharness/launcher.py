"""Shared model selection and process dispatch for all front ends."""
from dataclasses import dataclass
import os
from pathlib import Path
import subprocess
import sys

from . import api, config, models, planning, runtime
from .config import ROOT

MODES = {
    "1": ("Pi Agent CLI", "launch_pi.py"),
    "2": ("Pi Agent Web", "launch_pi_web.py"),
    "3": ("Llama CLI", "launch_llama_cli_chat.py"),
    "4": ("Llama Web", "launch_llama_ui_chat.py"),
    "5": ("Benchmark", None),
    "6": ("Background API", "launch_background.py"),
    "7": ("System tray", "launch_background.py"),
}


def run_entrypoint(main, *, pause_on_error: bool = False) -> None:
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        if pause_on_error:
            input("Press Enter to close...")
        raise SystemExit(1)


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
    if mode not in {"1", "2"}:
        return
    pi_command = config.PI_DIR / "node_modules" / ".bin" / "pi.cmd"
    node_ready = runtime.find_node_runtime() is not None
    if not node_ready or not pi_command.is_file():
        run_installer("install_pi.ps1")
    if mode == "2" and runtime.find_pi_web_command() is None:
        run_installer("install_pi_web.ps1")


@dataclass(frozen=True)
class LaunchPlan:
    model: Path
    projector: Path | None
    mode: str

    def environment(self) -> dict[str, str]:
        if self.mode not in MODES:
            raise ValueError("Invalid launch mode")
        if not models.valid_gguf(self.model, projector=False):
            raise ValueError(f"Invalid model: {self.model}")
        if self.projector and not models.valid_gguf(self.projector, projector=True):
            raise ValueError(f"Invalid projector: {self.projector}")
        manual = self.projector and models.requires_manual_pair(self.model, self.projector)
        return dict(os.environ, PIHARNESS_MODEL=str(self.model.resolve()),
                    PIHARNESS_MMPROJ=str(self.projector.resolve()) if self.projector else "",
                    PIHARNESS_VISION="1" if self.projector else "0", PIHARNESS_MANUAL_PAIR="1" if manual else "0",
                    PIHARNESS_MODE=self.mode)

    def run(self) -> int:
        env = self.environment()
        label, entry = MODES[self.mode]
        if entry is None:
            from . import benchmark
            benchmark.run(self.model, self.projector)
            return 0
        ensure_runtime(self.mode)
        context = planning.planned_context(self.model, self.projector)
        api.print_hardware_profile(self.model, context)
        print(f"Starting {label} with {self.model.name}", flush=True)
        env.pop("PIHARNESS_PLANNED_PROFILE", None)
        if not env.get("CTX_SIZE"):
            env["PIHARNESS_PLANNED_PROFILE"] = env.get("PIHARNESS_PROFILE", "balanced").lower()
        automatic = env.get("PIHARNESS_PLANNED_PROFILE") == "balanced"
        env.update(PIHARNESS_AUTO_CTX="1" if automatic else "0", CTX_SIZE=str(context))
        return subprocess.call([sys.executable, str(ROOT / "scripts" / entry)], cwd=ROOT, env=env)
