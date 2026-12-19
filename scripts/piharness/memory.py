from __future__ import annotations

from pathlib import Path
import os

from . import config, gguf, hardware, models


def _context_cache_budget_mb(model: Path | None = None, projector: Path | None = None) -> int:
    ram = hardware.available_system_memory_mb()
    vram = hardware.gpu_free_memory_mb()
    weights = sum(p.stat().st_size for p in (model, projector) if p and p.is_file()) // 1024**2
    if vram:
        # Leave space for compute buffers and the desktop before allocating KV.
        return max(0, min(8192, vram - weights - 768))
    if ram:
        return max(0, min(2048, (ram - weights - 1024) // 4))
    return 512


def recommended_context_size(model: Path | None = None, projector: Path | None = None) -> int:
    model_limit = gguf._model_context_limit(model)
    if model_limit:
        context_limit, bytes_per_token = model_limit
        if bytes_per_token > 0:
            cache_budget_bytes = _context_cache_budget_mb(model, projector) * 1024**2
            estimated_limit = int(cache_budget_bytes / bytes_per_token)
            selected = min(context_limit, estimated_limit)
            if selected < 4096:
                print("[WARN] Estimated KV budget is below 4096 tokens. CPU offload may be required.")
                return 4096
            return selected // 1024 * 1024
        return min(context_limit, config.DEFAULT_CONTEXT_SIZE)
    if model and models.is_bonsai_2_27b(model):
        return min(config.MAX_CONTEXT_SIZE, 49152)
    return config.DEFAULT_CONTEXT_SIZE


def recommended_max_tokens(model: Path, context_window: int) -> int:
    return min(2048, max(1024, context_window // 8))


def llama_model_args(model: Path) -> list[str]:
    args = ["--reasoning", "off"]
    if models.is_bonsai_2_27b(model):
        args[:0] = ["--temp", "1.0", "--top-p", "0.95", "--top-k", "20",
                    "--min-p", "0.0", "--image-min-tokens", "1024"]
    return args


def llama_memory_args(fit_target_mb: int | None = None) -> list[str]:
    """Let PrismML fit GPU offload to the memory available at launch time."""
    target = fit_target_mb if fit_target_mb is not None else config.GPU_FIT_TARGET_MB
    return [
        "--n-gpu-layers", "auto",
        "--fit", "on",
        "--fit-target", str(target),
        "--cache-type-k", "q4_0",
        "--cache-type-v", "q4_0",
        "--flash-attn", "on",
    ]


def llama_full_gpu_args() -> list[str]:
    """Keep every model layer on GPU when the allocation fits."""
    return [
        "--n-gpu-layers", "all",
        "--fit", "off",
        "--cache-type-k", "q4_0",
        "--cache-type-v", "q4_0",
        "--flash-attn", "on",
    ]


def context_size(model: Path | None = None, projector: Path | None = None) -> int:
    override = os.getenv("CTX_SIZE")
    if not override:
        return recommended_context_size(model, projector)
    selected = int(override)
    model_limit = gguf._model_context_limit(model)
    maximum = min(model_limit[0], config.MAX_CONTEXT_SIZE) if model_limit else config.MAX_CONTEXT_SIZE
    return min(max(selected, min(4096, maximum)), maximum)


def print_hardware_profile(model: Path | None = None, selected: int | None = None) -> None:
    vram = hardware.gpu_memory_mb()
    ram = hardware.system_memory_mb()
    selected = selected or context_size(model)
    source = "CTX_SIZE override" if os.getenv("CTX_SIZE") else "automatic profile"
    print(f"Hardware profile: VRAM {vram or 'unknown'} MiB, RAM {ram or 'unknown'} MiB")
    print(f"Context window: {selected} tokens ({source})")
