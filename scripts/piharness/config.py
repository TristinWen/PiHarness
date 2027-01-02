from __future__ import annotations

from pathlib import Path
import hashlib
import os
import stat


ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / ".local"
LOGS = LOCAL / "logs"
MODELS = ROOT / "models" / "source"
WORKSPACE = ROOT / "workspace"
PRISM_LLAMA_DIR = ROOT / "llama-prism"
QWEN_LLAMA_DIR = LOCAL / "llama-qwen4"
DOWNLOADS = LOCAL / "downloads"
MANUAL_MODELS = DOWNLOADS / "models"
MANUAL_NODE = DOWNLOADS / "node"
PI_DIR = LOCAL / "pi"
PI_DATA = LOCAL / "pi-data-bonsai"
PI_WEB_DIR = LOCAL / "pi-web"
NODE_DIR = ROOT / "node-bin"
NODE_VERSION = "24.20.0"
NODE_SHA256 = "6cac9ffbca8f6a47091e4b5c772e0606049c3871cb67d900c0cedde630e545ba"
MODEL_ID = "bonsai-2-27b"
MIN_CONTEXT_SIZE = 512
MAX_CONTEXT_SIZE = 262144
DEFAULT_CONTEXT_SIZE = 24576
# Prefer full GPU residency for speed. Server launchers retry with the larger
# fallback margin only when the performance-first attempt cannot allocate.
GPU_FIT_TARGET_MB = 512
GPU_FIT_FALLBACK_TARGET_MB = 2560
LLAMA_PORT = 18080
PI_WEB_PORT = 30141
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def linked(item: Path | os.stat_result) -> bool:
    """Accept an existing lstat during directory walks to avoid a second filesystem call."""
    info = item.lstat() if isinstance(item, Path) else item
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) &
                                             stat.FILE_ATTRIBUTE_REPARSE_POINT)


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


def read_settings(path: Path):
    import json
    try:
        data = json.loads(path.read_text("utf8"))
    except (FileNotFoundError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    if "schema" not in data:
        return data
    if data["schema"] != 1 or not isinstance(data.get("settings"), dict):
        raise ValueError("Unsupported settings version")
    return data["settings"]


def atomic_write(path: Path, content: bytes):
    """Keep the previous file intact and clean up failed writes, including close errors."""
    import tempfile
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(dir=path.parent, prefix=".piharness-", suffix=".tmp", delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            stream.write(content)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def write_json(path: Path, data):
    import json
    atomic_write(path, json.dumps(data, indent=2).encode("utf8"))


def write_settings(path: Path, settings):
    write_json(path, {"schema": 1, "settings": settings})


def launch_options(workspace, profile, context):
    if not workspace.is_dir():
        raise ValueError("请选择已有工作目录")
    result = {"PIHARNESS_WORKSPACE": str(workspace.resolve()), "PIHARNESS_PROFILE": profile}
    if context:
        if not context.isdecimal() or not MIN_CONTEXT_SIZE <= int(context) <= MAX_CONTEXT_SIZE:
            raise ValueError("上下文请输入 512 到 262144 之间的整数，或留空自动选择")
        result["CTX_SIZE"] = context
    return result
