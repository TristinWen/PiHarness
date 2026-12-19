from __future__ import annotations

import hashlib
import ctypes
from functools import lru_cache
import json
import os
import re
import shutil
import struct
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
PRISM_LLAMA_DIR = ROOT / "llama-prism"
DOWNLOADS = LOCAL / "downloads"
MANUAL_LLAMA = DOWNLOADS / "llama.cpp"
MANUAL_MODELS = DOWNLOADS / "models"
MANUAL_NODE = DOWNLOADS / "node"
PI_DIR = LOCAL / "pi"
PI_DATA = LOCAL / "pi-data-bonsai"
PI_WEB_DIR = LOCAL / "pi-web"
NODE_DIR = ROOT / "node-bin"
NODE_VERSION = "24.20.0"
NODE_SHA256 = "6cac9ffbca8f6a47091e4b5c772e0606049c3871cb67d900c0cedde630e545ba"
MODEL_ID = "bonsai-2-27b"
MAX_CONTEXT_SIZE = 262144
DEFAULT_CONTEXT_SIZE = 24576
# Prefer full GPU residency for speed. Server launchers retry with the larger
# fallback margin only when the performance-first attempt cannot allocate.
GPU_FIT_TARGET_MB = 512
GPU_FIT_FALLBACK_TARGET_MB = 2560
LLAMA_PORT = 18080
PI_WEB_PORT = 30141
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


def available_system_memory_mb() -> int:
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
    return int(status.available_physical / 1024**2)


def gpu_free_memory_mb() -> int:
    try:
        result = subprocess.run(
            ["nvidia-smi.exe", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            check=True, capture_output=True, text=True, timeout=10,
        )
        return int(result.stdout.strip().splitlines()[0])
    except (OSError, ValueError, subprocess.SubprocessError, IndexError):
        return 0


def _read_gguf_string(stream) -> str:
    raw_length = stream.read(8)
    if len(raw_length) != 8:
        raise ValueError("truncated GGUF string length")
    length = struct.unpack("<Q", raw_length)[0]
    if length > 16 * 1024 * 1024:
        raise ValueError("unreasonably large GGUF metadata string")
    value = stream.read(length)
    if len(value) != length:
        raise ValueError("truncated GGUF string")
    return value.decode("utf-8")


_GGUF_SCALAR_FORMATS = {
    0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i",
    6: "f", 7: "?", 10: "Q", 11: "q", 12: "d",
}
_GGUF_SCALAR_SIZES = {kind: struct.calcsize("<" + fmt) for kind, fmt in _GGUF_SCALAR_FORMATS.items()}


def _skip_gguf_value(stream, value_type: int) -> None:
    if value_type in _GGUF_SCALAR_SIZES:
        stream.seek(_GGUF_SCALAR_SIZES[value_type], os.SEEK_CUR)
    elif value_type == 8:
        raw_length = stream.read(8)
        if len(raw_length) != 8:
            raise ValueError("truncated GGUF string length")
        stream.seek(struct.unpack("<Q", raw_length)[0], os.SEEK_CUR)
    elif value_type == 9:
        raw = stream.read(12)
        if len(raw) != 12:
            raise ValueError("truncated GGUF array header")
        item_type, count = struct.unpack("<IQ", raw)
        if item_type == 8:
            for _ in range(count):
                raw_length = stream.read(8)
                if len(raw_length) != 8:
                    raise ValueError("truncated GGUF array string length")
                stream.seek(struct.unpack("<Q", raw_length)[0], os.SEEK_CUR)
        elif item_type in _GGUF_SCALAR_SIZES:
            stream.seek(_GGUF_SCALAR_SIZES[item_type] * count, os.SEEK_CUR)
        else:
            raise ValueError("unsupported GGUF array item type")
    else:
        raise ValueError("unsupported GGUF metadata type")


def gguf_context_metadata(model: Path) -> dict[str, int | str] | None:
    """Read the small set of GGUF metadata needed to size a model context."""
    try:
        stat = model.stat()
    except OSError:
        return None
    return _cached_gguf_context_metadata(str(model.resolve()), stat.st_size, stat.st_mtime_ns)


@lru_cache(maxsize=64)
def _cached_gguf_context_metadata(path: str, _size: int, _mtime_ns: int) -> dict[str, int | str] | None:
    try:
        with Path(path).open("rb") as stream:
            header = stream.read(24)
            if len(header) != 24 or header[:4] != b"GGUF":
                return None
            version, _tensor_count, metadata_count = struct.unpack("<IQQ", header[4:])
            if version not in (2, 3) or metadata_count > 100_000:
                return None

            values: dict[str, int | str] = {}
            for _ in range(metadata_count):
                key = _read_gguf_string(stream)
                raw_type = stream.read(4)
                if len(raw_type) != 4:
                    return None
                value_type = struct.unpack("<I", raw_type)[0]
                relevant = (
                    key == "general.architecture"
                    or key.endswith(".context_length")
                    or key.endswith(".embedding_length")
                    or key.endswith(".block_count")
                    or key.endswith(".attention.head_count")
                    or key.endswith(".attention.head_count_kv")
                    or key.endswith(".attention.key_length")
                    or key.endswith(".attention.value_length")
                )
                if relevant and value_type == 8:
                    values[key] = _read_gguf_string(stream)
                elif relevant and value_type in _GGUF_SCALAR_FORMATS:
                    raw = stream.read(_GGUF_SCALAR_SIZES[value_type])
                    if len(raw) != _GGUF_SCALAR_SIZES[value_type]:
                        return None
                    values[key] = struct.unpack("<" + _GGUF_SCALAR_FORMATS[value_type], raw)[0]
                else:
                    _skip_gguf_value(stream, value_type)
            return values
    except (OSError, UnicodeDecodeError, ValueError, struct.error, OverflowError):
        return None


def _model_context_limit(model: Path | None) -> tuple[int, float] | None:
    if not model:
        return None
    metadata = gguf_context_metadata(model)
    if not metadata:
        return None
    architecture = metadata.get("general.architecture")
    if not isinstance(architecture, str):
        return None
    prefix = f"{architecture}."
    context_length = metadata.get(prefix + "context_length")
    if not isinstance(context_length, int) or context_length < 4096:
        return None

    layers = metadata.get(prefix + "block_count")
    embedding = metadata.get(prefix + "embedding_length")
    heads = metadata.get(prefix + "attention.head_count")
    kv_heads = metadata.get(prefix + "attention.head_count_kv", heads)
    key_length = metadata.get(prefix + "attention.key_length")
    value_length = metadata.get(prefix + "attention.value_length")
    if not isinstance(key_length, int) and isinstance(embedding, int) and isinstance(heads, int) and heads:
        key_length = embedding // heads
    if not isinstance(value_length, int):
        value_length = key_length
    if not all(isinstance(value, int) and value > 0 for value in (layers, kv_heads, key_length, value_length)):
        return min(context_length, MAX_CONTEXT_SIZE), 0.0

    # Runtime uses Q4_0 K/V caches (18 bytes per 32 values); include 25% for
    # alignment and backend bookkeeping so the estimate remains conservative.
    bytes_per_token = layers * kv_heads * (key_length + value_length) * (18 / 32) * 1.25
    return min(context_length, MAX_CONTEXT_SIZE), bytes_per_token


def _context_cache_budget_mb(model: Path | None = None, projector: Path | None = None) -> int:
    ram = available_system_memory_mb()
    vram = gpu_free_memory_mb()
    weights = sum(p.stat().st_size for p in (model, projector) if p and p.is_file()) // 1024**2
    if vram:
        # Leave space for compute buffers and the desktop before allocating KV.
        return max(0, min(8192, vram - weights - 768))
    if ram:
        return max(0, min(2048, (ram - weights - 1024) // 4))
    return 512


def recommended_context_size(model: Path | None = None, projector: Path | None = None) -> int:
    model_limit = _model_context_limit(model)
    if model_limit:
        context_limit, bytes_per_token = model_limit
        if bytes_per_token > 0:
            cache_budget_bytes = _context_cache_budget_mb(model, projector) * 1024**2
            estimated_limit = int(cache_budget_bytes / bytes_per_token)
            selected = min(context_limit, estimated_limit)
            if selected < 4096:
                print("[WARN] Estimated KV budget is below 4096 tokens. CPU offload may be required.")
                return 4096
            return selected // 1024 * 1024
        return min(context_limit, DEFAULT_CONTEXT_SIZE)
    if model and is_bonsai_2_27b(model):
        return min(MAX_CONTEXT_SIZE, 49152)
    return DEFAULT_CONTEXT_SIZE


def is_bonsai_2_27b(model: Path) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", model.name.lower())
    return "ternarybonsai227b" in normalized


def model_id(model: Path) -> str:
    if is_bonsai_2_27b(model):
        return MODEL_ID
    stem = re.sub(r"[^a-z0-9]+", "-", model.stem.lower()).strip("-")
    return stem or "local-gguf"


def recommended_max_tokens(model: Path, context_window: int) -> int:
    return min(2048, max(1024, context_window // 8))


def llama_model_args(model: Path) -> list[str]:
    args = ["--reasoning", "off"]
    if is_bonsai_2_27b(model):
        args[:0] = ["--temp", "1.0", "--top-p", "0.95", "--top-k", "20",
                    "--min-p", "0.0", "--image-min-tokens", "1024"]
    return args


def llama_memory_args(fit_target_mb: int | None = None) -> list[str]:
    """Let PrismML fit GPU offload to the memory available at launch time."""
    target = fit_target_mb if fit_target_mb is not None else GPU_FIT_TARGET_MB
    return [
        "--n-gpu-layers", "auto",
        "--fit", "on",
        "--fit-target", str(target),
        "--cache-type-k", "q4_0",
        "--cache-type-v", "q4_0",
        "--flash-attn", "on",
    ]


def llama_full_gpu_args() -> list[str]:
    """Keep every model layer on GPU when the allocation fits."""
    return [
        "--n-gpu-layers", "all",
        "--fit", "off",
        "--cache-type-k", "q4_0",
        "--cache-type-v", "q4_0",
        "--flash-attn", "on",
    ]


def context_size(model: Path | None = None, projector: Path | None = None) -> int:
    override = os.getenv("CTX_SIZE")
    if not override:
        return recommended_context_size(model, projector)
    selected = int(override)
    model_limit = _model_context_limit(model)
    maximum = min(model_limit[0], MAX_CONTEXT_SIZE) if model_limit else MAX_CONTEXT_SIZE
    return min(max(selected, min(4096, maximum)), maximum)


def print_hardware_profile(model: Path | None = None, selected: int | None = None) -> None:
    vram = gpu_memory_mb()
    ram = system_memory_mb()
    selected = selected or context_size(model)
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
        (PRISM_LLAMA_DIR, "PrismML llama.cpp Windows CUDA runtime"),
        (MANUAL_NODE, "official Node.js Windows x64 ZIP"),
        (DOWNLOADS, "compatible legacy cache location"),
    ]
    for folder, purpose in locations:
        files = sorted(
            path for path in folder.glob("*")
            if path.is_file() and not path.name.startswith(".") and path.suffix.lower() != ".md"
        )
        folders = sorted(path.name + "/" for path in folder.iterdir() if path.is_dir()) if folder.is_dir() else []
        state = ", ".join([*(f"{path.name} ({path.stat().st_size / 1024**2:.1f} MiB)" for path in files), *folders]) or "empty"
        print(f"  {folder}\\\n    purpose: {purpose}\n    found:   {state}")
    installed_llama = PRISM_LLAMA_DIR / "llama-server.exe"
    print("Installed runtimes:")
    print(f"  PrismML llama.cpp: {installed_llama if installed_llama.is_file() else 'missing'}")
    node_runtime = find_node_runtime()
    print(f"  Node.js: {node_runtime[0] if node_runtime else 'missing (restored automatically)'}")
    pi_cmd = PI_DIR / "node_modules" / ".bin" / "pi.cmd"
    print(f"  Pi Agent: {pi_cmd if pi_cmd.is_file() else 'missing (run install_pi.bat)'}")
    pi_web = find_pi_web_command()
    print(f"  Pi Web: {pi_web or 'missing (run install_pi_web.bat)'}")


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url}\n       -> {target}")
    partial = target.with_suffix(target.suffix + ".part")
    for attempt in range(1, 4):
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            headers = {"User-Agent": "PiHarness-restore"}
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
        npm_cli = node.parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        if node.is_file() and npm.is_file() and npm_cli.is_file():
            return node.resolve(), npm.resolve()
    return None


def find_pi_web_command() -> Path | None:
    names = ("pi-web.cmd", "pi-web") if os.name == "nt" else ("pi-web", "pi-web.cmd")
    for name in names:
        candidate = PI_WEB_DIR / "node_modules" / ".bin" / name
        if candidate.is_file():
            return candidate.resolve()
    return None


def ensure_node_runtime() -> tuple[Path, Path]:
    existing = find_node_runtime()
    if existing:
        return existing
    archives = sorted({*MANUAL_NODE.glob("*.zip"), *DOWNLOADS.glob("*node*.zip")})
    archive = next((item for item in archives if valid_zip(item, "node.exe")), None)
    if not archive:
        archive = DOWNLOADS / f"node-v{NODE_VERSION}-win-x64.zip"
        download_verified(f"https://nodejs.org/dist/v{NODE_VERSION}/node-v{NODE_VERSION}-win-x64.zip", archive, NODE_SHA256)
    elif sha256(archive) != NODE_SHA256:
        raise RuntimeError(f"Expected the official Node {NODE_VERSION} x64 archive. SHA-256 mismatch: {archive}")
    print(f"Installing Node.js runtime from {archive}")
    safe_extract(archive, NODE_DIR)
    installed = find_node_runtime()
    if not installed:
        raise RuntimeError(f"Node.js archive did not provide node.exe and npm.cmd: {archive}")
    return installed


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


def ensure_default_models(*, download_missing: bool = False) -> None:
    MODELS.mkdir(parents=True, exist_ok=True)
    for staged in MANUAL_MODELS.glob("*.gguf"):
        target = MODELS / staged.name
        if not target.exists():
            print(f"Using manually staged model: {staged}")
            shutil.move(str(staged), target)


def available_models() -> list[Path]:
    """Return launchable main models, excluding vision projector GGUF files."""
    return sorted(
        (path.resolve() for path in MODELS.glob("*.gguf") if valid_gguf(path, projector=False)),
        key=lambda path: path.name.lower(),
    )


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
    # Projectors are commonly named either `mmproj-<model>` or
    # `<model>-mmproj-<precision>`. Exclude both forms from the main-model list.
    is_projector = bool(re.search(r"(?:^|[-_. ])mmproj(?:[-_. ]|$)", path.stem, re.IGNORECASE))
    return is_projector if projector else not is_projector


def model_family(path: Path) -> str:
    normalized = re.sub(r"[^a-z0-9]", "", path.name.lower())
    if is_bonsai_2_27b(path):
        return "ternarybonsai227b"
    if "ornith159b" in normalized:
        return "ornith159b"
    return ""


def projector_matches(model: Path, projector: Path) -> bool:
    family = model_family(model)
    projector_name = re.sub(r"[^a-z0-9]", "", projector.name.lower())
    if family and family in projector_name:
        return True

    # MiniCPM-V GGUF releases commonly use the generic projector filename
    # `mmproj-model-f16.gguf`, which does not contain the model family name.
    # Associate that naming convention specifically with MiniCPM-V 4.7 rather
    # than treating every generic projector as compatible with every model.
    model_stem = model.stem.lower()
    is_minicpm_v47 = bool(re.search(r"minicpm[-_. ]?v[-_. ]?4[-_. ]?7", model_stem))
    is_generic_model_projector = bool(
        re.match(r"^mmproj[-_. ]*model(?:[-_. ]|$)", projector.stem, re.IGNORECASE)
    )
    if is_generic_model_projector:
        return is_minicpm_v47

    # Conventional projector names are `mmproj-<model identity>-<precision>`.
    # Match that identity against the main filename without assuming a fixed
    # catalog of supported model families.
    stem = re.sub(r"^mmproj[-_. ]*", "", projector.stem, flags=re.IGNORECASE)
    tokens = [token.lower() for token in re.findall(r"[a-zA-Z]+\d*[a-zA-Z]*|\d+[a-zA-Z]*", stem)]
    precision = {"bf16", "f16", "fp16", "f32", "fp32", "q4", "q5", "q6", "q8"}
    while tokens and (tokens[-1] in precision or re.fullmatch(r"q\d+[a-z0-9]*", tokens[-1])):
        tokens.pop()
    identity = "".join(tokens)
    model_name = re.sub(r"[^a-z0-9]", "", model.stem.lower())
    return len(identity) >= 4 and identity in model_name


def matching_projectors(model: Path) -> list[Path]:
    projectors = [path.resolve() for path in MODELS.glob("*.gguf") if valid_gguf(path, projector=True)]
    direct_matches = sorted(
        (path for path in projectors if projector_matches(model, path)),
        key=lambda path: path.name.lower(),
    )
    if direct_matches:
        return direct_matches

    # Some GGUF publishers use generic names such as `mmproj-model-f16.gguf`.
    # Pair by elimination only when exactly one main model and one projector
    # remain unmatched; otherwise guessing could attach an incompatible vision
    # encoder to a model.
    models = available_models()
    unmatched_models = [
        candidate for candidate in models
        if not any(projector_matches(candidate, projector) for projector in projectors)
    ]
    unmatched_projectors = [
        projector for projector in projectors
        if not any(projector_matches(candidate, projector) for candidate in models)
    ]
    if (
        len(unmatched_models) == 1
        and unmatched_models[0] == model.resolve()
        and len(unmatched_projectors) == 1
        and re.match(r"^mmproj[-_. ]*model(?:[-_. ]|$)", unmatched_projectors[0].stem, re.I)
    ):
        return unmatched_projectors
    return []


def resolve_models() -> tuple[Path, Path | None]:
    ensure_default_models()
    selected = os.getenv("PIHARNESS_MODEL")
    if selected:
        model = Path(selected).resolve()
    else:
        models = available_models()
        if not models:
            raise RuntimeError(f"No main GGUF model found in {MODELS}")
        model = models[0]
    if not valid_gguf(model, projector=False):
        raise RuntimeError(f"Selected GGUF model is missing or invalid: {model}")
    projector_value = os.getenv("PIHARNESS_MMPROJ")
    projector = Path(projector_value).resolve() if projector_value else None
    if projector and not valid_gguf(projector, projector=True):
        raise RuntimeError(f"Selected vision projector is missing or invalid: {projector}")
    if projector and not projector_matches(model, projector) and projector not in matching_projectors(model):
        raise RuntimeError(f"Vision projector does not match selected model: {projector}")
    return model, projector


def cuda_llama(model: Path | None = None) -> Path:
    exe = PRISM_LLAMA_DIR / "llama-server.exe"
    if exe.is_file() and (PRISM_LLAMA_DIR / "ggml-cuda.dll").is_file():
        return exe.resolve()
    raise RuntimeError(f"Bonsai 2 requires the complete PrismML runtime in {PRISM_LLAMA_DIR}")


def spawn(args: list[str | Path], stdout_name: str, stderr_name: str, env: dict[str, str] | None = None) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    output = (LOGS / stdout_name).open("w", encoding="utf-8")
    error = (LOGS / stderr_name).open("w", encoding="utf-8")
    subprocess.Popen(native_command(args), cwd=ROOT, env=env, stdout=output, stderr=error, creationflags=CREATE_NO_WINDOW)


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
    llama = cuda_llama(model)
    ctx = context_size(model, mmproj)
    print_hardware_profile(model, ctx)

    if not port_open(LLAMA_PORT):
        server_args = [
            llama, "-m", model, "--alias", model_id(model), "--host", "127.0.0.1",
            "--port", str(LLAMA_PORT), "--ctx-size", str(ctx), "--parallel", "1",
            *llama_memory_args(),
            "--jinja", "--ui", *llama_model_args(model),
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
