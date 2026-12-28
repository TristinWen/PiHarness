"""Portable desktop preferences, diagnostics and opt-in release checks."""
import json
import re
import urllib.request
from . import config

FIELDS = {"profile", "mode", "language", "context", "sleep_idle", "idle_minutes", "close_on_ready", "follow_code"}


def portable(settings):
    return {k: v for k, v in settings.items() if k in FIELDS and isinstance(v, str)}


def backup(path, settings):
    with path.open("x", encoding="utf8") as stream:
        json.dump({"schema": 1, "settings": portable(settings)}, stream, indent=2)


def restore(path, current):
    if path.stat().st_size > 65536:
        raise ValueError("Backup exceeds 64 KiB")
    data = portable(config.read_settings(path))
    if not data or data.get("language", "en") not in {"zh", "en"}:
        raise ValueError("Invalid desktop backup")
    ctx = data.get("context", "")
    if ctx and (not ctx.isdecimal() or not config.MIN_CONTEXT_SIZE <= int(ctx) <= config.MAX_CONTEXT_SIZE):
        raise ValueError("Invalid context")
    return {**current, **data}


def check_updates():
    url = "https://api.github.com/repos/TristinWen/PiHarness/releases/latest"
    with urllib.request.urlopen(url, timeout=8) as response:
        tag = json.load(response)["tag_name"]
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag):
        raise ValueError("Unexpected release version")
    file = config.ROOT / "VERSION.txt"
    current = file.read_text("utf8").splitlines()[0] if file.is_file() else "Git"
    return current, tag


def newer(current, latest):
    def version(tag):
        return tuple(map(int, tag.lstrip("v").split("-")[0].split(".")))
    return version(latest) > version(current)
