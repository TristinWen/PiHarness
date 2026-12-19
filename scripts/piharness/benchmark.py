"""Repeated short and long prompt benchmark. Never switch a live model for measurement."""
import json
import math
import os
from pathlib import Path
import time
from statistics import median
from threading import Event, Thread
import urllib.request

from . import hardware, models, planning, services as server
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
    complete = False
    with urllib.request.urlopen(request, timeout=120) as response:
        for line in response:
            if not line.startswith(b"data:"):
                continue
            data = line[5:].strip()
            if data == b"[DONE]":
                complete = True
                break
            event = json.loads(data)
            if event.get("error"):
                raise RuntimeError(str(event["error"]))
            if not first and any(choice.get("delta", {}).get("content") for choice in event.get("choices", [])):
                first = time.monotonic()
            timings.update(event.get("timings") or {})
    def positive(value):
        return value if type(value) in (int, float) and math.isfinite(value) and value > 0 else None

    speed = positive(timings.get("predicted_per_second"))
    if not complete or not first or not speed:
        raise RuntimeError("Incomplete stream or invalid generation timing from llama-server.")
    return {"first_token_s": round(first - loaded, 3), "tokens_s": speed,
            "prompt_tokens": positive(timings.get("prompt_n")),
            "prompt_tokens_s": positive(timings.get("prompt_per_second"))}


def summarize(samples):
    return {key: median(valid) if (valid := [s[key] for s in samples if s.get(key) is not None]) else None
            for key in ("first_token_s", "tokens_s", "prompt_tokens_s", "prompt_tokens")}


def context_prompt(target):
    """Calibrate a synthetic prompt against the running model's own tokenizer."""
    text = "".join(f"Record {n}: review the local file, then list the outstanding tasks.\n"
                   for n in range(target // 4 + 1))
    request = urllib.request.Request(server.SERVER_URL + "/tokenize",
                                     json.dumps({"content": text}).encode(),
                                     {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            count = len(json.load(response)["tokens"])
        if count:
            return text[:len(text) * target // count]
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return text[:target]  # ASCII byte bound when the tokenizer endpoint is unavailable.


def runtime_options(args):
    def option(flag, default=None):
        return args[args.index(flag) + 1] if flag in args else default

    return {"gpu_layers": option("--n-gpu-layers"), "fit_target_mb": option("--fit-target"),
            "kv": option("--cache-type-k", "q4_0"),
            "speculative": option("--spec-type", option("--speculative-type", "off")),
            "ubatch": option("--ubatch-size", os.getenv("LLAMA_ARG_UBATCH", "runtime default"))}


def measure(model: Path, projector: Path | None, ctx: int, *, trial=None) -> dict:
    stop = Event()
    gpu = hardware.gpu_memory()
    before = gpu[0]
    peak = 0
    minimum = minimum_ram = None

    def monitor():
        nonlocal peak, minimum, minimum_ram
        while not stop.is_set():
            free, total = hardware.gpu_memory()
            if total:
                peak = max(peak, total - free)
                minimum = free if minimum is None else min(minimum, free)
            available, physical = hardware.system_memory()
            if physical:
                minimum_ram = available if minimum_ram is None else min(minimum_ram, available)
            stop.wait(.8)
    worker = Thread(target=monitor, daemon=True)
    worker.start()
    start = time.monotonic()
    try:
        with server.benchmark_server(model, projector, ctx, trial=trial) as (actual, process):
            loaded = time.monotonic()
            runtime = runtime_options(process.args)
            # Auto mode can retry with a smaller cache. Use the successful launch
            # and the pre-launch memory snapshot, just like the batch selector.
            headroom = planning.pressure(model, projector, actual, gpu=gpu, precision=runtime["kv"])
            prompt = "List integers from 1 through 100, in order."
            sample(model, prompt, 8)
            samples = [sample(model, f"Run {n}. {prompt}") for n in range(3)]
            # Change the first tokens so repeated runs cannot reuse the long prefix.
            common = context_prompt(min(1024, actual // 3))
            long_samples = [sample(model, f"Document {n}.\n{common}\n{prompt}") for n in range(3)]
            long = summarize(long_samples)
            target = min(8192, actual * 3 // 5)
            stress = sample(model, f"Extended.\n{context_prompt(target)}\n{prompt}")
            free = platform.gpu_free_memory_mb()
            ram = platform.available_system_memory_mb()
            return {"runtime": runtime, "headroom_mb": headroom,
                    "initial_free_vram_mb": before, "minimum_free_vram_mb": min(free, minimum) if minimum is not None else free,
                    "minimum_free_ram_mb": min(ram, minimum_ram) if minimum_ram is not None else ram,
                    "context": actual, "startup_s": round(loaded - start, 3), **summarize(samples),
                    "samples": samples, "long": long, "long_samples": long_samples,
                    "stress": stress, "stress_target": target, "peak_vram_mb": max(peak, gpu[1] - free),
                    "free_vram_mb": free, "free_ram_mb": ram}
    finally:
        stop.set()
        worker.join(timeout=2)


def run(model: Path, projector: Path | None) -> dict:
    models.validate_weights(model, projector)
    path = profile_path(model, projector)
    auto = platform.context_size(model, projector)
    results = []
    contexts = sorted({min(auto, 4096), min(auto, 8192), auto})
    for ctx in contexts:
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
    initial = [row["initial_free_vram_mb"] for row in results if "initial_free_vram_mb" in row]
    if (len(results) != len(contexts) or (initial and max(initial) - min(initial) >= 512)
            or not any(map(has_headroom, results))):
        print("[WARN] Incomplete results, changing VRAM or insufficient memory headroom. No profile saved.")
        return {**data, "saved": False}
    baseline = next(row for row in results if row["context"] == selected)
    tuning = tune_batch(model, projector, baseline)
    if tuning:
        data["batch_tuning"] = tuning
    if path != profile_path(model, projector):
        raise RuntimeError("Model or runtime changed during sampling. No profile saved.")
    if not tuning and path.is_file():
        # A busy port or unstable conditions can reject every optional trial.
        # Preserve a compatible previous choice instead of silently clearing it.
        try:
            prior = json.loads(path.read_text("utf8"))["batch_tuning"]
            if (prior["context"] == selected and prior["baseline"] == baseline["runtime"]["ubatch"]
                    and prior["kv"] == baseline["runtime"]["kv"]
                    and abs(prior["headroom_mb"] - baseline["headroom_mb"]) < 512):
                data["batch_tuning"] = prior
        except (OSError, TypeError, KeyError, ValueError):
            pass
    write_json(path, data)
    print(f"Recommended context {selected}. Saved {path}")
    return data


def tune_batch(model, projector, baseline):
    """Compare smaller batches only during an explicit benchmark, at its chosen window."""
    policy = planning.InferencePolicy.current()
    headroom = baseline.get("headroom_mb")
    if policy.ubatch or policy.low or headroom is None:
        return None
    current = baseline["runtime"]
    size = current["ubatch"]
    context = baseline["context"]
    trials = []
    for candidate in planning.batch_candidates(size):
        print(f"Comparing prompt batch {candidate} at {context} tokens")
        try:
            row = measure(model, projector, context, trial=candidate)
        except (RuntimeError, OSError, ValueError) as error:
            print(f"[WARN] Batch {candidate}: {error}")
            continue
        # Avoid attributing a different offload plan or changing GPU load to batching.
        if (row["runtime"] != {**current, "ubatch": candidate} or row["headroom_mb"] is None
                or abs(row["headroom_mb"] - headroom) >= 512 or not has_headroom(row)):
            continue
        trials.append(row)
    if not trials:
        return None
    best = min(trials, key=response_cost)
    # Keep the heuristic on near ties to avoid churn from tiny timing differences.
    improved = not has_headroom(baseline) or response_cost(best) <= response_cost(baseline) * 0.97
    choice = best["runtime"]["ubatch"] if improved else size
    print(f"Recommended prompt batch: {choice}")
    return {"context": context, "headroom_mb": headroom, "baseline": size, "kv": current["kv"],
            "ubatch": choice, "trials": trials}


def has_headroom(row):
    return (row.get("minimum_free_vram_mb", row.get("free_vram_mb", 512)) >= 256
            and row.get("minimum_free_ram_mb", row.get("free_ram_mb", 1024)) >= 768)


def response_cost(row):
    """Estimate time for a 64-token answer under each workload, in seconds."""
    def elapsed(sample, normalize=False):
        # First-token time includes prefill. Count it only once, and normalize
        # the variable-length stress input to 1K tokens for fair comparisons.
        prefill = sample.get("prompt_tokens_s") or 0
        first = sample.get("first_token_s") or 0
        if normalize:
            size = sample.get("prompt_tokens") or row.get("stress_target") or 1024
            first = 1024 / prefill if prefill > 0 else first * 1024 / size
        elif prefill > 0:
            first = max(first, (sample.get("prompt_tokens") or 0) / prefill)
        return first + 63 / sample["tokens_s"]

    common = (elapsed(row) + elapsed(row.get("long") or row)) / 2
    if row.get("stress"):
        return (2 * common + elapsed(row["stress"], normalize=True)) / 3
    return common


def recommend(results):
    """Prefer the largest safe window within 10% of the best response time."""
    candidates = [row for row in results if has_headroom(row)] or results
    threshold = min(map(response_cost, candidates)) * 1.1
    return max(row["context"] for row in candidates if response_cost(row) <= threshold)
