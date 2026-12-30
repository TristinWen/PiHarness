from __future__ import annotations

from pathlib import Path
import os

from . import config, gguf, hardware, models


# GGUF estimates include Q4_0 alignment and overhead. Scale the same padded
# 32-value blocks for the active K and V precision.
_KV_BLOCK_BYTES = {"q4_0": 18, "q8_0": 34, "f16": 64}


def kv_mode(value=None):
    mode = os.getenv("PIHARNESS_KV_CACHE", "auto") if value is None else value
    if not isinstance(mode, str) or mode.lower() not in (*_KV_BLOCK_BYTES, "auto"):
        raise ValueError("PIHARNESS_KV_CACHE must be q4_0, q8_0, f16 or auto")
    return mode.lower()


def kv_bytes(q4_bytes, precision):
    # Plan the requested window first. Auto may upgrade to Q8 if it fits
    # without reducing that window or spending the compute reserve.
    return q4_bytes * _KV_BLOCK_BYTES["q4_0" if precision == "auto" else precision] / 18


def select_kv(model, projector, context, mode, *, gpu=None):
    if mode != "auto":
        return mode
    gpu = gpu if gpu is not None else hardware.gpu_memory()
    limit = gguf._model_context_limit(model)
    if not gpu[1] or not limit or limit[1] <= 0:
        return "q4_0"
    return automatic_kv(context, gpu, limit, gguf.weight_bytes(model, projector))


def automatic_kv(context, gpu, limit, weight_bytes):
    free, total = gpu
    if total and limit and limit[1] > 0:
        budget = (free - 768) * 1024**2 - weight_bytes
        if context * kv_bytes(limit[1], "q8_0") <= budget:
            return "q8_0"
    return "q4_0"


def _context_cache_budget_mb(model: Path | None = None, projector: Path | None = None) -> int:
    gpu = hardware.gpu_memory()
    weights = sum(p.stat().st_size for p in gguf.weight_files(model, projector) if p.is_file()) // 1024**2
    return cache_budget_mb(gpu, weights)


def cache_budget_mb(gpu, weights_mb):
    vram, total = gpu
    if total:
        # Leave space for compute buffers and the desktop before allocating KV.
        return max(0, min(8192, vram - weights_mb - 768))
    ram = hardware.available_system_memory_mb()
    if ram:
        return max(0, min(2048, (ram - weights_mb - 1024) // 4))
    return 512


def recommended_context_size(model: Path | None = None, projector: Path | None = None) -> int:
    return context_for_limit(model, gguf._model_context_limit(model),
                             lambda: _context_cache_budget_mb(model, projector))


def context_for_limit(model, model_limit, budget_mb):
    if model_limit:
        context_limit, bytes_per_token = model_limit
        if context_limit <= 4096:
            return context_limit
        if bytes_per_token > 0:
            cache_budget_bytes = budget_mb() * 1024**2
            estimated_limit = int(cache_budget_bytes / kv_bytes(bytes_per_token, kv_mode()))
            selected = min(context_limit, estimated_limit)
            if selected < 4096:
                print("[WARN] Estimated KV budget is below 4096 tokens. CPU offload may be required.")
                return 4096
            return selected // 1024 * 1024
        return min(context_limit, config.DEFAULT_CONTEXT_SIZE)
    if model and models.is_bonsai_27b(model):
        return min(config.MAX_CONTEXT_SIZE, 49152)
    return config.DEFAULT_CONTEXT_SIZE


def recommended_max_tokens(model: Path, context_window: int) -> int:
    return max(1, min(context_window // 4, 16384))


def llama_model_args(model: Path) -> list[str]:
    args = ["--reasoning", "off"]
    if models.is_bonsai_27b(model):
        args[:0] = ["--temp", "0.7", "--top-p", "0.8", "--top-k", "20",
                    "--presence-penalty", "1.5", "--repeat-penalty", "1.0",
                    "--min-p", "0.0", "--image-min-tokens", "1024"]
    return args


def _gpu_args(layers, fit, *options, precision=None):
    kind = kv_mode(precision)
    if kind == "auto":
        kind = "q4_0"
    return ["--n-gpu-layers", layers, "--fit", fit, *options,
            "--cache-type-k", kind, "--cache-type-v", kind, "--flash-attn", "on"]


def llama_memory_args(fit_target_mb: int | None = None, *, precision=None) -> list[str]:
    target = fit_target_mb if fit_target_mb is not None else config.GPU_FIT_TARGET_MB
    return _gpu_args("auto", "on", "--fit-target", str(target), precision=precision)


def llama_full_gpu_args(*, precision=None) -> list[str]:
    return _gpu_args("all", "off", precision=precision)


def context_size(model: Path | None = None, projector: Path | None = None) -> int:
    override = os.getenv("CTX_SIZE")
    if not override:
        return recommended_context_size(model, projector)
    selected = int(override)
    model_limit = gguf._model_context_limit(model)
    maximum = min(model_limit[0], config.MAX_CONTEXT_SIZE) if model_limit else config.MAX_CONTEXT_SIZE
    return min(max(selected, config.MIN_CONTEXT_SIZE), maximum)


def print_hardware_profile(model: Path | None = None, selected: int | None = None) -> None:
    vram = hardware.gpu_memory_mb()
    ram = hardware.system_memory_mb()
    selected = selected or context_size(model)
    source = "CTX_SIZE override" if os.getenv("CTX_SIZE") else "automatic profile"
    print(f"Hardware profile: VRAM {vram or 'unknown'} MiB, RAM {ram or 'unknown'} MiB")
    print(f"Context window: {selected} tokens ({source})")
