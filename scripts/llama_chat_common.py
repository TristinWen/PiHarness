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
server_process: subprocess.Popen[bytes] | None = None
server_log = None


def selected_models() -> tuple[Path, Path | None]:
    return restore.resolve_models()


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

    llama = restore.cuda_llama(model)
    command = [
        str(llama), "--model", str(model), "--alias", restore.model_id(model),
        "--host", "127.0.0.1", "--port", str(restore.LLAMA_PORT),
        "--ctx-size", str(restore.context_size(model)), "--parallel", "1",
        "--n-gpu-layers", "99", "--cache-type-k", "q4_0", "--cache-type-v", "q4_0",
        "--flash-attn", "on", "--jinja", "--ui",
        *restore.llama_model_args(model),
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
