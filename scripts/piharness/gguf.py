from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import os
import re
import struct

from . import config


_SPLIT = re.compile(r"-([0-9]{5})-of-([0-9]{5})$", re.IGNORECASE)


def weight_files(model: Path | None, projector: Path | None = None) -> tuple[Path, ...]:
    """Expand llama.cpp's numbered GGUF sets without parsing vocabularies during discovery."""
    files = []
    for path in (model, projector):
        if not path:
            continue
        match = _SPLIT.search(path.stem)
        if not match:
            files.append(path)
            continue
        index, count = map(int, match.groups())
        if index != 1 or not 1 <= count <= 65535:
            raise ValueError(f"Select the first shard of a valid GGUF set: {path}")
        # Filenames are one-based. Keep the publisher's original prefix and suffix.
        prefix, suffix = path.name[:match.start(1)], path.name[match.end(1):]
        for number in range(1, count + 1):
            shard = path.with_name(f"{prefix}{number:05d}{suffix}")
            if not shard.is_file():
                raise FileNotFoundError(f"Missing GGUF shard: {shard}")
            files.append(shard)
    return tuple(files)


def weight_bytes(model: Path | None, projector: Path | None = None) -> int:
    return sum(path.stat().st_size for path in weight_files(model, projector))


def _read_gguf_string(stream) -> str:
    raw_length = stream.read(8)
    if len(raw_length) != 8:
        raise ValueError("truncated GGUF string length")
    length = struct.unpack("<Q", raw_length)[0]
    if length > 16 * 1024 * 1024:
        raise ValueError("unreasonably large GGUF metadata string")
    value = stream.read(length)
    if len(value) != length:
        raise ValueError("truncated GGUF string")
    return value.decode("utf-8")


_GGUF_SCALAR_FORMATS = {
    0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i",
    6: "f", 7: "?", 10: "Q", 11: "q", 12: "d",
}
_GGUF_SCALAR_SIZES = {kind: struct.calcsize("<" + fmt) for kind, fmt in _GGUF_SCALAR_FORMATS.items()}


def _skip_string_array(stream, count: int) -> None:
    """Walk tokenizer lengths in memory without loading the vocabulary or tensor data."""
    length_at = struct.Struct("<Q").unpack_from
    while count:
        # Even empty strings take eight bytes, so this cannot read past the array.
        size = min(count * 8, 256 * 1024)
        block = stream.read(size)
        if len(block) != size:
            raise ValueError("truncated GGUF string array")
        offset = 0
        last_prefix = size - 8
        while offset <= last_prefix:
            offset += 8 + length_at(block, offset)[0]
            count -= 1
        # Skip the final payload or rewind a partial length prefix.
        if offset != size:
            stream.seek(offset - size, os.SEEK_CUR)


def _skip_gguf_value(stream, value_type: int) -> None:
    if value_type in _GGUF_SCALAR_SIZES:
        stream.seek(_GGUF_SCALAR_SIZES[value_type], os.SEEK_CUR)
    elif value_type == 8:
        raw_length = stream.read(8)
        if len(raw_length) != 8:
            raise ValueError("truncated GGUF string length")
        stream.seek(struct.unpack("<Q", raw_length)[0], os.SEEK_CUR)
    elif value_type == 9:
        raw = stream.read(12)
        if len(raw) != 12:
            raise ValueError("truncated GGUF array header")
        item_type, count = struct.unpack("<IQ", raw)
        if item_type == 8:
            _skip_string_array(stream, count)
        elif item_type in _GGUF_SCALAR_SIZES:
            stream.seek(_GGUF_SCALAR_SIZES[item_type] * count, os.SEEK_CUR)
        else:
            raise ValueError("unsupported GGUF array item type")
    else:
        raise ValueError("unsupported GGUF metadata type")


def gguf_context_metadata(model: Path) -> dict[str, int | str] | None:
    """Use the first shard's context metadata and count tensors across the entire set."""
    try:
        files = weight_files(model)
        first = None
        parameters = 0
        for index, path in enumerate(files):
            stat = path.stat()
            metadata = _cached_gguf_context_metadata(str(path.resolve()), stat.st_size, stat.st_mtime_ns)
            if metadata is None or len(files) == 1:
                return metadata
            # Unlike filenames, GGUF split.no is zero-based.
            if (metadata.get("split.no") != index or metadata.get("split.count") != len(files)
                    or "parameters" not in metadata):
                return None
            if index == 0:
                first = metadata
            parameters += metadata["parameters"]
        return {**first, "parameters": parameters} if first else None
    except (OSError, ValueError):
        return None


@lru_cache(maxsize=64)
def _cached_gguf_context_metadata(path: str, _size: int, _mtime_ns: int) -> dict[str, int | str] | None:
    try:
        with Path(path).open("rb") as stream:
            header = stream.read(24)
            if len(header) != 24 or header[:4] != b"GGUF":
                return None
            version, _tensor_count, metadata_count = struct.unpack("<IQQ", header[4:])
            if version not in (2, 3) or metadata_count > 100_000:
                return None

            values: dict[str, int | str] = {}
            for _ in range(metadata_count):
                key = _read_gguf_string(stream)
                raw_type = stream.read(4)
                if len(raw_type) != 4:
                    return None
                value_type = struct.unpack("<I", raw_type)[0]
                relevant = (
                    key in {"general.architecture", "general.file_type", "general.size_label", "general.name"}
                    or key in {"split.no", "split.count"}
                    or key.endswith(".context_length")
                    or key.endswith(".embedding_length")
                    or key.endswith(".block_count")
                    or key.endswith(".attention.head_count")
                    or key.endswith(".attention.head_count_kv")
                    or key.endswith(".attention.key_length")
                    or key.endswith(".attention.value_length")
                )
                if relevant and value_type == 8:
                    values[key] = _read_gguf_string(stream)
                elif relevant and value_type in _GGUF_SCALAR_FORMATS:
                    raw = stream.read(_GGUF_SCALAR_SIZES[value_type])
                    if len(raw) != _GGUF_SCALAR_SIZES[value_type]:
                        return None
                    values[key] = struct.unpack("<" + _GGUF_SCALAR_FORMATS[value_type], raw)[0]
                else:
                    _skip_gguf_value(stream, value_type)
            # A metadata-only first shard is valid when split with --no-tensor-first-split.
            if 0 < _tensor_count <= 250000 or (_tensor_count == 0 and "split.count" in values):
                from math import prod
                parameters = 0
                for _ in range(_tensor_count):
                    _read_gguf_string(stream)
                    rank, = struct.unpack("<I", stream.read(4))
                    if not 1 <= rank <= 4:
                        return None
                    parameters += prod(struct.unpack("<" + "Q" * rank, stream.read(8 * rank)))
                    stream.seek(12, os.SEEK_CUR)
                values["parameters"] = parameters
            # Seeking over the final metadata payload can succeed past EOF.
            return values if stream.tell() <= _size else None
    except (OSError, UnicodeDecodeError, ValueError, struct.error, OverflowError):
        return None


def _model_context_limit(model: Path | None) -> tuple[int, float] | None:
    if not model:
        return None
    metadata = gguf_context_metadata(model)
    if not metadata:
        return None
    architecture = metadata.get("general.architecture")
    if not isinstance(architecture, str):
        return None
    prefix = f"{architecture}."
    context_length = metadata.get(prefix + "context_length")
    if not isinstance(context_length, int) or context_length < 4096:
        return None

    layers = metadata.get(prefix + "block_count")
    embedding = metadata.get(prefix + "embedding_length")
    heads = metadata.get(prefix + "attention.head_count")
    kv_heads = metadata.get(prefix + "attention.head_count_kv", heads)
    key_length = metadata.get(prefix + "attention.key_length")
    value_length = metadata.get(prefix + "attention.value_length")
    if not isinstance(key_length, int) and isinstance(embedding, int) and isinstance(heads, int) and heads:
        key_length = embedding // heads
    if not isinstance(value_length, int):
        value_length = key_length
    if not all(isinstance(value, int) and value > 0 for value in (layers, kv_heads, key_length, value_length)):
        return min(context_length, config.MAX_CONTEXT_SIZE), 0.0

    # Runtime uses Q4_0 K/V caches (18 bytes per 32 values); include 25% for
    # alignment and backend bookkeeping so the estimate remains conservative.
    bytes_per_token = layers * kv_heads * (key_length + value_length) * (18 / 32) * 1.25
    return min(context_length, config.MAX_CONTEXT_SIZE), bytes_per_token
