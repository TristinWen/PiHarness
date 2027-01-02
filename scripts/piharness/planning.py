"""Model identity and resource policy shared by all inference entry points."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path

from . import api as platform, config, gguf, hardware, memory, runtime


def signature(model, projector, binary):
    parts = []
    files = list(gguf.weight_files(model, projector))
    if binary:
        files.append(binary)
        for name in ("llama.dll", "ggml.dll", "ggml-base.dll", "ggml-cuda.dll"):
            library = binary.with_name(name)
            if library.is_file():
                files.append(library)
    for path in files:
        info = path.stat()
        parts.append((str(path.resolve()), info.st_size, info.st_mtime_ns, info.st_ino))
    return parts


def runtime_identity(model, projector, binary, *, policy=None):
    files = signature(model, projector, binary)
    policy = policy or InferencePolicy.current()
    settings = (policy.kv, policy.speculative, policy.ubatch, policy.cache_ram, policy.low)
    return hashlib.sha256(json.dumps([files, settings]).encode()).hexdigest()


def profile_path(model: Path, projector: Path | None, *, identity=None) -> Path:
    key = (identity or runtime_identity(model, projector, runtime.runtime_dir(model) / "llama-server.exe"))[:20]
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
            recommended = result["recommended"]
            if type(recommended) is not int or not config.MIN_CONTEXT_SIZE <= recommended <= config.MAX_CONTEXT_SIZE:
                raise ValueError("Invalid measured context")
            return min(auto, recommended)
        except (OSError, ValueError, KeyError, TypeError):
            print("[WARN] No valid benchmark. Using balanced settings.")
    elif mode == "fast":
        return min(auto, 8192)
    elif mode == "low":
        return min(auto, 4096)
    elif mode == "long":
        limit = platform._model_context_limit(model)
        # Beyond 64K require a matching cache budget. Doubling there can
        # silently push most of a large model onto the CPU.
        ceiling = min(limit[0] if limit else auto, 131072)
        target = min(ceiling, max(auto, min(auto * 2, 65536)))
        if target >= 65536:
            return max(size for size in (65536, 98304, 131072) if size <= target)
        return target
    elif mode != "balanced":
        raise ValueError("PIHARNESS_PROFILE must be balanced, fast, low, long or measured")
    return min(auto, 65536)


def fit_cache(identity, context, precision):
    key = hashlib.sha256(json.dumps([identity, context, precision]).encode()).hexdigest()[:24]
    return platform.LOGS.parent / "fits" / (key + ".json")


def full_gpu_environment(env, model, projector):
    """Avoid keeping a second mapped copy of GPU weights resident under RAM pressure."""
    if any("LLAMA_ARG_" + key in env for key in ("LOAD_MODE", "MMAP", "MLOCK", "DIO")):
        return env
    available, total = hardware.system_memory()
    # Allow for the host prompt cache, inference buffers and the Pi session.
    # Older servers without LOAD_MODE ignore the hint. Leave CPU offload alone.
    if total and (available - 3072) * 1024**2 < gguf.weight_bytes(model, projector):
        return {**env, "LLAMA_ARG_LOAD_MODE": "none"}
    return env


def pressure(model, projector, context, *, gpu=None, precision=None):
    """Estimate headroom after weights and KV, before runtime compute buffers."""
    free, total = gpu if gpu is not None else hardware.gpu_memory()
    if not total:
        return None
    weights = gguf.weight_bytes(model, projector)
    metadata = platform._model_context_limit(model)
    if precision is None:
        precision = memory.select_kv(model, projector, context, memory.kv_mode(), gpu=(free, total))
    kv = context * memory.kv_bytes(metadata[1], precision) if metadata else 0
    return free - (weights + kv) / 1024**2


@dataclass(frozen=True)
class InferencePolicy:
    """Stable launch choices, independent of memory consumed by an active model."""
    plan: str | None
    low: bool
    ubatch: str | None
    cache_ram: str | None
    kv: str = "auto"
    speculative: str = "off"
    idle_seconds: int = 0

    def __post_init__(self):
        if type(self.idle_seconds) is not int or not 0 <= self.idle_seconds <= 86400:
            raise ValueError("Invalid background idle timeout")
        if self.speculative not in ("off", "ngram"):
            raise ValueError("PIHARNESS_SPECULATIVE must be off or ngram")
        if self.ubatch is not None and (not isinstance(self.ubatch, str)
                                        or not self.ubatch.isdecimal() or int(self.ubatch) <= 0):
            raise ValueError("LLAMA_ARG_UBATCH must be a positive integer")
        if self.cache_ram is not None and (not isinstance(self.cache_ram, str)
                                           or self.cache_ram != "-1" and not self.cache_ram.isdecimal()):
            raise ValueError("LLAMA_ARG_CACHE_RAM must be -1 or a nonnegative integer")

    @classmethod
    def current(cls):
        plan = os.getenv("PIHARNESS_PLANNED_PROFILE") or None
        low = (plan or os.getenv("PIHARNESS_PROFILE", "")).lower() == "low"
        return cls(plan, low, os.getenv("LLAMA_ARG_UBATCH") or None, os.getenv("LLAMA_ARG_CACHE_RAM") or None,
                   memory.kv_mode(), os.getenv("PIHARNESS_SPECULATIVE", "off").lower(),
                   int(os.getenv("PIHARNESS_IDLE_SECONDS", "0")))

    @classmethod
    def saved(cls, state):
        plan = state.get("plan")
        return cls(plan, state.get("low", plan == "low"), state.get("ubatch"), state.get("cache_ram"),
                   memory.kv_mode(state.get("kv", "q4_0")), state.get("speculative", "off"),
                   state.get("idle_seconds", 0))

    def prompt_cache_mb(self):
        if self.cache_ram is not None:
            return self.cache_ram
        available, total = hardware.system_memory()
        if not total:
            return None
        # This is a ceiling for host prompt history, separate from the GPU KV cache.
        ceiling = 512 if self.low else 8192
        return str(min(ceiling, available // 512 * 128))

    def environment(self):
        env = os.environ.copy()
        # Older servers ignore unrecognized environment options.
        for key, value in (("LLAMA_ARG_UBATCH", self.ubatch), ("LLAMA_ARG_CACHE_RAM", self.prompt_cache_mb())):
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        return env

    def microbatch_args(self, headroom):
        if self.ubatch:
            return []
        if self.low or headroom is not None and headroom < 256:
            return ["--ubatch-size", "128"]
        if headroom is not None and headroom < 768:
            return ["--ubatch-size", "256"]
        return []

    def server_batch_args(self, model, projector, context, headroom, *, identity=None, precision=None,
                          benchmark=False, trial=None):
        """Apply only a measured reduction within the current memory policy."""
        fallback = self.microbatch_args(headroom)
        # CUDA allocates additional attention scratch space at first prefill.
        # A successful 64K load alone does not guarantee a full Pi prompt fits.
        if context >= 65536 and not fallback and not self.ubatch:
            fallback = ["--ubatch-size", "256"]
        if self.ubatch or self.low or headroom is None:
            return fallback
        baseline = fallback[-1] if fallback else "runtime default"
        if benchmark:
            choice = trial
        else:
            try:
                data = json.loads(profile_path(model, projector, identity=identity).read_text("utf8"))
                tuning = data["batch_tuning"]
                previous = tuning["headroom_mb"]
                if (tuning["context"] != context or tuning["baseline"] != baseline
                        or tuning.get("kv", "q4_0") != precision
                        or not isinstance(previous, (int, float)) or abs(previous - headroom) >= 512):
                    return fallback
                choice = tuning["ubatch"]
            except (OSError, KeyError, TypeError, ValueError):
                return fallback
        if choice not in batch_candidates(baseline):
            return fallback
        return ["--ubatch-size", choice]


def batch_candidates(baseline):
    return {"runtime default": ("128", "256"), "256": ("128",), "128": ("64",)}.get(baseline, ())


def preferred_fit(record, headroom, ubatch):
    """Retry full offload after VRAM has recovered or the compute batch changed."""
    previous = record.get("headroom_mb")
    if (headroom is None or not isinstance(previous, (int, float))
            or headroom >= previous + platform.GPU_FIT_TARGET_MB or record.get("ubatch") != ubatch):
        return None
    return record.get("profile")


def load_attempts(context, automatic, headroom, preferred=None):
    """Avoid forcing all layers into VRAM when even the weights cannot fit."""
    targets = [("balanced fallback", platform.GPU_FIT_TARGET_MB),
               ("safe fallback", platform.GPU_FIT_FALLBACK_TARGET_MB)]
    if headroom is None or headroom >= 0:
        targets.insert(0, ("full GPU", None))
    # After an allocation failure, never retry the same window with a smaller
    # safety margin. preferred_fit already resets the order when VRAM recovers.
    start = next((index for index, (label, _) in enumerate(targets) if label == preferred), 0)
    targets = targets[start:]
    plans = [(label, target, context) for label, target in targets]
    # Keep nearby usable windows before dropping to the next power of two.
    for kib in (128, 96, 80, 64, 56, 48, 40, 32, 24, 16, 8, 4):
        if not automatic or kib * 1024 >= context:
            continue
        context = kib * 1024
        plans.append(("smaller context", platform.GPU_FIT_FALLBACK_TARGET_MB, context))
    return plans
