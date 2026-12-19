"""Short local generation benchmark. Never switch a live model for measurement."""
import json
import os
from pathlib import Path
import tempfile
import time
import urllib.request

from . import services as server
from . import api as platform


def profile_path(model: Path, projector: Path | None) -> Path:
    import hashlib
    parts = []
    for path in (model, projector, platform.PRISM_LLAMA_DIR / "llama-server.exe"):
        if path:
            info = path.stat()
            parts.append((str(path.resolve()), info.st_size, info.st_mtime_ns))
    key = hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:20]
    return platform.LOCAL / "profiles" / (key + ".json")


def planned_context(model: Path, projector: Path | None) -> int:
    if os.getenv("CTX_SIZE"):
        return platform.context_size(model, projector)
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


def measure(model: Path, projector: Path | None, ctx: int) -> dict:
    if platform.port_open(platform.LLAMA_PORT):
        raise RuntimeError("Stop the existing model before benchmarking.")
    start = time.monotonic()
    try:
        actual = server.start_selected_server(model, projector, benchmark_context=ctx)
        loaded = time.monotonic()
        payload = {"model": platform.model_id(model), "max_tokens": 64, "temperature": 0, "stream": True,
                   "messages": [{"role": "user", "content": "List integers from 1 through 100, in order."}]}
        request = urllib.request.Request(server.API_URL, json.dumps(payload).encode(), {"Content-Type": "application/json"})
        first = None
        timings = {}
        with urllib.request.urlopen(request, timeout=120) as response:
            for line in response:
                if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                    continue
                event = json.loads(line[6:])
                if event.get("error"):
                    raise RuntimeError(str(event["error"]))
                if not first and any(choice.get("delta", {}).get("content") for choice in event.get("choices", [])):
                    first = time.monotonic()
                timings.update(event.get("timings") or {})
        if not first or not timings.get("predicted_per_second"):
            raise RuntimeError("No generation timings returned by llama-server.")
        return {"context": actual, "startup_s": round(loaded - start, 3), "first_token_s": round(first - loaded, 3),
                "tokens_s": timings["predicted_per_second"], "prompt_tokens_s": timings.get("prompt_per_second"),
                "free_vram_mb": platform.gpu_free_memory_mb(), "free_ram_mb": platform.available_system_memory_mb()}
    finally:
        server.cleanup()


def run(model: Path, projector: Path | None) -> dict:
    auto = platform.context_size(model, projector)
    results = []
    for ctx in sorted({min(auto, 4096), min(auto, 8192), auto}):
        try:
            row = measure(model, projector, ctx)
        except (RuntimeError, OSError, ValueError) as error:
            print(f"[WARN] {ctx}: {error}")
            continue
        results.append(row)
        print(row)
    if not results:
        raise RuntimeError("No successful benchmark. Previous profile preserved.")
    threshold = max(row["tokens_s"] for row in results) * 0.9
    selected = max(row["context"] for row in results if row["tokens_s"] >= threshold)
    data = {"model": model.name, "vision": projector.name if projector else None,
            "recommended": selected, "measurements": results}
    path = profile_path(model, projector)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as output:
        json.dump(data, output, indent=2)
    Path(output.name).replace(path)
    print(f"Recommended context {selected}. Saved {path}")
    return data
