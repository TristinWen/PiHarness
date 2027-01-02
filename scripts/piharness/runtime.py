from __future__ import annotations

from pathlib import Path
from functools import lru_cache
import hashlib
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import time

from . import config, gguf, listener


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
    """Install the optional search package without writing to the tool's JSON channel."""
    if importlib.util.find_spec("ddgs") is None:
        subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
                        "ddgs>=9,<10"], check=True, stdout=sys.stderr)
        importlib.invalidate_caches()


def port_open(port: int) -> bool:
    import socket
    if listener.port_unused(port):
        return False
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def wait_http(url: str, seconds: int = 180, accepted: tuple[int, ...] = (200,)) -> None:
    import urllib.request
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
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
        (config.MODELS, "main GGUF and mmproj-*.gguf"),
        (config.MANUAL_MODELS, "optional GGUF staging area"),
        (config.PRISM_LLAMA_DIR, "PrismML llama.cpp Windows CUDA runtime"),
        (config.MANUAL_NODE, "official Node.js Windows x64 ZIP"),
        (config.DOWNLOADS, "compatible legacy cache location"),
    ]
    for folder, purpose in locations:
        files, folders = [], []
        if folder.is_dir():
            with os.scandir(folder) as entries:
                for item in entries:
                    if item.is_dir():
                        folders.append(item.name + "/")
                    elif not item.name.startswith(".") and not item.name.lower().endswith(".md") and item.is_file():
                        files.append(f"{item.name} ({item.stat().st_size / 1024**2:.1f} MiB)")
        state = ", ".join(sorted(files, key=str.casefold) + sorted(folders)) or "empty"
        print(f"  {folder}\\\n    purpose: {purpose}\n    found:   {state}")
    installed_llama = config.PRISM_LLAMA_DIR / "llama-server.exe"
    print("Installed runtimes:")
    print(f"  PrismML llama.cpp: {installed_llama if installed_llama.is_file() else 'missing'}")
    node_runtime = find_node_runtime()
    print(f"  Node.js: {node_runtime[0] if node_runtime else 'missing (restored automatically)'}")
    pi_cmd = config.PI_DIR / "node_modules" / ".bin" / "pi.cmd"
    print(f"  Pi Agent: {pi_cmd if pi_cmd.is_file() else 'missing (run install_pi.bat)'}")
    pi_web = find_pi_web_command()
    print(f"  Pi Web: {pi_web or 'missing (run install_pi_web.bat)'}")


def download(url: str, target: Path) -> None:
    import urllib.request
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
    import zipfile
    destination.mkdir(parents=True, exist_ok=True)
    root = destination.resolve()
    with zipfile.ZipFile(archive) as package:
        for member in package.infolist():
            target = (destination / member.filename).resolve()
            if target != root and root not in target.parents:
                raise RuntimeError(f"Unsafe path in archive {archive.name}: {member.filename}")
        package.extractall(destination)


def valid_zip(path: Path, required_name: str | None = None) -> bool:
    import zipfile
    try:
        with zipfile.ZipFile(path) as package:
            if not required_name:
                return True
            wanted = required_name.lower()
            return any(Path(item.filename).name.lower() == wanted for item in package.infolist())
    except (OSError, zipfile.BadZipFile):
        return False


def find_node_runtime() -> tuple[Path, Path] | None:
    # The portable archive has a predictable layout. Search nested installs lazily.
    preferred = config.NODE_DIR / f"node-v{config.NODE_VERSION}-win-x64" / "node.exe"
    from itertools import chain
    for node in chain((preferred,), config.NODE_DIR.rglob("node.exe")):
        npm = node.parent / "npm.cmd"
        npm_cli = node.parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
        if node.is_file() and npm.is_file() and npm_cli.is_file():
            return node.resolve(), npm.resolve()
    return None


def find_pi_web_command() -> Path | None:
    names = ("pi-web.cmd", "pi-web") if os.name == "nt" else ("pi-web", "pi-web.cmd")
    for name in names:
        candidate = config.PI_WEB_DIR / "node_modules" / ".bin" / name
        if candidate.is_file():
            return candidate.resolve()
    return None


def ensure_node_runtime() -> tuple[Path, Path]:
    existing = find_node_runtime()
    if existing:
        return existing
    archives = sorted({*config.MANUAL_NODE.glob("*.zip"), *config.DOWNLOADS.glob("*node*.zip")})
    archive = next((item for item in archives if valid_zip(item, "node.exe")), None)
    if not archive:
        archive = config.DOWNLOADS / f"node-v{config.NODE_VERSION}-win-x64.zip"
        download_verified(f"https://nodejs.org/dist/v{config.NODE_VERSION}/node-v{config.NODE_VERSION}-win-x64.zip", archive, config.NODE_SHA256)
    elif sha256(archive) != config.NODE_SHA256:
        raise RuntimeError(f"Expected the official Node {config.NODE_VERSION} x64 archive. SHA-256 mismatch: {archive}")
    print(f"Installing Node.js runtime from {archive}")
    safe_extract(archive, config.NODE_DIR)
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


def runtime_dir(model: Path | None) -> Path:
    metadata = gguf.gguf_context_metadata(model) if model else None
    if metadata and metadata.get("general.architecture") == "qwen4exp":
        return config.QWEN_LLAMA_DIR
    return config.PRISM_LLAMA_DIR


def llama_executable(name: str, model: Path | None = None) -> Path:
    exe = runtime_dir(model) / name
    if exe.is_file() and (exe.parent / "ggml-cuda.dll").is_file():
        return exe.resolve()
    if exe.parent == config.QWEN_LLAMA_DIR:
        raise RuntimeError(f"Qwen4 needs a llama.cpp build with the qwen4 tokenizer. "
                           f"Install the Windows CUDA runtime in {exe.parent} (see README).")
    raise RuntimeError(f"Missing {name} or ggml-cuda.dll in {exe.parent}")


def cuda_llama(model: Path | None = None) -> Path:
    return llama_executable("llama-server.exe", model)


@lru_cache(maxsize=8)
def _ngram_option(executable, size, modified):
    """Probe only on explicit opt-in. A replaced binary gets a fresh capability check."""
    result = subprocess.run([str(executable), "--help"], cwd=config.ROOT, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8",
                            errors="replace", timeout=15, check=True, creationflags=config.CREATE_NO_WINDOW)
    option = None
    for line in result.stdout.splitlines():
        if line.lstrip().startswith("-"):
            match = re.search(r"(?<!\S)--(spec-type|speculative-type)(?=[\s=]|$)", line)
            option = match.group(0) if match else None
        if option and re.search(r"\bngram-simple\b", line):
            return option
    return None


def speculative_args(executable, mode):
    if mode == "off":
        return []
    info = Path(executable).stat()
    try:
        option = _ngram_option(executable, info.st_size, info.st_mtime_ns)
    except (OSError, subprocess.SubprocessError) as error:
        raise RuntimeError("Cannot check speculative decoding support. Set PIHARNESS_SPECULATIVE=off.") from error
    if not option:
        raise RuntimeError("This runtime does not advertise ngram-simple. Set PIHARNESS_SPECULATIVE=off.")
    return [option, "ngram-simple"]
