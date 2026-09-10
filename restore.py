from __future__ import annotations

import hashlib
import json
import os
import secrets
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
LLAMA_DIR = LOCAL / "llama.cpp"
WEBUI_VENV = LOCAL / "open-webui-venv"
HARNESS = LOCAL / "harness"
DSH_HOME = LOCAL / "harness-home"
DEFAULT_MODEL = MODELS / "Qwen3.5-9B-heretic-Q4_K_M.gguf"
DEFAULT_MMPROJ = MODELS / "mmproj-Qwen3.5-9B-heretic-Q8_0.gguf"
MODEL_SELECTION = LOCAL / "model-selection.json"
MODEL_ID = "qwen3.5-9b-heretic-vision"
LLAMA_PORT, WEBUI_PORT, HARNESS_PORT = 18080, 3000, 3080
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def run(args: list[str | Path], *, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess[str]:
    printable = " ".join(map(str, args))
    print(f"> {printable}")
    return subprocess.run(list(map(str, args)), check=check, text=True, capture_output=capture)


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
    request = urllib.request.Request(url, headers={"User-Agent": "QwenHarness-restore"})
    with urllib.request.urlopen(request) as source, target.open("wb") as output:
        shutil.copyfileobj(source, output, 1024 * 1024)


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


def resolve_models() -> tuple[Path, Path]:
    saved: dict[str, str] = {}
    if MODEL_SELECTION.is_file():
        try:
            saved = json.loads(MODEL_SELECTION.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            print(f"Ignoring invalid model selection: {MODEL_SELECTION}")

    model_candidates = [DEFAULT_MODEL]
    mmproj_candidates = [DEFAULT_MMPROJ]
    if os.getenv("LLAMA_MODEL"):
        model_candidates.append(Path(os.environ["LLAMA_MODEL"]))
    if os.getenv("LLAMA_MMPROJ"):
        mmproj_candidates.append(Path(os.environ["LLAMA_MMPROJ"]))
    if saved.get("model"):
        model_candidates.append(Path(saved["model"]))
    if saved.get("mmproj"):
        mmproj_candidates.append(Path(saved["mmproj"]))

    model = next((path.resolve() for path in model_candidates if valid_gguf(path, projector=False)), None)
    mmproj = next((path.resolve() for path in mmproj_candidates if valid_gguf(path, projector=True)), None)
    if not model:
        model = choose_gguf("Select the main GGUF model", MODELS)
    if not valid_gguf(model, projector=False):
        raise RuntimeError("A main GGUF model was not selected (its name must not start with mmproj-).")
    if not mmproj:
        mmproj = choose_gguf("Select the vision mmproj GGUF", model.parent)
    if not valid_gguf(mmproj, projector=True):
        raise RuntimeError("A vision GGUF was not selected (its name must start with mmproj-).")

    MODEL_SELECTION.parent.mkdir(parents=True, exist_ok=True)
    MODEL_SELECTION.write_text(
        json.dumps({"model": str(model), "mmproj": str(mmproj)}, indent=2), encoding="utf-8"
    )
    print(f"Main model: {model}\nVision projector: {mmproj}")
    return model, mmproj


def cuda_llama() -> Path:
    candidates = []
    candidates.extend(LLAMA_DIR.glob("**/llama-server.exe"))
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


def webui_launcher() -> tuple[Path, bool]:
    explicit = os.getenv("OPEN_WEBUI_PYTHON")
    candidates = [WEBUI_VENV / "Scripts" / "python.exe"]
    if explicit:
        candidates.append(Path(explicit))
    for python in candidates:
        if python.is_file() and subprocess.run([python, "-c", "import open_webui"], capture_output=True).returncode == 0:
            return python.resolve(), True
    global_webui = command("open-webui.exe") or command("open-webui")
    if global_webui:
        return global_webui, False
    if sys.version_info[:2] != (3, 11):
        py = command("py.exe")
        if not py:
            raise RuntimeError("Python 3.11 x64 is required.")
        run([py, "-3.11", "-m", "venv", WEBUI_VENV])
    else:
        run([sys.executable, "-m", "venv", WEBUI_VENV])
    python = WEBUI_VENV / "Scripts" / "python.exe"
    run([python, "-m", "pip", "install", "--upgrade", "pip", "open-webui"])
    return python, True


def node_runtime() -> tuple[Path, Path]:
    node_dir = LOCAL / "node-v24.20.0-win-x64"
    node = node_dir / "node.exe"
    if node.exists():
        return node, node_dir / "npm.cmd"
    node = command("node.exe")
    if node:
        version = run([node, "--version"], capture=True).stdout.strip().lstrip("v")
        if int(version.split(".")[0]) >= 20:
            return node, node.parent / "npm.cmd"
    if not node.exists():
        archive = LOCAL / "downloads" / "node.zip"
        download("https://nodejs.org/dist/v24.20.0/node-v24.20.0-win-x64.zip", archive)
        with zipfile.ZipFile(archive) as package:
            package.extractall(LOCAL)
    return node, node_dir / "npm.cmd"


def install_harness(npm: Path) -> Path:
    dsh = HARNESS / "node_modules" / ".bin" / "dsh.cmd"
    if not dsh.exists() and command("dsh.cmd"):
        return command("dsh.cmd")
    if not dsh.exists():
        run([npm, "install", "--prefix", HARNESS, "@deepseek-ai/dsh@latest"])
    return dsh


def configure_harness() -> None:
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
        'text: "You are a concise autonomous local assistant. Never reveal reasoning or use thinking mode. Continue until complete, but stop immediately once the requested result is verified. Keep shell and editor output minimal. Inspect file type and size before reading, use format-aware parsers for binary documents, and never emit raw binary. Every command must be non-interactive: for ffmpeg, git, package managers, and file operations use flags such as -y, -f, -nostdin, or equivalent so no hidden confirmation can wait for input. Before rerunning a command, inspect whether the requested output already exists and verify it; never delete a plausible successful output merely to retry. After a timeout, first inspect the process and output file because the command may have completed or may be waiting for input. For media, use ffprobe for duration/stream verification rather than interpreting ffmpeg progress timestamps; retry at most once and only with concrete evidence of failure. Preserve this main session for conversation-dependent work. Use isolated_task first for self-contained Git history or status queries, file statistics or inspection, ffprobe or media checks, format conversion, and bounded analysis that needs no prior conversation. Give isolated_task a complete standalone instruction including paths and output requirements, then use its final result without repeating the work. Do not isolate tiny direct answers, follow-ups that depend on chat history, or work whose edits depend on the current decision chain. Before context compaction, persist durable requirements, decisions, progress, next steps, and verification evidence in a concise workspace checkpoint; reread it when needed."',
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
    timeoutMs: 190000
    routerTimeoutSeconds: 180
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
      defaultInput: [text, image]
      models:
        - id: {MODEL_ID}
          contextWindow: 24576
          maxTokens: 2048
          input: [text, image]
"""
    DSH_HOME.mkdir(parents=True, exist_ok=True)
    (DSH_HOME / "settings.yaml").write_text(settings, encoding="utf-8")


def generate_harness_launchers(dsh: Path) -> None:
    start = '''@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
echo Checking and starting the local services...
py.exe -3.11 "%~dp0restore.py"
if errorlevel 1 (
  echo.
  echo Harness failed to start. Review .local\\logs.
  pause
  exit /b 1
)
for /f "usebackq delims=" %%U in (`powershell.exe -NoProfile -Command "$m=@(Select-String -LiteralPath '%~dp0.local\\logs\\deepseek-harness.log' -Pattern 'http://127\\.0\\.0\\.1:3080/\\?token=\\S+' -AllMatches); if($m.Count){$m[-1].Matches.Value}"`) do set "HARNESS_URL=%%U"
if defined HARNESS_URL (
  echo Opening %HARNESS_URL%
  start "" "%HARNESS_URL%"
) else (
  echo Harness is running at http://127.0.0.1:3080 but no token URL was found.
  start "" "http://127.0.0.1:3080"
)
echo Harness is running. This window can be closed.
'''
    stop = '''@echo off
setlocal
chcp 65001 >nul
powershell.exe -NoProfile -Command "$c=Get-NetTCPConnection -LocalPort 3080 -State Listen -ErrorAction SilentlyContinue; if(-not $c){Write-Host 'Harness is not running.'; exit 0}; $p=Get-CimInstance Win32_Process -Filter ('ProcessId='+$c.OwningProcess); if($p.CommandLine -notmatch 'QwenHarness.*dsh'){Write-Error 'Port 3080 is owned by another program.'; exit 1}; Stop-Process -Id $p.ProcessId -Force; Write-Host 'Harness stopped.'"
if errorlevel 1 pause
'''
    (ROOT / "start_harness.bat").write_text(start, encoding="utf-8")
    (ROOT / "stop_harness.bat").write_text(stop, encoding="utf-8")


def spawn(args: list[str | Path], stdout_name: str, stderr_name: str, env: dict[str, str] | None = None) -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    output = (LOGS / stdout_name).open("w", encoding="utf-8")
    error = (LOGS / stderr_name).open("w", encoding="utf-8")
    subprocess.Popen(list(map(str, args)), cwd=ROOT, env=env, stdout=output, stderr=error, creationflags=CREATE_NO_WINDOW)


def main() -> None:
    for folder in (LOCAL, LOGS, MODELS, WORKSPACE):
        folder.mkdir(parents=True, exist_ok=True)
    if not command("nvidia-smi.exe"):
        raise RuntimeError("NVIDIA driver was not detected.")
    run(["nvidia-smi.exe", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"])
    llama = cuda_llama()
    webui, webui_is_python = webui_launcher()
    _, npm = node_runtime()
    dsh = install_harness(npm)
    configure_harness()
    generate_harness_launchers(dsh)
    model, mmproj = resolve_models()

    if not port_open(LLAMA_PORT):
        spawn([
            llama, "-m", model, "--mmproj", mmproj, "--alias", MODEL_ID, "--host", "127.0.0.1",
            "--port", str(LLAMA_PORT), "--ctx-size", "24576", "--parallel", "1", "--n-gpu-layers", "99",
            "--cache-type-k", "q4_0", "--cache-type-v", "q4_0", "--flash-attn", "on",
            "--image-min-tokens", "1024", "--jinja", "--reasoning", "off",
        ], "llama-server.log", "llama-server-error.log")
    wait_http(f"http://127.0.0.1:{LLAMA_PORT}/health")

    secret_file = LOCAL / ".webui_secret_key"
    if not secret_file.exists():
        secret_file.write_text(secrets.token_hex(32), encoding="ascii")
    env = os.environ.copy()
    env.update({
        "WEBUI_SECRET_KEY": secret_file.read_text(encoding="ascii"), "DATA_DIR": str(LOCAL / "open-webui-data"),
        "OPENAI_API_BASE_URL": f"http://127.0.0.1:{LLAMA_PORT}/v1", "OPENAI_API_KEY": "local-only",
        "ENABLE_OLLAMA_API": "false", "RAG_EMBEDDING_ENGINE": "openai",
        "RAG_EMBEDDING_MODEL": "disabled-for-chat-only", "RAG_EMBEDDING_MODEL_AUTO_UPDATE": "false",
    })
    if not port_open(WEBUI_PORT):
        webui_args = ([webui, "-c", "from open_webui import app; app()"] if webui_is_python else [webui])
        spawn(webui_args + ["serve", "--host", "127.0.0.1", "--port", str(WEBUI_PORT)], "open-webui.log", "open-webui-error.log", env)
    wait_http(f"http://127.0.0.1:{WEBUI_PORT}", 240)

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
    print(f"Open WebUI: http://127.0.0.1:{WEBUI_PORT}")
    print(f"Harness: http://127.0.0.1:{HARNESS_PORT}")
    print("Harness defaults: local llama model + Local Efficient Mode (create a new conversation to apply them).")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\nRESTORE FAILED: {error}", file=sys.stderr)
        print(f"Logs: {LOGS}", file=sys.stderr)
        raise SystemExit(1)
