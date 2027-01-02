"""Fast read-only verification of the local TCP listeners on Windows."""
import ctypes
from ctypes import wintypes as win
import os
from pathlib import Path
import socket
import struct

from . import config


_IPV4_ROW = struct.Struct("<I4s4I")
_IPV6_ROW = struct.Struct("<16sII16sIIII")


def _listeners(family):
    # TCP_TABLE_OWNER_PID_LISTENER returns a count followed by native IPv4 or IPv6 rows.
    row = _IPV4_ROW if family == socket.AF_INET else _IPV6_ROW
    query = ctypes.WinDLL("iphlpapi.dll", winmode=0x800).GetExtendedTcpTable
    size = win.DWORD()
    if query(None, ctypes.byref(size), False, family, 3, 0) != 122:
        raise OSError("TCP table size unavailable")
    table = ctypes.create_string_buffer(size.value)
    if query(table, ctypes.byref(size), False, family, 3, 0):
        raise OSError("TCP table changed")
    count, = struct.unpack_from("<I", table)
    for index in range(count):
        entry = row.unpack_from(table, 4 + row.size * index)
        address = entry[1] if family == socket.AF_INET else entry[0]
        yield address, socket.ntohs(entry[2] & 0xffff), entry[-1]


def port_unused(port):
    """Skip a slow Windows connection refusal only when both tables exclude this port."""
    if os.name != "nt":
        return False
    try:
        for family in (socket.AF_INET, socket.AF_INET6):
            if any(local_port == port for _, local_port, _ in _listeners(family)):
                return False
        return True
    except (OSError, AttributeError, struct.error):
        return False


def _owner(port):
    local = (socket.inet_aton("127.0.0.1"), bytes(4))
    owners = [pid for address, local_port, pid in _listeners(socket.AF_INET)
              if local_port == port and address in local]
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
            return (Path(path.value) in {config.PRISM_LLAMA_DIR / "llama-server.exe",
                                         config.QWEN_LLAMA_DIR / "llama-server.exe"}
                    and pid == _owner(config.LLAMA_PORT))
        finally:
            kernel.CloseHandle(win.HANDLE(handle))
    except (OSError, AttributeError, struct.error):
        return None
