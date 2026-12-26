"""Bounded local discovery. Never execute discovered programs or read credential values into output."""
import difflib
import json
import os
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]


def programs():
    tools = {key: value for key in ("py", "python", "node", "dotnet", "git", "uv", "java", "blender",
                                    "powershell", "pwsh", "rg", "fd", "cmake", "cargo", "go", "code")
             if (value := shutil.which(key))}
    for name in ("rg", "fd"):
        binary = Path(os.getenv("PI_CODING_AGENT_DIR", ROOT / ".local/pi-data-bonsai")) / "bin" / (name + ".exe")
        if binary.is_file():
            tools[name] = str(binary)
    return tools


def editors():
    candidates = [Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Unity/Hub/Editor",
                  ROOT.parent / "UnityHub/Editor"]
    hub = Path(os.environ.get("APPDATA", Path.home())) / "UnityHub/editors-v2.json"
    paths = []
    if hub.is_file() and hub.stat().st_size < 262144:
        paths.extend(Path(s.replace("\\\\", "\\")) for s in re.findall(
            r'"([A-Za-z]:[^"\r\n]*[\\/]Unity\.exe)"', hub.read_text("utf-8-sig"), re.I))
    for base in candidates:
        paths.append(base / "Unity.exe")
        paths.extend(base.glob("*/Editor/Unity.exe"))
    return list(dict.fromkeys(str(p.resolve()) for p in paths if p.is_file()))[:16]


def nearby(p):
    if p.exists() or not p.parent.is_dir():
        return []
    names = []
    with os.scandir(p.parent) as entries:
        for i, entry in enumerate(entries):
            if i >= 512:
                break
            names.append(entry.name)
    return [str(p.parent / n) for n in difflib.get_close_matches(p.name, names, n=4, cutoff=.56)]


def inspect_path(value):
    p = Path(value).expanduser().absolute()
    return dict(path=str(p), exists=p.exists(), alternatives=nearby(p))


def probe():
    return dict(platform=sys.platform, programs=programs(), unityEditors=editors(),
                unityBridgeInstalled=(ROOT / ".local/unity-mcp/env/Scripts/mcp-for-unity.exe").is_file())


if __name__ == "__main__":
    print(json.dumps(inspect_path(sys.argv[1]) if len(sys.argv) > 1 else probe()))
