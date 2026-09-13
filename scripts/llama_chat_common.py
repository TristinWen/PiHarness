from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import restore

SERVER_URL = f"http://127.0.0.1:{restore.LLAMA_PORT}"
API_URL = SERVER_URL + "/v1/chat/completions"
MODEL_ALIAS = restore.MODEL_ID
server_process: subprocess.Popen[bytes] | None = None
server_log = None


def available_models() -> tuple[list[Path], list[Path]]:
    files = sorted(restore.MODELS.rglob("*.gguf"), key=lambda path: path.name.lower())
    return (
        [path.resolve() for path in files if not path.name.lower().startswith("mmproj-")],
        [path.resolve() for path in files if path.name.lower().startswith("mmproj-")],
    )


def select(items: list[Path], title: str, *, optional: bool = False) -> Path | None:
    if not items:
        return None
    if len(items) == 1 and not optional:
        return items[0]
    if optional:
        print(f"{title}:\n  [0] None")
    else:
        print(title + ":")
    for index, path in enumerate(items, 1):
        print(f"  [{index}] {path.name}")
    default = "0" if optional else "1"
    try:
        choice = int(input(f"Select (default {default}): ").strip() or default)
    except ValueError:
        choice = int(default)
    return items[choice - 1] if 1 <= choice <= len(items) else None


def selected_models() -> tuple[Path, Path | None]:
    models, projectors = available_models()
    if not models:
        raise RuntimeError(f"No main .gguf model found under {restore.MODELS}")
    use_saved = os.getenv("PIHARNESS_USE_SAVED_SELECTION", os.getenv("QWENHARNESS_USE_SAVED_SELECTION"))
    if use_saved == "1" and restore.MODEL_SELECTION.is_file():
        saved = json.loads(restore.MODEL_SELECTION.read_text(encoding="utf-8"))
        model = Path(saved["model"]).resolve()
        projector = Path(saved["mmproj"]).resolve() if saved.get("mmproj") else None
        if model in models and (projector is None or projector in projectors):
            return model, projector
    model = select(models, "Models")
    projector = projectors[0] if len(projectors) == 1 else select(projectors, "Vision projectors", optional=True)
    assert model
    restore.MODEL_SELECTION.parent.mkdir(parents=True, exist_ok=True)
    restore.MODEL_SELECTION.write_text(
        json.dumps({"model": str(model), "mmproj": str(projector) if projector else ""}, indent=2),
        encoding="utf-8",
    )
    return model, projector


def healthy() -> bool:
    try:
        with urllib.request.urlopen(SERVER_URL + "/health", timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def active_model() -> Path | None:
    try:
        with urllib.request.urlopen(SERVER_URL + "/props", timeout=2) as response:
            value = json.load(response).get("model_path")
            return Path(value).resolve() if value else None
    except Exception:
        return None


def active_configuration() -> tuple[bool, int] | None:
    try:
        with urllib.request.urlopen(SERVER_URL + "/props", timeout=2) as response:
            props = json.load(response)
        vision = bool(props.get("modalities", {}).get("vision"))
        context = int(props.get("default_generation_settings", {}).get("n_ctx", 0))
        return vision, context
    except Exception:
        return None


def stop_owned_server() -> None:
    script = (
        f"$c=Get-NetTCPConnection -LocalPort {restore.LLAMA_PORT} -State Listen -ErrorAction SilentlyContinue; "
        "$p=if($c){Get-CimInstance Win32_Process -Filter ('ProcessId='+$c.OwningProcess)}; "
        f"if(-not $p -or $p.CommandLine -notlike '*{str(ROOT).replace(chr(39), chr(39)*2)}*llama-server*')"
        "{exit 2}; Stop-Process -Id $p.ProcessId -Force"
    )
    result = subprocess.run(["powershell.exe", "-NoProfile", "-Command", script])
    if result.returncode:
        raise RuntimeError(f"Port {restore.LLAMA_PORT} belongs to another program; refusing to stop it.")
    for _ in range(30):
        if not restore.port_open(restore.LLAMA_PORT):
            return
        time.sleep(0.2)
    raise RuntimeError("The previous llama-server did not stop.")


def start_selected_server(model: Path, projector: Path | None) -> bool:
    global server_process, server_log
    if healthy():
        current = active_model()
        configuration = active_configuration()
        expected = (projector is not None, restore.context_size(model))
        if current and current == model and configuration == expected:
            print(f"[OK] Reusing llama-server with {current.name}")
            return False
        print("Switching the shared llama-server to the selected model and settings...")
        stop_owned_server()

    llama = restore.cuda_llama()
    command = [
        str(llama), "--model", str(model), "--alias", MODEL_ALIAS,
        "--host", "127.0.0.1", "--port", str(restore.LLAMA_PORT),
        "--ctx-size", str(restore.context_size(model)), "--parallel", "1",
        "--n-gpu-layers", "99", "--cache-type-k", "q4_0", "--cache-type-v", "q4_0",
        "--flash-attn", "on", "--image-min-tokens", "1024", "--jinja",
        "--reasoning", "off", "--ui", "--context-shift",
    ]
    if projector:
        command[3:3] = ["--mmproj", str(projector)]
    restore.LOGS.mkdir(parents=True, exist_ok=True)
    server_log = (restore.LOGS / "llama-server.log").open("w", encoding="utf-8", errors="replace")
    server_process = subprocess.Popen(command, cwd=llama.parent, stdout=server_log, stderr=subprocess.STDOUT)
    print("Loading the selected model on GPU", end="", flush=True)
    for _ in range(300):
        if healthy():
            print(f"\n[OK] llama-server: {SERVER_URL}")
            return True
        if server_process.poll() is not None:
            raise RuntimeError(f"llama-server exited; see {restore.LOGS / 'llama-server.log'}")
        print(".", end="", flush=True)
        time.sleep(1)
    raise TimeoutError("Model loading exceeded five minutes.")


def cleanup() -> None:
    global server_process, server_log
    if server_process and server_process.poll() is None:
        server_process.terminate()
        try:
            server_process.wait(10)
        except subprocess.TimeoutExpired:
            server_process.kill()
    if server_log:
        server_log.close()
        server_log = None
