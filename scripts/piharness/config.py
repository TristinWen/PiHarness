from __future__ import annotations

from pathlib import Path
import hashlib
import os


ROOT = Path(__file__).resolve().parents[2]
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


def pi_workspace() -> Path:
    selected = os.getenv("PIHARNESS_WORKSPACE")
    if not selected:
        return ROOT
    folder = Path(selected).expanduser().resolve()
    if not folder.is_dir():
        raise ValueError(f"PIHARNESS_WORKSPACE must be an existing directory: {folder}")
    return folder


def pi_data_dir(workspace: Path | None = None) -> Path:
    folder = workspace.resolve() if workspace else pi_workspace()
    if folder == ROOT:
        return PI_DATA
    key = hashlib.sha256(os.path.normcase(str(folder)).encode()).hexdigest()[:20]
    return LOCAL / "workspaces" / key
