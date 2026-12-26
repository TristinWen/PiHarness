"""Fast C# checks for Unity workspaces. Never run project build scripts or analyzers."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile

from . import config


def project(path: Path) -> Path:
    folder = path.resolve(strict=True)
    for root in (folder, *folder.parents):
        if (root / "ProjectSettings/ProjectVersion.txt").is_file() and (root / "Assets").is_dir():
            if linked(root / "Assets") or linked(root / "ProjectSettings"):
                raise ValueError("Linked Unity project directories are unsupported")
            return root
    raise ValueError("Open the Unity project (Assets and ProjectSettings) as the Pi workspace")


def linked(path: Path) -> bool:
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) &
                                             stat.FILE_ATTRIBUTE_REPARSE_POINT)


def editor(root: Path) -> Path:
    override = os.environ.get("PIHARNESS_UNITY_EDITOR")
    if override:
        exe = Path(override)
        if exe.is_absolute() and exe.is_file():
            return exe
        raise ValueError("PIHARNESS_UNITY_EDITOR must point to an installed Unity.exe")
    with (root / "ProjectSettings/ProjectVersion.txt").open(encoding="utf-8-sig") as f:
        version = re.search(r"m_EditorVersion:\s*([\w.]+)", f.read(1024))
    if version and re.fullmatch(r"\d+\.\d+\.\d+\w*", version[1]):
        hub = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Unity/Hub/Editor"
        exe = hub / version[1] / "Editor/Unity.exe"
        if exe.is_file():
            return exe
        # Hub records manually located editors as well as non-default installs.
        if appdata := os.getenv("APPDATA"):
            registry = Path(appdata) / "UnityHub/editors-v2.json"
            try:
                entries = json.loads(registry.read_text("utf-8-sig"))["data"]
                for entry in entries:
                    if entry["version"] != version[1]:
                        continue
                    for item in entry["location"]:
                        exe = Path(item)
                        if exe.is_absolute() and exe.name.lower() == "unity.exe" and exe.is_file():
                            return exe
            except (OSError, KeyError, ValueError, TypeError):
                pass
    raise ValueError("Unity editor not found. Set PIHARNESS_UNITY_EDITOR to Unity.exe")


def assembly(root: Path, target: Path | None) -> tuple[str, list[Path]]:
    assets = root / "Assets"
    if target:
        target = target.resolve(strict=True)
        if target.suffix.lower() != ".cs" or not target.is_relative_to(assets):
            raise ValueError("Select a .cs file within this project's Assets")
    groups: dict[Path, str] = {}
    files: dict[str, list[Path]] = {}
    selected = "Assembly-CSharp"
    count = 0
    for directory, dirs, names in os.walk(assets, onerror=_raise):
        folder = Path(directory)
        dirs[:] = [d for d in dirs if not d.startswith(".") and not d.endswith("~")
                   and not linked(folder / d)]
        count += len(names) + 1
        if count > 100000:
            raise ValueError("Assets scan limit reached. Use Unity's full compiler")
        group = groups.get(folder.parent, "")
        for name in names:
            if name.endswith(".asmref"):
                group = "?"
            if name.endswith(".asmdef"):
                definition = folder / name
                if linked(definition) or definition.stat().st_size > 262144:
                    raise ValueError("Unsafe assembly definition")
                spec = json.loads(definition.read_text("utf-8-sig"))
                group = spec.get("name") if isinstance(spec, dict) else None
                if not isinstance(group, str) or not re.fullmatch(r"[\w. -]+", group):
                    raise ValueError(f"Invalid assembly name in {definition}")
        groups[folder] = group
        is_editor = "editor" in (x.lower() for x in folder.relative_to(assets).parts)
        key = group or ("Assembly-CSharp-Editor" if is_editor else "Assembly-CSharp")
        for name in names:
            script = folder / name
            if name.lower().endswith(".cs") and not linked(script):
                files.setdefault(key, []).append(script)
                if script == target:
                    selected = key
    sources = files.get(selected, [])
    if selected == "?" or not sources or (target and target not in sources):
        raise ValueError("No matching sources. For custom assemblies specify a .cs file or use Unity")
    return selected, sorted(sources)


def _raise(error):
    raise error


def compiler_options(root: Path, data: Path, name: str) -> list[str]:
    # Reuse only symbols and metadata references. Never pass an existing response
    # file to Roslyn: projects can supply analyzers, output paths and nested files.
    bee = root / "Library/Bee/artifacts"
    refs: set[Path] = set()
    defines = {"UNITY_EDITOR"}
    if bee.is_dir() and bee.resolve().is_relative_to(root):
        matches = [p for p in bee.glob(f"*.dag/{name}.rsp") if p.resolve().is_relative_to(root)
                   and p.stat().st_size < 4_000_000]
        if matches:
            for line in max(matches, key=lambda p: p.stat().st_mtime_ns).read_text("utf-8-sig").splitlines():
                symbol = re.fullmatch(r"-define:(\w+)", line)
                if symbol:
                    defines.add(symbol[1])
                ref = re.fullmatch(r'-r:"([^"\r\n]+\.dll)"', line)
                if ref and not ref[1].startswith(("//", "\\\\")):
                    path = root / ref[1]
                    if path.is_relative_to(root) or path.is_relative_to(data):
                        path = path.resolve()
                        if (path.is_relative_to(root) or path.is_relative_to(data)) and path.is_file():
                            refs.add(path)
    if not any(p.name == "mscorlib.dll" for p in refs):
        api = data / "MonoBleedingEdge/lib/mono/4.7.1-api"
        refs.update(api / f for f in ("mscorlib.dll", "System.dll", "System.Core.dll", "Facades/netstandard.dll"))
        refs.update((data / "Managed/UnityEngine").glob("Unity*.dll"))
    if name == "Assembly-CSharp-Editor":
        runtime = root / "Library/ScriptAssemblies/Assembly-CSharp.dll"
        if runtime.is_file() and runtime.resolve().is_relative_to(root):
            refs.add(runtime)
    return ["-define:" + ";".join(sorted(defines)), *(f'-r:"{p}"' for p in sorted(refs))]


def check(root: Path, target: Path | None = None) -> str:
    """Compile only the affected assembly, using existing dependencies for other assemblies."""
    name, sources = assembly(root, target)
    data = editor(root).parent / "Data"
    dotnet = data / "NetCoreRuntime/dotnet.exe"
    csc = data / "DotNetSdkRoslyn/csc.dll"
    if not dotnet.is_file() or not csc.is_file():
        raise ValueError("Unity Roslyn not found. Check PIHARNESS_UNITY_EDITOR")
    config.LOCAL.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=config.LOCAL) as tmp:
        rsp = Path(tmp) / "check.rsp"
        options = ["-nologo", "-target:library", "-nostdlib", "-langversion:9", "-utf8output",
                   "-preferreduilang:en-US", f'-out:"{Path(tmp) / name}.dll"',
                   *compiler_options(root, data, name), *(f'"{f}"' for f in sources)]
        rsp.write_text("\n".join(options), encoding="utf-8-sig")
        proc = subprocess.run([dotnet, csc, "-noconfig", "@" + str(rsp)], cwd=tmp,
                              timeout=45, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    lines = proc.stdout.replace(str(root) + os.sep, "").splitlines()
    errors = [line for line in lines if "error " in line]
    status = "FAIL" if proc.returncode else "PASS"
    report = f"Unity C# quick check {status} ({name}, {len(sources)} scripts)"
    if proc.returncode:
        report += ". File saved. Fix diagnostics with a focused edit; do not repeat the write."
    return "\n".join([report, *(errors or lines)[:8]])[:2500]
