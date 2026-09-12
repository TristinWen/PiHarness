from __future__ import annotations

import hashlib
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
HARNESS = LOCAL / "harness"
DSH_HOME = LOCAL / "harness-home"
DEFAULT_MODEL = MODELS / "Qwen3.5-9B-heretic-Q4_K_M.gguf"
DEFAULT_MMPROJ = MODELS / "mmproj-Qwen3.5-9B-heretic-Q8_0.gguf"
DEFAULT_MODEL_URL = "https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/Qwen3.5-9B-heretic-Q4_K_M.gguf?download=true"
DEFAULT_MMPROJ_URL = "https://huggingface.co/FadedRedStar/Qwen3.5-9B-heretic-GGUF/resolve/main/mmproj-Qwen3.5-9B-heretic-Q8_0.gguf?download=true"
DEFAULT_MODEL_SHA256 = "5245e9284f3d07139b0425bd0372e9436044a326c7a7347980bf3ad0aa461a4b"
DEFAULT_MMPROJ_SHA256 = "70ddd3ae0ba31ef4260493fa8df507d5f58a90727215a4217c21bce037bd2f67"
MODEL_SELECTION = LOCAL / "model-selection.json"
MODEL_ID = "qwen3.5-9b-heretic-vision"
LLAMA_PORT, HARNESS_PORT = 18080, 3080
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


def port_open(port: int) -> bool:
    import socket
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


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


def download(url: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url}\n       -> {target}")
    partial = target.with_suffix(target.suffix + ".part")
    for attempt in range(1, 4):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "QwenHarness-restore"})
            with urllib.request.urlopen(request, timeout=60) as source, partial.open("wb") as output:
                shutil.copyfileobj(source, output, 1024 * 1024)
            partial.replace(target)
            return
        except Exception:
            partial.unlink(missing_ok=True)
            if attempt == 3:
                raise
            print(f"Download interrupted; retrying ({attempt}/3)...")
            time.sleep(attempt * 2)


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

    print("CUDA llama.cpp is missing; downloading an official CUDA 12.4 build.")
    request = urllib.request.Request(
        "https://api.github.com/repos/ggml-org/llama.cpp/releases?per_page=10",
        headers={"User-Agent": "QwenHarness-restore"},
    )
    releases = json.load(urllib.request.urlopen(request))
    assets = next(
        (release["assets"] for release in releases if any("bin-win-cuda-12.4-x64.zip" in a["name"] for a in release["assets"])),
        None,
    )
    if not assets:
        raise RuntimeError("No official llama.cpp CUDA 12.4 Windows release was found.")
    selected = [a for a in assets if "bin-win-cuda-12.4-x64.zip" in a["name"]]
    if len(selected) < 2:
        raise RuntimeError("The llama.cpp release is missing its CUDA runtime archive.")
    for asset in selected:
        archive = LOCAL / "downloads" / asset["name"]
        download(asset["browser_download_url"], archive)
        with zipfile.ZipFile(archive) as package:
            package.extractall(LLAMA_DIR)
    return cuda_llama()


def node_runtime() -> tuple[Path, Path]:
    node_dir = ROOT / "node-bin" / "node-v24.20.0-win-x64"
    node = node_dir / "node.exe"
    npm = node_dir / "npm.cmd"
    if node.exists() and npm.exists():
        return node, node_dir / "npm.cmd"
    system_node = command("node.exe")
    if system_node:
        system_npm = system_node.parent / "npm.cmd"
        version = run([system_node, "--version"], capture=True).stdout.strip().lstrip("v")
        if int(version.split(".")[0]) >= 20 and system_npm.exists():
            return system_node, system_npm
    if not node.exists() or not npm.exists():
        archive = LOCAL / "downloads" / "node.zip"
        download("https://nodejs.org/dist/v24.20.0/node-v24.20.0-win-x64.zip", archive)
        node_dir.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(archive) as package:
            package.extractall(node_dir.parent)
    return node, node_dir / "npm.cmd"


def install_harness(npm: Path) -> Path:
    dsh = HARNESS / "node_modules" / ".bin" / "dsh.cmd"
    if not dsh.exists() and command("dsh.cmd"):
        return command("dsh.cmd")
    if not dsh.exists():
        run([npm, "install", "--prefix", HARNESS, "@deepseek-ai/dsh@latest"])
    return dsh


def configure_harness(vision: bool = True, context_window: int = 24576) -> None:
    plugin_source = ROOT / "plugins" / "dsh-isolated-task"
    plugin_target = HARNESS / "node_modules" / "@local" / "dsh-isolated-task"
    if plugin_target.exists():
        shutil.rmtree(plugin_target)
    plugin_target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(plugin_source, plugin_target)
    plugin_url = (plugin_target / "index.js").resolve().as_uri()

    source = HARNESS / "node_modules" / "@deepseek-ai" / "dsh-agent-presets" / "presets" / "minimal"
    preset = DSH_HOME / ".agent-presets" / "local-efficient"
    if preset.exists():
        shutil.rmtree(preset)
    shutil.copytree(source, preset)
    agent = preset / "agent.cordis.yml"
    text = agent.read_text(encoding="utf-8")
    text = text.replace(
        "text: You are a helpful software engineer assistant.",
        'text: "You are a concise autonomous local assistant. Never reveal reasoning or use thinking mode. Continue until complete, but stop immediately once the requested result is verified. Keep shell and editor output minimal. Inspect file type and size before reading, use format-aware parsers for binary documents, and never emit raw binary. Every command must be non-interactive: for ffmpeg, git, package managers, and file operations use flags such as -y, -f, -nostdin, or equivalent so no hidden confirmation can wait for input. Before rerunning a command, inspect whether the requested output already exists and verify it; never delete a plausible successful output merely to retry. After a timeout, first inspect the process and output file because the command may have completed or may be waiting for input. For media, use ffprobe for duration/stream verification rather than interpreting ffmpeg progress timestamps; retry at most once and only with concrete evidence of failure. Preserve this main session for conversation-dependent work. Use isolated_task first for self-contained Git history or status queries, file statistics or inspection, ffprobe or media checks, format conversion, and bounded analysis that needs no prior conversation. Give it one complete task, or split broad independent work into 2-3 standalone subtasks in one call; each must include its own paths and output requirements. Use returned results without repeating the work. Never recursively split inside a child session. Do not isolate tiny direct answers, follow-ups that depend on chat history, or work whose edits depend on the current decision chain. Before context compaction, persist durable requirements, decisions, progress, next steps, and verification evidence in a concise workspace checkpoint; reread it when needed."',
    )
    text = text.replace("maxOutputChars: 16000", "maxOutputChars: 4096")
    text = text.replace("timeoutMs: 300000", "timeoutMs: 180000")
    text += f"""

- id: isolated-task
  name: '{plugin_url}'
  config:
    routerPath: !!js process.env.DSH_SESSION_ROUTER
    pythonCommand: py.exe
    pythonArgs: ['-3.11']
    timeoutMs: 930000
    routerTimeoutSeconds: 900
    maxOutputChars: 8192

- id: repeat-tool-reminder
  name: '@deepseek-ai/dsh-repeat-tool-reminder'
  config:
    thresholds: [2, 3]
    argumentsPreviewChars: 300

- id: compaction
  name: cordis:group
  group: true
  isolate:
    compaction: true
    toolResultPruner: true
  config:
    - id: compaction-basic
      name: '@deepseek-ai/dsh-compaction-basic'
      config:
        thresholdRatio: 0.72
        retainTokens: 4096
        maxTokens: 1024
        compactionRetries: 0
        maxOverflowRetries: 1
    - id: command-compact
      name: '@deepseek-ai/dsh-command-compact'
    - id: tool-result-pruner
      name: '@deepseek-ai/dsh-compaction-tool-result-pruner'
      config:
        thresholdChars: 4096
        headChars: 2048
        tailChars: 512
"""
    agent.write_text(text, encoding="utf-8")
    (preset / "preset.yml").write_text(
        "name: Local Efficient Mode\ndescription: Minimal direct tools, automatic compaction, durable checkpoints, and bounded output for reliable long sessions.\norder: 1\n", encoding="utf-8"
    )
    inputs = "[text, image]" if vision else "[text]"
    settings = f"""agent-default-model:
  provider: local-vision
  model: {MODEL_ID}
agent-presets:
  default: local-efficient
llm-pi-ai:
  providers:
    local-vision:
      displayName: Local Qwen3.5 Heretic Vision
      apiKeyEnv: LOCAL_LLM_API_KEY
      api: openai-completions
      baseURL: http://127.0.0.1:{LLAMA_PORT}/v1
      defaultInput: {inputs}
      models:
        - id: {MODEL_ID}
          contextWindow: {context_window}
          maxTokens: 2048
          input: {inputs}
"""
    DSH_HOME.mkdir(parents=True, exist_ok=True)
    (DSH_HOME / "settings.yaml").write_text(settings, encoding="utf-8")


def spawn(args: list[str | Path], stdout_name: str, stderr_name: str, env: dict[str, str] | None = None) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    output = (LOGS / stdout_name).open("w", encoding="utf-8")
    error = (LOGS / stderr_name).open("w", encoding="utf-8")
    subprocess.Popen(native_command(args), cwd=ROOT, env=env, stdout=output, stderr=error, creationflags=CREATE_NO_WINDOW)


def main() -> None:
    for folder in (LOCAL, LOGS, MODELS, WORKSPACE):
        folder.mkdir(parents=True, exist_ok=True)
    if not command("nvidia-smi.exe"):
        raise RuntimeError("NVIDIA driver was not detected.")
    run(["nvidia-smi.exe", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"])
    ensure_default_models()
    llama = cuda_llama()
    _, npm = node_runtime()
    dsh = install_harness(npm)
    model, mmproj = resolve_models()
    context_window = int(os.getenv("CTX_SIZE", "24576"))
    configure_harness(mmproj is not None, context_window)

    if not port_open(LLAMA_PORT):
        server_args = [
            llama, "-m", model, "--alias", MODEL_ID, "--host", "127.0.0.1",
            "--port", str(LLAMA_PORT), "--ctx-size", os.getenv("CTX_SIZE", "24576"), "--parallel", "1", "--n-gpu-layers", "99",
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

    env = os.environ.copy()
    env.update({
        "DSH_HOME": str(DSH_HOME),
        "LOCAL_LLM_API_KEY": "local-only",
        "DSH_SESSION_ROUTER": str(ROOT / "scripts" / "sdk_task.py"),
        "DSH_ISOLATED_TASK_PLUGIN": str(HARNESS / "node_modules" / "@local" / "dsh-isolated-task" / "index.js"),
    })
    if not port_open(HARNESS_PORT):
        spawn([dsh, "web", "--no-open"], "deepseek-harness.log", "deepseek-harness-error.log", env)
    wait_http(f"http://127.0.0.1:{HARNESS_PORT}", accepted=(200, 401))
    print("\nRESTORE COMPLETE")
    print(f"llama.cpp: http://127.0.0.1:{LLAMA_PORT}")
    print("llama.cpp UI + memory proxy: http://127.0.0.1:18081")
    print(f"Harness: http://127.0.0.1:{HARNESS_PORT}")
    print("Harness defaults: local llama model + Local Efficient Mode (create a new conversation to apply them).")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\nRESTORE FAILED: {error}", file=sys.stderr)
        print(f"Logs: {LOGS}", file=sys.stderr)
        raise SystemExit(1)
