"""Repeated short and long prompt benchmark. Never switch a live model for measurement."""
import json
import os
from pathlib import Path
import time
from statistics import median
from threading import Event, Thread
import urllib.request

from . import services as server
from . import api as platform
from .config import write_json
from .planning import planned_context, profile_path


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


def runtime_options(args):
    def option(flag, default=None):
        return args[args.index(flag) + 1] if flag in args else default

    return {"gpu_layers": option("--n-gpu-layers"), "fit_target_mb": option("--fit-target"),
            "ubatch": option("--ubatch-size", os.getenv("LLAMA_ARG_UBATCH", "runtime default"))}


def measure(model: Path, projector: Path | None, ctx: int) -> dict:
    if platform.port_open(platform.LLAMA_PORT):
        raise RuntimeError("Stop the existing model before benchmarking.")
    stop = Event()
    before = platform.gpu_free_memory_mb()
    peak = 0
    minimum = None

    def monitor():
        from .hardware import gpu_memory
        nonlocal peak, minimum
        while not stop.is_set():
            free, total = gpu_memory()
            if total:
                peak = max(peak, total - free)
                minimum = free if minimum is None else min(minimum, free)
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
        free = platform.gpu_free_memory_mb()
        return {"runtime": runtime_options(server.server_process.args),
                "initial_free_vram_mb": before, "minimum_free_vram_mb": min(free, minimum) if minimum is not None else free,
                "context": actual, "startup_s": round(loaded - start, 3), **summarize(samples),
                "samples": samples, "long": long, "peak_vram_mb": peak,
                "free_vram_mb": free, "free_ram_mb": platform.available_system_memory_mb()}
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
    write_json(path, data)
    print(f"Recommended context {selected}. Saved {path}")
    return data


def recommend(results):
    """Prefer windows with headroom, including sustained long-prompt throughput."""
    def speed(row):
        return min(row["tokens_s"], row.get("long", {}).get("tokens_s", row["tokens_s"]))
    safe = [row for row in results if row.get("minimum_free_vram_mb", row.get("free_vram_mb", 512)) >= 256
            and row.get("free_ram_mb", 1024) >= 768]
    candidates = safe or results
    threshold = max(map(speed, candidates)) * .9
    return max(row["context"] for row in candidates if speed(row) >= threshold)
