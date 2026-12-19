from __future__ import annotations

import ctypes
from functools import lru_cache
import atexit
import os
import subprocess

from .config import CREATE_NO_WINDOW


class _Memory(ctypes.Structure):
    _fields_ = [(key, ctypes.c_ulonglong) for key in ("total", "free", "used")]


class _Utilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


@lru_cache(maxsize=1)
def _nvml():
    if os.name != "nt":
        return None
    try:
        # Restrict DLL lookup to System32.
        dll = ctypes.WinDLL("nvml.dll", winmode=0x800)
        handle = ctypes.c_void_p()
        if dll.nvmlInit_v2():
            return None
        atexit.register(dll.nvmlShutdown)
        if not dll.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)):
            return dll, handle
    except (OSError, AttributeError):
        pass
    return None


def gpu_sample(*, sensors=True):
    device = _nvml()
    if device:
        dll, handle = device
        memory = _Memory()
        try:
            if not dll.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory)):
                available = memory.free // 1024**2, memory.total // 1024**2
                return available, _sensors(dll, handle) if sensors else []
        except (OSError, AttributeError):
            pass
    return _smi_sample()


def _sensors(dll, handle):
    load = _Utilization()
    temp, power = ctypes.c_uint(), ctypes.c_uint()
    try:
        usage = "—" if dll.nvmlDeviceGetUtilizationRates(handle, ctypes.byref(load)) else str(load.gpu)
        heat = "—" if dll.nvmlDeviceGetTemperature(handle, 0, ctypes.byref(temp)) else str(temp.value)
        watts = "—" if dll.nvmlDeviceGetPowerUsage(handle, ctypes.byref(power)) else f"{power.value / 1000:.1f}"
        return [usage, heat, watts]
    except (OSError, AttributeError):
        # Missing optional sensors must not discard a valid memory reading.
        return ["—"] * 3


def _smi_sample():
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
    return gpu_sample(sensors=False)[0]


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
