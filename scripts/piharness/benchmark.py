"""Repeated short and long prompt benchmark. Never switch a live model for measurement."""
import json
import os
from pathlib import Path
import tempfile
import time
from statistics import median
from threading import Event, Thread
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


def sample(model, prompt, limit=64):
    loaded = time.monotonic()
    payload = {"model": platform.model_id(model), "max_tokens": limit, "temperature": 0, "stream": True,
               "messages": [{"role": "user", "content": prompt}]}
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
    return {"first_token_s": round(first - loaded, 3), "tokens_s": timings["predicted_per_second"],
            "prompt_tokens_s": timings.get("prompt_per_second")}


def summarize(samples):
    return {key: median(valid) if (valid := [s[key] for s in samples if s.get(key) is not None]) else None
            for key in ("first_token_s", "tokens_s", "prompt_tokens_s")}


def measure(model: Path, projector: Path | None, ctx: int) -> dict:
    if platform.port_open(platform.LLAMA_PORT):
        raise RuntimeError("Stop the existing model before benchmarking.")
    stop = Event()
    peak = 0
    def monitor():
        from .hardware import gpu_memory
        nonlocal peak
        while not stop.is_set():
            free, total = gpu_memory()
            peak = max(peak, total - free)
            stop.wait(.8)
    worker = Thread(target=monitor, daemon=True)
    worker.start()
    start = time.monotonic()
    try:
        actual = server.start_selected_server(model, projector, benchmark_context=ctx)
        loaded = time.monotonic()
        prompt = "List integers from 1 through 100, in order."
        sample(model, prompt, 8)
        samples = [sample(model, f"Run {n}. {prompt}") for n in range(3)]
        long = sample(model, "Local context benchmark. " * min(220, actual // 12) + prompt)
        return {"context": actual, "startup_s": round(loaded - start, 3), **summarize(samples),
                "samples": samples, "long": long, "peak_vram_mb": peak,
                "free_vram_mb": platform.gpu_free_memory_mb(), "free_ram_mb": platform.available_system_memory_mb()}
    finally:
        stop.set()
        worker.join(timeout=2)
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
    selected = recommend(results)
    data = {"model": model.name, "vision": projector.name if projector else None,
            "recommended": selected, "measurements": results}
    path = profile_path(model, projector)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w") as output:
        json.dump(data, output, indent=2)
    Path(output.name).replace(path)
    print(f"Recommended context {selected}. Saved {path}")
    return data


def recommend(results):
    """Prefer windows with headroom, including sustained long-prompt throughput."""
    def speed(row):
        return min(row["tokens_s"], row.get("long", {}).get("tokens_s", row["tokens_s"]))
    safe = [row for row in results if row.get("free_vram_mb", 512) >= 256
            and row.get("free_ram_mb", 1024) >= 768]
    candidates = safe or results
    threshold = max(map(speed, candidates)) * .9
    return max(row["context"] for row in candidates if speed(row) >= threshold)
