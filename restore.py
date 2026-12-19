"""Deployment entry point and compatibility API for PiHarness."""
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
from piharness.api import *
from piharness.api import _model_context_limit, _context_cache_budget_mb


def main() -> None:
    for folder in (
        LOCAL, LOGS, DOWNLOADS,
        MANUAL_MODELS, MANUAL_NODE, PI_DIR, PI_DATA, PI_WEB_DIR, MODELS, WORKSPACE,
    ):
        folder.mkdir(parents=True, exist_ok=True)
    print_manual_layout()
    if not command("nvidia-smi.exe"):
        raise RuntimeError("NVIDIA driver was not detected.")
    ensure_python_dependencies()
    node, _ = ensure_node_runtime()
    print(f"Node.js runtime: {node}")
    run(["nvidia-smi.exe", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"])
    ensure_default_models()
    model, mmproj = resolve_models()
    from piharness import services as runtime
    if port_open(LLAMA_PORT):
        if not runtime.healthy():
            raise RuntimeError("Model port is occupied and not ready.")
        subprocess.run(runtime.service_command(), check=True)
        print("Leaving the existing model running. Select a model with start.bat.")
    else:
        selected = runtime.start_selected_server(model, mmproj)
        print_hardware_profile(model, selected)
    try:
        runtime.ensure_proxy()
    except BaseException:
        runtime.cleanup()
        raise

    print("\nRESTORE COMPLETE")
    print(f"llama.cpp: http://127.0.0.1:{LLAMA_PORT}")
    print("llama.cpp UI + memory proxy: http://127.0.0.1:18081")
    print("Pi Agent is the default agent; run install_pi.bat if it is not installed yet.")
    pi_web = find_pi_web_command()
    if pi_web:
        print(f"Pi Web: installed ({pi_web}); launcher URL is http://127.0.0.1:{PI_WEB_PORT}")
    else:
        print("Pi Web: optional and not installed; run install_pi_web.bat to restore it.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\nRESTORE FAILED: {error}", file=sys.stderr)
        print(f"Logs: {LOGS}", file=sys.stderr)
        raise SystemExit(1)
