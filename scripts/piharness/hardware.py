from __future__ import annotations

import ctypes
import os
import subprocess

from .config import CREATE_NO_WINDOW


def gpu_sample():
    """Return free and total MiB for the first GPU in a single sample."""
    try:
        result = subprocess.run(
            ["nvidia-smi.exe", "--query-gpu=memory.free,memory.total,utilization.gpu,temperature.gpu,power.draw", "--format=csv,noheader,nounits"],
            check=True, capture_output=True, text=True, timeout=10, creationflags=CREATE_NO_WINDOW,
        )
        free, total, *details = result.stdout.splitlines()[0].split(",")
        return (int(free), int(total)), [v.strip() for v in details]
    except (OSError, ValueError, subprocess.SubprocessError, IndexError):
        return (0, 0), []


def gpu_memory():
    return gpu_sample()[0]


def system_memory() -> tuple[int, int]:
    """Return available and total physical memory in MiB."""
    if os.name != "nt":
        return 0, 0

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong), ("memory_load", ctypes.c_ulong),
            ("total_physical", ctypes.c_ulonglong), ("available_physical", ctypes.c_ulonglong),
            ("total_page_file", ctypes.c_ulonglong), ("available_page_file", ctypes.c_ulonglong),
            ("total_virtual", ctypes.c_ulonglong), ("available_virtual", ctypes.c_ulonglong),
            ("available_extended_virtual", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return 0, 0
    return status.available_physical // 1024**2, status.total_physical // 1024**2


def gpu_free_memory_mb() -> int:
    return gpu_memory()[0]


def gpu_memory_mb() -> int:
    return gpu_memory()[1]


def available_system_memory_mb() -> int:
    return system_memory()[0]


def system_memory_mb() -> int:
    return system_memory()[1]
