"""Read-only, bounded Windows diagnostics. An open handle need not block deletion."""
import ctypes as c
from datetime import datetime
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from host_probe import inspect_path


def owners(file):
    k = c.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = c.c_void_p
    h = k.CreateFileW(str(file), 128, 7, None, 3, 0x02200000, None)
    if h == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        buf = (c.c_size_t * 1025)()
        # FileProcessIdsUsingFileInformation includes this observer's handle.
        status = c.windll.ntdll.NtQueryInformationFile(c.c_void_p(h), c.create_string_buffer(16),
                                                       buf, c.sizeof(buf), 47)
        if status or buf[0] > 1024:
            raise OSError(f"Handle query failed ({status})")
        return sorted(set(buf[1:1 + buf[0]]) - {os.getpid()})
    finally:
        k.CloseHandle(c.c_void_p(h))


def process_name(pid):
    k = c.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = c.c_void_p
    h = k.OpenProcess(0x1000, False, pid)
    if not h:
        return None
    try:
        name = c.create_unicode_buffer(32768)
        size = c.c_ulong(len(name))
        if k.QueryFullProcessImageNameW(c.c_void_p(h), 0, name, c.byref(size)):
            return Path(name.value).name
    finally:
        k.CloseHandle(c.c_void_p(h))


def scan(value, before_today=False):
    p = Path(value).absolute()
    if not p.exists():
        return inspect_path(p)
    today = datetime.now().date()
    pending = [p]
    result = dict(root=str(p), checked=0, skipped=0, errors=0, partial=False, handles=[], children=[])
    deadline = time.monotonic() + 6
    visited = 0
    while pending:
        file = pending.pop()
        if time.monotonic() > deadline or result["checked"] >= 1500 or len(result["handles"]) >= 48:
            result["partial"] = True
            break
        try:
            stat = file.lstat()
            if stat.st_file_attributes & 1024:
                result["skipped"] += 1
                continue
            date = datetime.fromtimestamp(stat.st_mtime).date()
            if file.parent == p and len(result["children"]) < 18:
                result["children"].append([file.name, str(date)])
            if not before_today or date < today:
                try:
                    ids = owners(file)
                    result["checked"] += 1
                    if ids:
                        result["handles"].append(dict(path=str(file), modified=str(date),
                            processes=[[pid, process_name(pid)] for pid in ids[:12]]))
                except OSError:
                    result["errors"] += 1
            if file.is_dir():
                with os.scandir(file) as entries:
                    for entry in entries:
                        visited += 1
                        if visited > 2000:
                            result["partial"] = True
                            break
                        pending.append(Path(entry.path))
        except OSError:
            result["errors"] += 1
    result["partial"] |= bool(result["errors"] or result["skipped"])
    return result


def status(kind, value):
    if kind == "port" and value.isdecimal() and 0 < int(value) <= 65535:
        cmd = f"Get-NetTCPConnection -State Listen -LocalPort {int(value)} -ErrorAction SilentlyContinue | Select-Object LocalAddress,LocalPort,OwningProcess"
    elif kind == "process" and re.fullmatch(r"[\w. -]{1,80}", value):
        opt = f"-Id {int(value)}" if value.isdecimal() else "-Name '" + value.removesuffix(".exe") + "'"
        cmd = f"Get-Process {opt} -ErrorAction SilentlyContinue | Select-Object Id,ProcessName,Responding"
    else:
        raise ValueError("Supply a valid TCP port, PID or process name")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; ConvertTo-Json -Compress -InputObject @(" + cmd + " | Select-Object -First 32)"
    return json.loads(subprocess.check_output([shell, "-NoProfile", "-NonInteractive", "-Command", script],
                                             timeout=10, creationflags=subprocess.CREATE_NO_WINDOW))


if __name__ == "__main__":
    kind, value = sys.argv[1:3]
    print(json.dumps(scan(value, "--older" in sys.argv[3:]) if kind == "handles" else status(kind, value)))
