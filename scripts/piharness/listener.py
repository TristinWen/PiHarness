"""Fast read-only verification of the local IPv4 model listener on Windows."""
import ctypes
from ctypes import wintypes as win
import os
from pathlib import Path
import socket
import struct

from . import config


def _owner(port):
    # TCP_TABLE_OWNER_PID_LISTENER returns a count and MIB_TCPROW_OWNER_PID rows.
    query = ctypes.WinDLL("iphlpapi.dll", winmode=0x800).GetExtendedTcpTable
    size = win.DWORD()
    if query(None, ctypes.byref(size), False, socket.AF_INET, 3, 0) != 122:
        raise OSError("TCP table size unavailable")
    table = ctypes.create_string_buffer(size.value)
    if query(table, ctypes.byref(size), False, socket.AF_INET, 3, 0):
        raise OSError("TCP table changed")
    count, = struct.unpack_from("<I", table)
    owners = []
    for index in range(count):
        _, address, local_port, _, _, pid = struct.unpack_from("<I4s4I", table, 4 + 24 * index)
        if socket.ntohs(local_port & 0xffff) == port and address in (socket.inet_aton("127.0.0.1"), bytes(4)):
            owners.append(pid)
    return owners[0] if len(owners) == 1 else None


def verified_model(expected=None):
    """Return None on unsupported hosts or unavailable APIs for the PowerShell fallback."""
    if os.name != "nt":
        return None
    try:
        pid = _owner(config.LLAMA_PORT)
        if not pid or expected is not None and pid != expected:
            return False
        kernel = ctypes.WinDLL("kernel32.dll", winmode=0x800)
        kernel.OpenProcess.restype = win.HANDLE
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            path = ctypes.create_unicode_buffer(32768)
            length = win.DWORD(len(path))
            if not kernel.QueryFullProcessImageNameW(win.HANDLE(handle), 0, path, ctypes.byref(length)):
                return None
            return (Path(path.value) == config.PRISM_LLAMA_DIR / "llama-server.exe"
                    and pid == _owner(config.LLAMA_PORT))
        finally:
            kernel.CloseHandle(win.HANDLE(handle))
    except (OSError, AttributeError, struct.error):
        return None
