from __future__ import annotations

import hashlib
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LOCAL = ROOT / ".local"
LOGS = LOCAL / "logs"
MODELS = ROOT / "models" / "source"
WORKSPACE = ROOT / "workspace"
LLAMA_DIR = ROOT / "llama-bin"
OPENCODE = LOCAL / "opencode"
OPENCODE_VERSION = "1.18.30"
LLAMA_VERSION = "b10894"
DOWNLOADS = LOCAL / "downloads"
MANUAL_OPENCODE = DOWNLOADS / "opencode"
MANUAL_LLAMA = DOWNLOADS / "llama.cpp"
MANUAL_MODELS = DOWNLOADS / "models"
MANUAL_NODE = DOWNLOADS / "node"
NODE_DIR = ROOT / "node-bin"
NODE_VERSION = "24.20.0"
DEFAULT_MODEL = MODELS / "Qwen3.5-9B-heretic-Q4_K_M.gguf"
DEFAULT_MMPROJ = MODELS / "mmproj-Qwen3.5-9B-heretic-Q8_0.gguf"
DEFAULT_MODEL_URL = "https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/Qwen3.5-9B-heretic-Q4_K_M.gguf?download=true"
DEFAULT_MMPROJ_URL = "https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/mmproj-Qwen3.5-9B-heretic-Q8_0.gguf?download=true"
DEFAULT_MODEL_SHA256 = "5245e9284f3d07139b0425bd0372e9436044a326c7a7347980bf3ad0aa461a4b"
DEFAULT_MMPROJ_SHA256 = "70ddd3ae0ba31ef4260493fa8df507d5f58a90727215a4217c21bce037bd2f67"
MODEL_SELECTION = LOCAL / "model-selection.json"
MODEL_ID = "qwen3.5-9b-heretic-vision"
MAX_CONTEXT_SIZE = 49152
LLAMA_PORT, OPENCODE_PORT = 18080, 4096
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def native_command(args: list[str | Path]) -> list[str]:
    command_line = list(map(str, args))
    if os.name == "nt" and command_line[0].lower().endswith((".cmd", ".bat")):
        return [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/c", *command_line]
    return command_line


def run(args: list[str | Path], *, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess[str]:
    printable = " ".join(map(str, args))
    print(f"> {printable}")
    return subprocess.run(native_command(args), check=check, text=True, capture_output=capture)


def command(name: str) -> Path | None:
    found = shutil.which(name)
    return Path(found).resolve() if found else None


def ensure_python_dependencies() -> None:
    try:
        import ddgs  # noqa: F401
    except ImportError:
        print("Installing the free DuckDuckGo search dependency...")
        run([sys.executable, "-m", "pip", "install", "ddgs>=9,<10"])


def migrate_legacy_goal_budgets() -> list[str]:
    data_home = Path(os.environ.get("XDG_DATA_HOME") or (os.environ.get("APPDATA", "") if os.name == "nt" else Path.home() / ".local" / "share"))
    state_file = data_home / "opencode-goal-plugin" / "goals.json"
    if not state_file.is_file():
        return []
    try:
        state = json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"Warning: could not inspect legacy Goal state: {error}")
        return []
    migration_detail = "Removed the legacy inherited 80000-token budget and resumed automatically."
    migrated_active = [goal for goal in state.get("goals", {}).values()
                       if goal.get("status") == "active"
                       and any(item.get("detail") == migration_detail for item in goal.get("history", []))]
    migrated_active.sort(key=lambda goal: goal.get("createdAt", 0), reverse=True)
    for stale in migrated_active[1:]:
        stale.update({
            "status": "budgetLimited", "tokenBudget": 80000,
            "stopReason": "legacy token budget remains paused; a newer Goal was migrated",
            "budgetWrapupSent": True,
            "lastStatus": "Kept paused because a newer legacy-limited Goal was resumed.",
        })
    migration_state = state.setdefault("qwenHarness", {})
    if migration_state.get("legacy80000Migration") == 1:
        if len(migrated_active) > 1:
            temporary = state_file.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, state_file)
        return []
    candidates = [goal for goal in state.get("goals", {}).values()
                  if goal.get("status") == "budgetLimited" and goal.get("tokenBudget") == 80000
                  and goal.get("closedAt") is None
                  and str(goal.get("stopReason", "")).startswith("token budget reached")]
    candidates.sort(key=lambda goal: goal.get("updatedAt", 0), reverse=True)
    migrated: list[str] = []
    now = int(time.time())
    for goal in candidates[:1]:
        goal.update({
            "status": "active", "tokenBudget": None, "maxAutoTurns": 32,
            "maxDurationSeconds": 14400, "budgetWrapupSent": False,
            "stopReason": None, "updatedAt": now,
            "lastStatus": "Migrated from the legacy inherited 80000-token limit; continuation is active.",
            "awaitingContinuationProgress": False,
        })
        goal.setdefault("history", []).append({
            "type": "resumed",
            "detail": migration_detail,
            "timestamp": now,
        })
        migrated.append(str(goal.get("sessionID", "")))
    migration_state["legacy80000Migration"] = 1
    temporary = state_file.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, state_file)
    if migrated:
        print(f"Migrated and resumed {len(migrated)} Goal(s) from the legacy 80000-token default.")
    return migrated


def port_open(port: int) -> bool:
    import socket
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def gpu_memory_mb() -> int:
    try:
        result = subprocess.run(
            ["nvidia-smi.exe", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            check=True, capture_output=True, text=True, timeout=10,
        )
        return int(result.stdout.strip().splitlines()[0])
    except (OSError, ValueError, subprocess.SubprocessError, IndexError):
        return 0


def system_memory_mb() -> int:
    if os.name != "nt":
        return 0

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong), ("memory_load", ctypes.c_ulong),
            ("total_physical", ctypes.c_ulonglong), ("available_physical", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong), ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong),
            ("available_extended_virtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0
    return int(status.total_physical / 1024**2)


def recommended_context_size(model: Path | None = None) -> int:
    vram = gpu_memory_mb()
    ram = system_memory_mb()
    model_bytes = model.stat().st_size if model and model.is_file() else 0

    if vram >= 15_000 and ram >= 30_000:
        recommended = 49152
    elif vram >= 11_000 and ram >= 23_000:
        recommended = 32768
    elif vram >= 7_500 and ram >= 15_000:
        recommended = 24576
    elif vram >= 5_500 and ram >= 11_000:
        recommended = 16384
    else:
        recommended = 8192

    # Large weights leave less VRAM/RAM headroom for KV cache and vision.
    if model_bytes > 6_500_000_000 and vram < 11_000:
        recommended = min(recommended, 16384)
    return recommended


def context_size(model: Path | None = None) -> int:
    override = os.getenv("CTX_SIZE")
    selected = int(override) if override else recommended_context_size(model)
    return min(max(selected, 4096), MAX_CONTEXT_SIZE)


def print_hardware_profile(model: Path | None = None) -> None:
    vram = gpu_memory_mb()
    ram = system_memory_mb()
    selected = context_size(model)
    source = "CTX_SIZE override" if os.getenv("CTX_SIZE") else "automatic profile"
    print(f"Hardware profile: VRAM {vram or 'unknown'} MiB, RAM {ram or 'unknown'} MiB")
    print(f"Context window: {selected} tokens ({source})")


def wait_http(url: str, seconds: int = 180, accepted: tuple[int, ...] = (200,)) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                if response.status in accepted:
                    return
        except urllib.error.HTTPError as error:
            if error.code in accepted:
                return
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError(f"Service did not become ready: {url}")


def print_manual_layout() -> None:
    print("\nOffline/manual file locations (checked before network downloads):")
    locations = [
        (MODELS, "main GGUF and mmproj-*.gguf"),
        (MANUAL_MODELS, "optional GGUF staging area"),
        (MANUAL_OPENCODE, "opencode.exe or OpenCode Windows x64 ZIP"),
        (MANUAL_LLAMA, "llama.cpp Windows CUDA ZIP archive(s)"),
        (MANUAL_NODE, "official Node.js Windows x64 ZIP"),
        (DOWNLOADS, "compatible legacy cache location"),
    ]
    for folder, purpose in locations:
        files = sorted(
            path for path in folder.glob("*")
            if path.is_file() and not path.name.startswith(".") and path.suffix.lower() != ".md"
        )
        state = ", ".join(f"{path.name} ({path.stat().st_size / 1024**2:.1f} MiB)" for path in files) or "empty"
        print(f"  {folder}\\\n    purpose: {purpose}\n    found:   {state}")
    installed_opencode = OPENCODE / "opencode.exe"
    installed_llama = next(iter(LLAMA_DIR.glob("**/llama-server.exe")), None) if LLAMA_DIR.exists() else None
    print("Installed runtimes:")
    print(f"  OpenCode: {installed_opencode if installed_opencode.is_file() else 'missing'}")
    print(f"  llama.cpp: {installed_llama or 'missing'}")


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url}\n       -> {target}")
    partial = target.with_suffix(target.suffix + ".part")
    for attempt in range(1, 4):
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            headers = {"User-Agent": "QwenHarness-restore"}
            if offset:
                headers["Range"] = f"bytes={offset}-"
                print(f"Resuming cached partial download at {offset / 1024**2:.1f} MiB...")
            request = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(request, timeout=60) as source:
                if offset and source.status != 206:
                    offset = 0
                mode = "ab" if offset else "wb"
                remaining = int(source.headers.get("Content-Length", "0"))
                total = offset + remaining
                completed = offset
                last_report = -1
                with partial.open(mode) as output:
                    while True:
                        block = source.read(1024 * 1024)
                        if not block:
                            break
                        output.write(block)
                        completed += len(block)
                        percent = int(completed * 100 / total) if total else 0
                        if percent >= last_report + 2 or completed == total:
                            suffix = f" / {total / 1024**2:.1f} MiB ({percent}%)" if total else ""
                            print(f"  {completed / 1024**2:.1f} MiB{suffix}", flush=True)
                            last_report = percent
            partial.replace(target)
            return
        except Exception as error:
            if attempt == 3:
                raise RuntimeError(
                    f"Download failed after 3 attempts: {error}\n"
                    f"Download it manually into {target.parent} and run deployment again."
                ) from error
            print(f"Download interrupted; keeping partial file and retrying ({attempt}/3): {error}")
            time.sleep(attempt * 2)


def safe_extract(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as package:
        for member in package.infolist():
            target = (destination / member.filename).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError(f"Unsafe path in archive {archive.name}: {member.filename}")
        package.extractall(destination)


def valid_zip(path: Path, required_name: str | None = None) -> bool:
    try:
        with zipfile.ZipFile(path) as package:
            names = [Path(name).name.lower() for name in package.namelist()]
        return not required_name or required_name.lower() in names
    except (OSError, zipfile.BadZipFile):
        return False


def find_node_runtime() -> tuple[Path, Path] | None:
    candidates = list(NODE_DIR.glob("**/node.exe")) if NODE_DIR.exists() else []
    global_node = command("node.exe")
    if global_node:
        candidates.append(global_node)
    for node in candidates:
        npm = node.parent / "npm.cmd"
        if node.is_file() and npm.is_file():
            return node.resolve(), npm.resolve()
    return None


def ensure_node_runtime() -> tuple[Path, Path]:
    existing = find_node_runtime()
    if existing:
        return existing
    archives = sorted({*MANUAL_NODE.glob("*.zip"), *DOWNLOADS.glob("*node*.zip")})
    archive = next((item for item in archives if valid_zip(item, "node.exe")), None)
    if not archive:
        archive = DOWNLOADS / f"node-v{NODE_VERSION}-win-x64.zip"
        download(f"https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-win-x64.zip", archive)
    print(f"Installing Node.js runtime from {archive}")
    safe_extract(archive, NODE_DIR)
    installed = find_node_runtime()
    if not installed:
        raise RuntimeError(f"Node.js archive did not provide node.exe and npm.cmd: {archive}")
    return installed


def ensure_opencode_plugins() -> None:
    installed = ROOT / ".opencode" / "node_modules" / "@prevalentware" / "opencode-goal-plugin" / "dist" / "server.js"
    if installed.is_file():
        return
    _, npm = ensure_node_runtime()
    print("Installing pinned OpenCode plugin dependencies...")
    run([npm, "--prefix", ROOT / ".opencode", "ci", "--no-audit", "--no-fund"], check=True)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def download_verified(url: str, target: Path, expected_sha256: str) -> None:
    download(url, target)
    print(f"Verifying {target.name}...")
    actual = sha256(target)
    if actual.lower() != expected_sha256.lower():
        target.unlink(missing_ok=True)
        raise RuntimeError(f"SHA-256 verification failed for {target.name}: {actual}")


def ensure_default_models() -> None:
    for staged in MANUAL_MODELS.glob("*.gguf"):
        target = MODELS / staged.name
        if not target.exists():
            print(f"Using manually staged model: {staged}")
            shutil.move(str(staged), target)
    main_models = [path for path in MODELS.rglob("*.gguf") if not path.name.lower().startswith("mmproj-")]
    if not main_models:
        print("No local model found; downloading the verified default Qwen3.5 model.")
        download_verified(DEFAULT_MODEL_URL, DEFAULT_MODEL, DEFAULT_MODEL_SHA256)
    if DEFAULT_MODEL.is_file() and not DEFAULT_MMPROJ.is_file():
        print("Default vision projector is missing; downloading it.")
        download_verified(DEFAULT_MMPROJ_URL, DEFAULT_MMPROJ, DEFAULT_MMPROJ_SHA256)


def choose_gguf(title: str, initial: Path) -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
        window = tk.Tk()
        window.withdraw()
        window.attributes("-topmost", True)
        selected = filedialog.askopenfilename(
            title=title,
            initialdir=str(initial if initial.is_dir() else ROOT),
            filetypes=(("GGUF models", "*.gguf"), ("All files", "*.*")),
        )
        window.destroy()
        return Path(selected).resolve() if selected else None
    except Exception as error:
        print(f"File picker unavailable: {error}")
        entered = input(f"{title}\nPaste the full path, or press Enter to cancel: ").strip().strip('"')
        return Path(entered).expanduser().resolve() if entered else None


def valid_gguf(path: Path | None, *, projector: bool) -> bool:
    if not path or not path.is_file() or path.suffix.lower() != ".gguf":
        return False
    is_projector = path.name.lower().startswith("mmproj-")
    return is_projector if projector else not is_projector


def model_family(path: Path) -> str:
    if path.name.lower().startswith("rvn-"):
        return "qwen3.8"
    match = re.search(r"qwen\s*([0-9]+(?:\.[0-9]+)?)", path.name.lower())
    return f"qwen{match.group(1)}" if match else ""


def resolve_models() -> tuple[Path, Path | None]:
    saved: dict[str, str] = {}
    if MODEL_SELECTION.is_file():
        try:
            saved = json.loads(MODEL_SELECTION.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"Ignoring invalid model selection: {MODEL_SELECTION}")

    model_candidates = []
    mmproj_candidates = []
    if os.getenv("LLAMA_MODEL"):
        model_candidates.append(Path(os.environ["LLAMA_MODEL"]))
    if os.getenv("LLAMA_MMPROJ"):
        mmproj_candidates.append(Path(os.environ["LLAMA_MMPROJ"]))
    if saved.get("model"):
        model_candidates.append(Path(saved["model"]))
    if saved.get("mmproj"):
        mmproj_candidates.append(Path(saved["mmproj"]))
    model_candidates.append(DEFAULT_MODEL)
    mmproj_candidates.append(DEFAULT_MMPROJ)

    model = next((path.resolve() for path in model_candidates if valid_gguf(path, projector=False)), None)
    if not model:
        model = choose_gguf("Select the main GGUF model", MODELS)
    if not valid_gguf(model, projector=False):
        raise RuntimeError("A main GGUF model was not selected (its name must not start with mmproj-).")
    family = model_family(model)
    mmproj = next((
        path.resolve() for path in mmproj_candidates
        if valid_gguf(path, projector=True) and family and family in path.name.lower().replace(" ", "")
    ), None)

    MODEL_SELECTION.parent.mkdir(parents=True, exist_ok=True)
    MODEL_SELECTION.write_text(
        json.dumps({"model": str(model), "mmproj": str(mmproj) if mmproj else ""}, indent=2), encoding="utf-8"
    )
    print(f"Main model: {model}\nVision projector: {mmproj or 'OFF'}")
    return model, mmproj


def cuda_llama() -> Path:
    candidates = []
    candidates.extend(LLAMA_DIR.glob("**/llama-server.exe"))
    candidates.extend((LOCAL / "llama.cpp").glob("**/llama-server.exe"))
    if os.getenv("LLAMA_SERVER_EXE"):
        candidates.append(Path(os.environ["LLAMA_SERVER_EXE"]))
    if command("llama-server.exe"):
        candidates.append(command("llama-server.exe"))
    for exe in candidates:
        if exe and exe.is_file() and list(exe.parent.glob("*cuda*.dll")):
            return exe.resolve()

    cached_archives = sorted({
        *DOWNLOADS.glob("*llama*.zip"),
        *DOWNLOADS.glob("*cudart*.zip"),
        *MANUAL_LLAMA.glob("*.zip"),
    })
    usable_archives = [archive for archive in cached_archives if valid_zip(archive)]
    if usable_archives:
        print("Using cached/manual llama.cpp archive(s):")
        for archive in usable_archives:
            print(f"  {archive}")
            safe_extract(archive, LLAMA_DIR)
        extracted = next((
            exe.resolve() for exe in LLAMA_DIR.glob("**/llama-server.exe")
            if list(exe.parent.glob("*cuda*.dll"))
        ), None)
        if extracted:
            return extracted
        print("Cached archive(s) did not contain a complete CUDA llama-server runtime.")

    print(f"CUDA llama.cpp is missing; downloading pinned official build {LLAMA_VERSION}.")
    asset_names = [
        f"llama-{LLAMA_VERSION}-bin-win-cuda-12.4-x64.zip",
        "cudart-llama-bin-win-cuda-12.4-x64.zip",
    ]
    for asset_name in asset_names:
        archive = DOWNLOADS / asset_name
        if not valid_zip(archive):
            download(
                f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_VERSION}/{asset_name}",
                archive,
            )
        if not valid_zip(archive):
            raise RuntimeError(f"Downloaded llama.cpp archive is invalid: {archive}")
        safe_extract(archive, LLAMA_DIR)
    return cuda_llama()


def install_opencode() -> Path:
    opencode = OPENCODE / "opencode.exe"
    if opencode.exists() and opencode.stat().st_size > 100_000:
        return opencode

    manual_executables = [
        MANUAL_OPENCODE / "opencode.exe",
        DOWNLOADS / "opencode.exe",
        *MANUAL_OPENCODE.glob("**/opencode.exe"),
    ]
    manual_executable = next((path for path in manual_executables if path.is_file() and path.stat().st_size > 100_000), None)
    if manual_executable:
        print(f"Using manually downloaded OpenCode executable: {manual_executable}")
        OPENCODE.mkdir(parents=True, exist_ok=True)
        shutil.copy2(manual_executable, opencode)
        return opencode

    cached_archives = sorted({
        *MANUAL_OPENCODE.glob("*.zip"),
        *DOWNLOADS.glob("*opencode*.zip"),
    })
    archive = next((path for path in cached_archives if valid_zip(path, "opencode.exe")), None)
    if archive:
        print(f"Using manually downloaded OpenCode archive: {archive}")
        OPENCODE.mkdir(parents=True, exist_ok=True)
        safe_extract(archive, OPENCODE)
        candidates = list(OPENCODE.rglob("opencode.exe"))
        if candidates and candidates[0] != opencode:
            shutil.copy2(candidates[0], opencode)
        if opencode.is_file() and opencode.stat().st_size > 100_000:
            return opencode

    print(f"No valid local OpenCode executable/archive found under {MANUAL_OPENCODE} or {DOWNLOADS}.")
    url = (
        f"https://github.com/anomalyco/opencode/releases/download/v{OPENCODE_VERSION}/"
        "opencode-windows-x64.zip"
    )
    archive = LOCAL / "downloads" / "opencode-windows-x64.zip"
    if not valid_zip(archive, "opencode.exe"):
        download(url, archive)
    if not valid_zip(archive, "opencode.exe"):
        raise RuntimeError(f"Downloaded OpenCode archive is invalid: {archive}")
    OPENCODE.mkdir(parents=True, exist_ok=True)
    safe_extract(archive, OPENCODE)
    candidates = list(OPENCODE.rglob("opencode.exe"))
    if not candidates:
        raise RuntimeError("OpenCode archive did not contain opencode.exe")
    if candidates[0] != opencode:
        shutil.copy2(candidates[0], opencode)
    return opencode


def spawn(args: list[str | Path], stdout_name: str, stderr_name: str, env: dict[str, str] | None = None) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    output = (LOGS / stdout_name).open("w", encoding="utf-8")
    error = (LOGS / stderr_name).open("w", encoding="utf-8")
    subprocess.Popen(native_command(args), cwd=ROOT, env=env, stdout=output, stderr=error, creationflags=CREATE_NO_WINDOW)


def main() -> None:
    for folder in (
        LOCAL, LOGS, DOWNLOADS, MANUAL_OPENCODE, MANUAL_LLAMA,
        MANUAL_MODELS, MANUAL_NODE, MODELS, WORKSPACE,
    ):
        folder.mkdir(parents=True, exist_ok=True)
    print_manual_layout()
    if not command("nvidia-smi.exe"):
        raise RuntimeError("NVIDIA driver was not detected.")
    ensure_python_dependencies()
    ensure_opencode_plugins()
    run(["nvidia-smi.exe", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"])
    ensure_default_models()
    llama = cuda_llama()
    model, mmproj = resolve_models()
    print_hardware_profile(model)
    opencode = install_opencode()

    if not port_open(LLAMA_PORT):
        server_args = [
            llama, "-m", model, "--alias", MODEL_ID, "--host", "127.0.0.1",
            "--port", str(LLAMA_PORT), "--ctx-size", str(context_size(model)), "--parallel", "1", "--n-gpu-layers", "99",
            "--cache-type-k", "q4_0", "--cache-type-v", "q4_0", "--flash-attn", "on",
            "--image-min-tokens", "1024", "--jinja", "--reasoning", "off", "--ui", "--context-shift",
        ]
        if mmproj:
            server_args[3:3] = ["--mmproj", mmproj]
        spawn(server_args, "llama-server.log", "llama-server-error.log")
    wait_http(f"http://127.0.0.1:{LLAMA_PORT}/health")

    if not port_open(18081):
        spawn([sys.executable, ROOT / "scripts" / "llama_ui_proxy.py"], "llama-ui-proxy.log", "llama-ui-proxy-error.log")
    wait_http("http://127.0.0.1:18081/proxy-health")

    print("\nRESTORE COMPLETE")
    print(f"llama.cpp: http://127.0.0.1:{LLAMA_PORT}")
    print("llama.cpp UI + memory proxy: http://127.0.0.1:18081")
    print(f"OpenCode: {opencode}")
    print(f"OpenCode Web UI: http://127.0.0.1:{OPENCODE_PORT}")
    print("OpenCode is configured as the default agent; start.bat opens its Web UI by default.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\nRESTORE FAILED: {error}", file=sys.stderr)
        print(f"Logs: {LOGS}", file=sys.stderr)
        raise SystemExit(1)
