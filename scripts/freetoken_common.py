from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import restore

SERVER_URL = f"http://127.0.0.1:{restore.FREETOKEN_PORT}"
server_process: subprocess.Popen[bytes] | None = None
server_log = None


def available_models() -> list[Path]:
    root = restore.FREETOKEN_MODELS
    if not root.is_dir():
        return []
    candidates: list[Path] = []
    for folder in sorted((path for path in root.iterdir() if path.is_dir()), key=lambda p: p.name.lower()):
        files = [path.name.lower() for path in folder.iterdir() if path.is_file()]
        if complete_model(folder, files):
            candidates.append(folder.resolve())
    return candidates


def complete_model(folder: Path, files: list[str] | None = None) -> bool:
    files = files or [path.name.lower() for path in folder.iterdir() if path.is_file()]
    index = folder / "model.safetensors.index.json"
    if index.is_file():
        try:
            weight_map = json.loads(index.read_text(encoding="utf-8")).get("weight_map", {})
            shards = {folder / name for name in weight_map.values()}
            return (folder / "config.json").is_file() and bool(shards) and all(
                path.is_file() and path.stat().st_size > 0 for path in shards
            )
        except (OSError, ValueError):
            return False
    return "config.json" in files and any(name.endswith((".safetensors", ".ftw")) for name in files)


def installed_runtime() -> Path | None:
    marker = Path(os.environ.get("LOCALAPPDATA", "")) / "FreeToken" / "ft-bin.txt"
    if marker.is_file():
        marked = Path(marker.read_text(encoding="utf-8").strip())
        if marked.is_file():
            return marked.resolve()
    candidates = [
        restore.MANUAL_FREETOKEN / "ft.exe",
        *restore.MANUAL_FREETOKEN.glob("**/ft.exe"),
        Path(os.environ.get("LOCALAPPDATA", "")) / "FreeToken" / "venv" / "Scripts" / "ft.exe",
    ]
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    for folder in (local_app_data / "Programs" / "FreeToken", local_app_data / "FreeToken"):
        if folder.is_dir():
            candidates.extend(folder.glob("**/ft.exe"))
    found = shutil.which("ft.exe") or shutil.which("ft")
    if found:
        candidates.append(Path(found))
    return next((path.resolve() for path in candidates if path.is_file()), None)


def runtime() -> Path:
    executable = installed_runtime()
    if executable:
        return executable
    installer = restore.MANUAL_FREETOKEN / "FreeToken-Setup-win-x64.exe"
    if not installer.is_file():
        restore.download(
            "https://github.com/FlashML-org/FreeToken-Web/releases/download/beta/FreeToken-Setup-win-x64.exe",
            installer,
        )
    desktop_root = Path(os.environ.get("LOCALAPPDATA", "")) / "FreeToken Desktop"
    install_script = desktop_root / "engine" / "install.ps1"
    if not install_script.is_file():
        print(f"Installing the official FreeToken Desktop package: {installer}")
        subprocess.run([str(installer), "/S"], check=True)
    if not install_script.is_file():
        raise RuntimeError(f"FreeToken engine installer was not found after Desktop setup: {install_script}")
    runtime_wheel = next(restore.MANUAL_FREETOKEN.glob("freetoken-*.whl"), None)
    kernel_wheel = next(restore.MANUAL_FREETOKEN.glob("freetoken_kernel_cache-*.whl"), None)
    if runtime_wheel and kernel_wheel:
        wheel_source, kernel_source = str(runtime_wheel.resolve()), str(kernel_wheel.resolve())
        print("Using downloaded FreeToken wheels from the repository cache.")
    else:
        with urllib.request.urlopen(
            "https://github.com/FlashML-org/FreeToken-Web/releases/download/beta/engine-win_amd64.json",
            timeout=60,
        ) as response:
            manifest = json.load(response)
        wheel_source = manifest["runtime"]["url"]
        kernel_source = manifest["kernel_cache"]["url"]
    print("Installing the official FreeToken Windows engine (this downloads CUDA/PyTorch dependencies once)...")
    install_env = os.environ.copy()
    install_env.setdefault("UV_HTTP_RETRIES", "999")
    install_env.setdefault("UV_HTTP_TIMEOUT", "45")
    subprocess.run([
        "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(install_script),
        "-Wheel", wheel_source, "-KernelCacheWheel", kernel_source,
    ], check=True, env=install_env)
    return runtime_after_install()


def runtime_after_install() -> Path:
    executable = installed_runtime()
    if executable:
        return executable
    found = shutil.which("ft.exe") or shutil.which("ft")
    if found:
        return Path(found).resolve()
    local_app_data = Path(os.environ.get("LOCALAPPDATA", ""))
    roots = [local_app_data / "Programs" / "FreeToken", local_app_data / "FreeToken", local_app_data / "FreeToken Desktop"]
    executable = next((path.resolve() for root in roots if root.is_dir() for path in root.glob("**/ft.exe")), None)
    if executable:
        return executable
    raise RuntimeError(
        "FreeToken Desktop was installed but ft.exe was not exposed. Open the Desktop app once, or copy its "
        f"standalone CLI runtime into {restore.MANUAL_FREETOKEN}."
    )


def healthy() -> bool:
    try:
        with urllib.request.urlopen(SERVER_URL + "/health", timeout=2) as response:
            return response.status == 200
    except Exception:
        return False


def served_model() -> str:
    try:
        with urllib.request.urlopen(SERVER_URL + "/v1/models", timeout=2) as response:
            data = json.load(response)
        return str(data.get("data", [{}])[0].get("id", ""))
    except Exception:
        return ""


def start_server(model: Path) -> bool:
    global server_process, server_log
    if healthy():
        active = served_model()
        if active == model.name:
            print(f"[OK] Reusing FreeToken server with {active}")
            return False
        raise RuntimeError(
            f"FreeToken port {restore.FREETOKEN_PORT} is already serving {active or 'another model'}. "
            "Run stop.bat before switching models."
        )

    executable = runtime()
    context = min(int(os.getenv("CTX_SIZE", "8192")), 16384)
    command = [
        str(executable), "serve", "--model", str(model), "--served-model-name", model.name,
        "--host", "127.0.0.1", "--port", str(restore.FREETOKEN_PORT),
        "--max-running-requests", "1", "--max-seq-len-override", str(context),
        "--max-output-tokens", "4096", "--memory-ratio", "0.88",
        "--kv-reserve-tokens", str(min(context, 8192)), "--moe-strategy", "auto",
    ]
    restore.LOGS.mkdir(parents=True, exist_ok=True)
    server_log = (restore.LOGS / "freetoken.log").open("w", encoding="utf-8", errors="replace")
    server_process = subprocess.Popen(command, cwd=executable.parent, stdout=server_log, stderr=subprocess.STDOUT)
    print("Loading the selected FreeToken model", end="", flush=True)
    for _ in range(600):
        if healthy():
            print(f"\n[OK] FreeToken: {SERVER_URL}")
            return True
        if server_process.poll() is not None:
            raise RuntimeError(f"FreeToken exited; see {restore.LOGS / 'freetoken.log'}")
        print(".", end="", flush=True)
        time.sleep(1)
    raise TimeoutError("FreeToken model loading exceeded ten minutes.")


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
