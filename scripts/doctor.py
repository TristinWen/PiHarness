"""Report runtime readiness without installing packages or changing services."""
import argparse
import importlib.util
import json
import subprocess
import sys
import time

from piharness.services import service_command
import launch_pi
from piharness import api as platform, hardware


def memory() -> int:
    free_gpu, total_gpu = hardware.gpu_memory()
    free_ram, total_ram = hardware.system_memory()
    print(f"Free GPU {free_gpu} / {total_gpu} MiB | free RAM {free_ram} / {total_ram} MiB")
    return total_gpu


def inspect() -> int:
    errors = []

    def check(name, ok, help_text):
        print("[OK]" if ok else "[CHECK]", name, "" if ok else help_text)
        if not ok:
            errors.append(name)

    print("PiHarness", platform.ROOT)
    total_gpu = memory()
    check("Python", sys.version_info >= (3, 11), "Install Python 3.11")
    check("NVIDIA", total_gpu, "Check nvidia-smi")
    for filename in ("llama-server.exe", "llama-cli.exe", "ggml-cuda.dll"):
        check(filename, (platform.PRISM_LLAMA_DIR / filename).is_file(), "Check llama-prism")
    check("Portable Node", platform.find_node_runtime(), "Run install_pi.bat")
    try:
        launch_pi.git_bash()
    except RuntimeError as error:
        check("Git Bash", False, str(error))
    for folder, package, expected in ((platform.PI_DIR, "@earendil-works/pi-coding-agent", "1.11.0"),
                                      (platform.PI_WEB_DIR, "@agegr/pi-web", "0.25.0")):
        try:
            version = json.loads((folder / "node_modules" / package / "package.json").read_text("utf8"))["version"]
        except (OSError, ValueError, KeyError, TypeError):
            version = "missing"
        check(f"{package} {version}", version == expected, f"Tested version {expected}")
    for name in ("settings.json", "models.json"):
        try:
            launch_pi.read_object(platform.pi_data_dir() / name)
        except (ValueError, OSError) as error:
            check(name, False, str(error))
    for package in ("ddgs", "pypdf", "pypdfium2"):
        if not importlib.util.find_spec(package):
            print(f"[OPTIONAL] {package} not installed")
    models = platform.available_models()
    check("GGUF models", models, str(platform.MODELS))
    for model in models:
        check(model.name, platform.gguf_context_metadata(model), "Check GGUF metadata")
        print("  Matching projectors:", ", ".join(p.name for p in platform.matching_projectors(model)) or "none")
    for port in (18080, 18081, 30141):
        if platform.port_open(port):
            check(f"Listener {port}", subprocess.run(service_command(port)).returncode == 0, "Check port owner")
        else:
            print(f"[FREE] {port}")
    return int(bool(errors))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    status = inspect()
    if args.watch:
        try:
            while True:
                time.sleep(2)
                memory()
        except KeyboardInterrupt:
            pass
    sys.exit(status)
