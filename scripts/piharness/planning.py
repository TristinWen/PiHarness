"""Model identity and resource policy shared by all inference entry points."""
import hashlib
import json
import os
from pathlib import Path

from . import api as platform


def signature(model, projector, binary):
    parts = []
    for path in (model, projector, binary):
        if path:
            info = path.stat()
            parts.append((str(path.resolve()), info.st_size, info.st_mtime_ns))
    return parts


def profile_path(model: Path, projector: Path | None) -> Path:
    parts = signature(model, projector, platform.PRISM_LLAMA_DIR / "llama-server.exe")
    key = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:20]
    return platform.LOCAL / "profiles" / (key + ".json")


def planned_context(model: Path, projector: Path | None) -> int:
    if os.getenv("CTX_SIZE"):
        return platform.context_size(model, projector)
    return automatic_context(model, projector)


def automatic_context(model, projector):
    auto = platform.recommended_context_size(model, projector)
    mode = os.getenv("PIHARNESS_PROFILE", "balanced").lower()
    if mode == "measured":
        try:
            result = json.loads(profile_path(model, projector).read_text("utf8"))
            return min(auto, max(4096, int(result["recommended"])))
        except (OSError, ValueError, KeyError, TypeError):
            print("[WARN] No valid benchmark. Using balanced settings.")
    elif mode == "fast":
        return min(auto, 8192)
    elif mode == "low":
        return min(auto, 4096)
    elif mode == "long":
        limit = platform._model_context_limit(model)
        return min(limit[0] if limit else auto, auto * 2, 65536)
    elif mode != "balanced":
        raise ValueError("PIHARNESS_PROFILE must be balanced, fast, low, long or measured")
    return auto


def fit_cache(model, projector, binary, context):
    files = signature(model, projector, Path(binary))
    key = hashlib.sha256(json.dumps([files, context]).encode()).hexdigest()[:24]
    return platform.LOGS.parent / "fits" / (key + ".json")
