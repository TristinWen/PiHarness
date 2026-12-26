from __future__ import annotations

from pathlib import Path
import os
import re
import shutil

from . import config, gguf


_BONSAI_2 = "ternarybonsai227b"
_BONSAI_25 = "ternarybonsai2527b"
_BONSAI_IDS = {_BONSAI_2: config.MODEL_ID, _BONSAI_25: "bonsai-2.5-27b"}


def model_family(path: Path) -> str:
    normalized = re.sub(r"[^a-z0-9]", "", path.name.lower())
    return next((family for family in (*_BONSAI_IDS, "ornith159b") if family in normalized), "")


def is_bonsai_2_27b(model: Path) -> bool:
    return model_family(model) == _BONSAI_2


def is_bonsai_25_27b(model: Path) -> bool:
    return model_family(model) == _BONSAI_25


def is_bonsai_27b(model: Path) -> bool:
    return model_family(model) in _BONSAI_IDS


def model_id(model: Path) -> str:
    family = model_family(model)
    if family in _BONSAI_IDS:
        return _BONSAI_IDS[family]
    stem = re.sub(r"[^a-z0-9]+", "-", model.stem.lower()).strip("-")
    return stem or "local-gguf"


def ensure_default_models() -> None:
    config.MODELS.mkdir(parents=True, exist_ok=True)
    for staged in config.MANUAL_MODELS.glob("*.gguf"):
        target = config.MODELS / staged.name
        if not target.exists():
            print(f"Using manually staged model: {staged}")
            shutil.move(str(staged), target)


def available_models() -> list[Path]:
    """Return launchable main models, excluding vision projector GGUF files."""
    return sorted(
        (path.resolve() for path in config.MODELS.glob("*.gguf") if valid_gguf(path, projector=False)),
        key=lambda path: path.name.lower(),
    )


def launch_default() -> tuple[Path | None, str]:
    """Read the local pin without importing Tk or overriding explicit launcher options."""
    try:
        settings = config.read_settings(config.LOCAL / "desktop.json")
    except (OSError, ValueError):
        return None, ""
    saved = settings.get("default_model")
    if not isinstance(saved, str) or not saved or not Path(saved).is_absolute():
        return None, ""
    model = Path(saved)
    if not valid_gguf(model, projector=False):
        return None, ""
    context = settings.get("ctx:" + saved, "")
    if not (isinstance(context, str) and context.isdecimal() and len(context) <= 6
            and config.MIN_CONTEXT_SIZE <= int(context) <= config.MAX_CONTEXT_SIZE):
        context = ""
    return model, context


def choose_gguf(title: str, initial: Path) -> Path | None:
    try:
        import tkinter as tk
        from tkinter import filedialog
        window = tk.Tk()
        window.withdraw()
        window.attributes("-topmost", True)
        selected = filedialog.askopenfilename(
            title=title,
            initialdir=str(initial if initial.is_dir() else config.ROOT),
            filetypes=(("GGUF models", "*.gguf"), ("All files", "*.*")),
        )
        window.destroy()
        return Path(selected).resolve() if selected else None
    except Exception as error:
        print(f"File picker unavailable: {error}")
        entered = input(f"{title}\nPaste the full path, or press Enter to cancel: ").strip().strip('"')
        return Path(entered).expanduser().resolve() if entered else None


def _gguf_files(path: Path, *, projector: bool) -> tuple[Path, ...]:
    # Projectors are commonly named either `mmproj-<model>` or
    # `<model>-mmproj-<precision>`. Exclude both forms from the main-model list.
    is_projector = bool(re.search(r"(?:^|[-_. ])mmproj(?:[-_. ]|$)", path.stem, re.IGNORECASE))
    if is_projector != projector or path.suffix.lower() != ".gguf" or not path.is_file():
        kind = "vision projector" if projector else "GGUF model"
        raise RuntimeError(f"Selected {kind} is missing or invalid: {path}")
    try:
        return gguf.weight_files(path)
    except (OSError, ValueError) as error:
        raise RuntimeError(str(error)) from error


def valid_gguf(path: Path | None, *, projector: bool) -> bool:
    if not path:
        return False
    try:
        _gguf_files(path, projector=projector)
        return True
    except RuntimeError:
        return False


_GENERIC_PROJECTOR = re.compile(r"^mmproj[-_. ]*model(?:[-_. ]|$)", re.IGNORECASE)


def cross_generation(model: Path, projector: Path) -> bool:
    """Reject known cross-generation pairs while still allowing custom projectors."""
    return is_bonsai_27b(model) and is_bonsai_27b(projector) and model_family(model) != model_family(projector)


def projector_matches(model: Path, projector: Path) -> bool:
    family = model_family(model)
    projector_name = re.sub(r"[^a-z0-9]", "", projector.name.lower())
    if family in _BONSAI_IDS:
        # "Bonsai-2" alone is also a prefix of "Bonsai-2.5". Require the
        # complete generation and size before pairing a named projector.
        return family.removeprefix("ternary") in projector_name
    if family and family in projector_name:
        return True

    # MiniCPM-V GGUF releases commonly use the generic projector filename
    # `mmproj-model-f16.gguf`, which does not contain the model family name.
    # Associate that naming convention specifically with MiniCPM-V 4.7 rather
    # than treating every generic projector as compatible with every model.
    if _GENERIC_PROJECTOR.match(projector.stem):
        return bool(re.search(r"minicpm[-_. ]?v[-_. ]?4[-_. ]?7", model.stem.lower()))

    # Conventional projector names are `mmproj-<model identity>-<precision>`.
    # Match that identity against the main filename without assuming a fixed
    # catalog of supported model families.
    stem = re.sub(r"(?:^|[-_. ])mmproj(?=$|[-_. ])", "", projector.stem, flags=re.IGNORECASE)
    stem = re.sub(r"[-_. ]q[0-9]+_[0-9]+$", "", stem, flags=re.IGNORECASE)
    tokens = [token.lower() for token in re.findall(r"[a-zA-Z]+\d*[a-zA-Z]*|\d+[a-zA-Z]*", stem)]
    precision = {"bf16", "f16", "fp16", "f32", "fp32", "q4", "q5", "q6", "q8"}
    while tokens and (tokens[-1] in precision or re.fullmatch(r"q\d+[a-z0-9]*", tokens[-1])):
        tokens.pop()
    identity = "".join(tokens)
    model_name = re.sub(r"[^a-z0-9]", "", model.stem.lower())
    return len(identity) >= 4 and identity in model_name


def matching_projectors(model: Path) -> list[Path]:
    projectors = [path.resolve() for path in config.MODELS.glob("*.gguf") if valid_gguf(path, projector=True)]
    direct_matches = sorted(
        (path for path in projectors if projector_matches(model, path)),
        key=lambda path: path.name.lower(),
    )
    if direct_matches or not any(_GENERIC_PROJECTOR.match(path.stem) for path in projectors):
        return direct_matches

    # Some GGUF publishers use generic names such as `mmproj-model-f16.gguf`.
    # Pair by elimination only when exactly one main model and one projector
    # remain unmatched; otherwise guessing could attach an incompatible vision
    # encoder to a model.
    candidates = available_models()
    selected = model.resolve()
    if candidates.count(selected) != 1:
        return []
    matched = set()
    for candidate in candidates:
        if candidate == model:
            continue  # Already checked every projector for this model above.
        paired = False
        for projector in projectors:
            if paired and projector in matched:
                continue
            if projector_matches(candidate, projector):
                matched.add(projector)
                paired = True
        if not paired and candidate != selected:
            return []
        if paired and candidate == selected:
            return []
    remaining = [path for path in projectors if path not in matched]
    if len(remaining) == 1 and _GENERIC_PROJECTOR.match(remaining[0].stem):
        return remaining
    return []


def validate_weights(model: Path, projector: Path | None) -> None:
    """Run the same shard checks before inference and manual calibration."""
    for path, is_projector in ((model, False), (projector, True)):
        if path:
            files = _gguf_files(path, projector=is_projector)
            if len(files) > 1 and gguf.gguf_context_metadata(path) is None:
                raise RuntimeError(f"Invalid or inconsistent GGUF shard metadata: {path}")


def resolve_models() -> tuple[Path, Path | None]:
    ensure_default_models()
    selected = os.getenv("PIHARNESS_MODEL")
    if selected:
        model = Path(selected).resolve()
    else:
        models = available_models()
        if not models:
            raise RuntimeError(f"No main GGUF model found in {config.MODELS}")
        # Unattended discovery stays within this installation's model library.
        # Explicit selections from Browse GGUF arrive via PIHARNESS_MODEL.
        pinned, _ = launch_default()
        model = pinned if pinned in models else models[0]
    projector_value = os.getenv("PIHARNESS_MMPROJ")
    projector = Path(projector_value).resolve() if projector_value else None
    validate_weights(model, projector)
    if (projector and os.getenv("PIHARNESS_MANUAL_PAIR") != "1" and not projector_matches(model, projector)
            and projector not in matching_projectors(model)):
        raise RuntimeError(f"Vision projector does not match selected model: {projector}")
    return model, projector


def inspect_model(model, projector=None):
    from . import memory, hardware
    meta = gguf.gguf_context_metadata(model) or {}
    limit = gguf._model_context_limit(model)
    ctx = memory.recommended_context_size(model, projector)
    size = gguf.weight_bytes(model, projector) / 1024**2
    free, total = hardware.gpu_memory()
    precision = memory.select_kv(model, projector, ctx, memory.kv_mode(), gpu=(free, total))
    kv = memory.kv_bytes(limit[1], precision) if limit else 0
    estimate = round(size + 768 + kv * ctx / 1024**2) if kv else None
    quant = re.search(r"(?i)(?:^|[-.])((?:I|PT)?Q\d[\w]*|BF16|F16|F32)(?:[-.]|$)", model.stem)
    return {"GGUF": model.name, "Architecture": meta.get("general.architecture"),
            "Parameters": meta.get("parameters") or meta.get("general.size_label"),
            "Quantization (filename)": quant[1] if quant else None, "GGUF file_type": meta.get("general.file_type"),
            "Context limit": limit[0] if limit else None, "Recommended context": ctx,
            "Free / total VRAM (MiB)": f"{free} / {total}", "Estimated GPU budget (MiB)": estimate,
            "GPU fit": ("Likely" if estimate <= free else "Offload advised") if estimate and total else None,
            "Matching projectors": ", ".join(p.name for p in matching_projectors(model))}
