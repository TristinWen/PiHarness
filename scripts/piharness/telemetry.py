"""Bounded Windows and llama-server dashboard samples."""
import ctypes
import os
import re
from . import config

_previous = None


def cpu():
    global _previous
    if os.name != "nt":
        return None
    idle, kernel, user = (ctypes.c_ulonglong() for _ in range(3))
    if not ctypes.windll.kernel32.GetSystemTimes(*map(ctypes.byref, (idle, kernel, user))):
        return None
    before = _previous
    _previous = idle.value, kernel.value + user.value
    if before and _previous[1] > before[1]:
        return round(100 * (1 - (idle.value - before[0]) / (_previous[1] - before[1])))


def server_stats(active):
    try:
        with (config.LOGS / "llama-server.log").open("rb") as stream:
            stream.seek(max(0, os.fstat(stream.fileno()).st_size - 32768))
            log = stream.read().decode(errors="ignore")
    except OSError:
        return ""
    if not active:
        return ""
    speed = re.findall(r"(?<!prompt )eval time\s*=.*?([\d.]+) tokens per second", log)
    prompt = re.findall(r"prompt eval time\s*=\s*([\d.]+) ms", log)
    used = re.findall(r"n_past\s*=\s*(\d+)", log)
    fields = []
    if speed:
        fields.append(f"{speed[-1]} tok/s")
    if prompt:
        fields.append(f"Prefill {prompt[-1]} ms")
    if used:
        fields.append(f"CTX {used[-1]}/{active[1]}")
    return "   ".join(fields)
