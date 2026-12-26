"""Incremental, read-only Unity Assets search. No editor or project code runs."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time

from . import config
from .unity import linked


_ENTRY_LIMIT = 100_000
_FILE_LIMIT = 20_000
_ITEM_LIMIT = 120_000
_READ_LIMIT = 128 << 20
_CACHE_LIMIT = 24 << 20
_READ_SECONDS = 6
_SIZES = {".cs": 512 << 10, ".cs.meta": 32 << 10, ".unity": 8 << 20, ".prefab": 8 << 20}
_GUID = re.compile(r"(?m)^guid:[ \t]*([a-fA-F0-9]{32})\b")
_SCRIPT = re.compile(r"(?m)^[ \t]*m_Script:[ \t]*\{[^\n}]{0,100}\bguid:[ \t]*([a-fA-F0-9]{32})\b")
# Cheap navigation hints, not a full C# parser. Preserve line numbers when
# removing comments, strings and chars before looking for declarations.
_LITERAL = re.compile(r"""//[^\n]*|/\*.*?(?:\*/|\Z)|@"(?:""|[^"])*"|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'""", re.S)
_DECLARATION = re.compile(
    r"\b(?:class|struct|interface|enum|record)\s+(?:(?:class|struct)\s+)?(?P<type>@?[^\W\d]\w*)"
    r"|\b(?P<result>\w+)(?:<[^;{}()]{1,160}>)?(?:\[\])?\??\s+"
    r"(?P<method>@?[^\W\d]\w*)\s*(?:<[^;{}()]{1,160}>)?\s*\("
)


def _extract(path: Path, kind: str, size: int) -> list[str]:
    with path.open("rb") as stream:
        raw = stream.read(size + 1)
    if len(raw) != size:
        raise OSError("Asset changed during read")
    text = raw.decode("utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")
    if "\x00" in text:
        raise ValueError("Binary asset")
    if kind == ".cs.meta":
        match = _GUID.search(text)
        return [match[1].lower()] if match else []
    if kind != ".cs":
        return list(dict.fromkeys(m[1].lower() for m in _SCRIPT.finditer(text)))
    text = _LITERAL.sub(lambda m: " " + "\n" * m[0].count("\n"), text)
    line, last = 1, 0
    symbols = []
    for m in _DECLARATION.finditer(text):
        if m["result"] in {"new", "return", "throw", "await", "yield", "else", "using", "case"}:
            continue
        line += text.count("\n", last, m.start())
        last = m.start()
        symbol = m["type"] or m["method"] + "()"
        symbols.append(f"{symbol[:128]}:{line}")
    return symbols


def _link(info) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def _files(root: Path):
    assets = root / "Assets"
    if not assets.is_dir() or _link(assets.lstat()):
        raise ValueError("Select a Unity project with an Assets directory")
    pending = [assets]
    entries = _ENTRY_LIMIT
    files = []
    partial = False
    while pending:
        try:
            with os.scandir(pending.pop()) as folder:
                for entry in folder:
                    entries -= 1
                    if entries < 0 or len(files) >= _FILE_LIMIT:
                        return files, True
                    if entry.name.startswith(".") or entry.name.endswith("~"):
                        continue
                    lower = entry.name.lower()
                    kind = next((k for k in _SIZES if lower.endswith(k)), None)
                    if not kind and not entry.is_dir(follow_symlinks=False):
                        continue
                    info = entry.stat(follow_symlinks=False)
                    if _link(info):
                        continue
                    path = Path(entry.path)
                    if stat.S_ISDIR(info.st_mode):
                        pending.append(path)
                    elif kind and stat.S_ISREG(info.st_mode):
                        name = path.relative_to(root).as_posix()
                        if info.st_size <= _SIZES[kind] and len(name) <= 500:
                            files.append((name, kind, info))
                        else:
                            partial = True
        except OSError:
            partial = True
    return files, partial


def _load(cache: Path) -> dict:
    try:
        info = cache.lstat()
        if stat.S_ISREG(info.st_mode) and info.st_size <= _CACHE_LIMIT:
            with cache.open("rb") as stream:
                records = json.loads(stream.read(info.st_size + 1))
            if isinstance(records, dict):
                return records
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _refresh(root: Path):
    files, partial = _files(root)
    key = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()[:20]
    cache = config.LOCAL / "unity-index" / f"v1-{key}.json"
    safe_cache = not any(d.exists() and linked(d) for d in (config.LOCAL, cache.parent, cache))
    previous = _load(cache) if safe_cache else {}
    records = {}
    remaining, items = _READ_LIMIT, _ITEM_LIMIT
    pending = 0
    deadline = time.monotonic() + _READ_SECONDS
    now = time.time()
    # Continue reusing cached entries even after the foreground read budget
    # expires. Give scripts and metadata priority over large serialized scenes.
    for name, kind, info in sorted(files, key=lambda row: (not row[1].startswith(".cs"), row[0])):
        stamp = [info.st_mtime_ns, info.st_size]
        entry = previous.get(name)
        values = None
        if isinstance(entry, list) and len(entry) == 3 and entry[:2] == stamp:
            cached = entry[2]
            # A null is invalid text. A timestamp backs off transient read
            # failures. Both are invalidated immediately by a file change.
            if cached is None or (isinstance(cached, int) and cached > now):
                records[name] = entry
                partial = True
                continue
            if isinstance(cached, list) and all(isinstance(s, str) for s in cached):
                values = cached
        if values is None:
            if info.st_size > remaining or time.monotonic() >= deadline:
                pending += 1
                continue
            remaining -= info.st_size
            try:
                values = _extract(root / name, kind, info.st_size)
            except (OSError, ValueError) as exc:
                records[name] = [*stamp, int(now) + 60 if isinstance(exc, OSError) else None]
                partial = True
                continue
        if len(values) > items:
            partial = True
            break  # Hard cap. Never cache truncated records as complete.
        items -= len(values)
        records[name] = [*stamp, values]
    saved = False
    if safe_cache and previous != records:
        data = json.dumps(records, ensure_ascii=False, separators=(",", ":")).encode()
        if len(data) <= _CACHE_LIMIT:
            try:
                config.atomic_write(cache, data)
                saved = True
            except OSError:
                pass  # Read-only installation. Results are still usable.
    status = []
    if partial:
        status.append("some assets skipped")
    if pending:
        status.append(f"{pending} pending, " + ("repeat search to continue" if saved else "cache unavailable"))
    return {k: v[2] for k, v in records.items() if isinstance(v[2], list)}, status


def search(root: Path, query: str = "", limit: int = 12) -> str:
    """Find scripts by name, symbol, GUID or referencing prefab/scene path."""
    records, status = _refresh(root.resolve())
    terms = query[:256].replace("\\", "/").casefold().split()[:8]
    refs = {}
    for name, values in records.items():
        if name.lower().endswith((".prefab", ".unity")):
            for guid in values:
                refs.setdefault(guid, []).append(name)
    results = []
    meta = {p[:-5].casefold(): values[0] for p, values in records.items()
            if p.lower().endswith(".cs.meta") and values}
    for name, symbols in records.items():
        if not name.lower().endswith(".cs"):
            continue
        guid = meta.get(name.casefold(), "")
        scenes = refs.get(guid, [])
        direct = " ".join([name, guid, *symbols]).casefold()
        missing = [t for t in terms if t not in direct]
        if missing and not all(any(t in s.casefold() for s in scenes) for t in missing):
            continue
        rank = len(missing), Path(name).stem.casefold() not in terms, name
        results.append((rank, symbols, scenes))
    header = f"Unity scripts matching: {len(results)}"
    if status:
        header += " (partial index, " + ", ".join(status) + ")"

    def unmatched(value):
        return not any(t in value.casefold() for t in terms)

    lines = [header]
    for (_, _, name), symbols, scenes in sorted(results)[:max(1, min(24, limit))]:
        labels = sorted(symbols, key=unmatched)[:8]
        uses = sorted(scenes, key=unmatched)[:3]
        line = name
        if labels:
            line += " | " + ", ".join(labels)
        if uses:
            line += " | used by " + ", ".join(uses)
            if len(scenes) > len(uses):
                line += f" (+{len(scenes) - len(uses)})"
        lines.append(line[:640])
    return "\n".join(lines)
