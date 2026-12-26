"""Prepare project-local Serena servers for Pi's native MCP client."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from piharness import config

VERSION = "2.1.0"
QUERIES = ("find_symbol", "find_referencing_symbols", "get_diagnostics_for_file")
ROOT = config.LOCAL / "serena"


def local_dir(path):
    path.mkdir(exist_ok=True)
    if config.linked(path):
        raise ValueError(f"Optional tools must not use a linked directory: {path}")
    return path


def environment():
    return {"UV_CACHE_DIR": str(ROOT / "uv-cache"), "UV_PYTHON_DOWNLOADS": "never",
            "UV_TOOL_DIR": str(ROOT / "uv-tools"), "UV_NO_CONFIG": "1",
            "UV_PYTHON_INSTALL_DIR": str(ROOT / "python"), "PYTHONUTF8": "1",
            "npm_config_cache": str(ROOT / "npm-cache"), "PYRIGHT_PYTHON_CACHE_DIR": str(ROOT / "pyright"),
            "TMP": str(ROOT), "TEMP": str(ROOT)}


def install():
    uv = shutil.which("uv")
    if not uv:
        raise ValueError("Serena installation requires uv on PATH.")
    local_dir(config.LOCAL)
    local_dir(ROOT)
    env = dict(os.environ, **environment())
    virtual = ROOT / "env"
    if not virtual.exists():
        subprocess.run([uv, "--no-config", "venv", "--python", sys.executable, virtual], cwd=ROOT, env=env, check=True)
    local_dir(virtual)
    python = virtual / "Scripts/python.exe"
    if not python.is_file() or not (virtual / "pyvenv.cfg").is_file():
        raise ValueError(f"Incomplete virtual environment: {virtual}")
    subprocess.run([uv, "--no-config", "pip", "install", "--python", python,
                    f"serena-agent=={VERSION}"], cwd=ROOT, env=env, check=True)


def sdk_environment(root):
    root = root.resolve(strict=True)
    host = root / "dotnet.exe"
    if not host.is_file() or not any((root / "sdk").glob("*/MSBuild.dll")):
        raise ValueError("Select a .NET SDK root containing dotnet.exe and sdk/<version>/MSBuild.dll.")
    # Pi expands the reference at MCP startup. Do not capture the current PATH
    # in a shareable snippet, or change the shell running Pi.
    return {"PATH": str(root) + ";${PATH}", "DOTNET_ROOT": str(root), "DOTNET_HOST_PATH": str(host),
            "DOTNET_CLI_HOME": str(ROOT / "dotnet"), "DOTNET_GENERATE_ASPNET_CERTIFICATE": "false",
            "DOTNET_ADD_GLOBAL_TOOLS_TO_PATH": "false", "DOTNET_CLI_TELEMETRY_OPTOUT": "1"}


def find_sdk():
    # Prefer a developer's configured SDK. A runtime-only dotnet.exe early on
    # PATH must not mask an installed SDK later in PATH or beside PiHarness.
    candidates = [os.environ.get("DOTNET_ROOT"), *os.get_exec_path(),
                  config.ROOT.parent / "dotnet", Path.home() / ".dotnet"]
    for candidate in candidates:
        if candidate and Path(candidate).is_absolute():
            root = Path(candidate)
            if (root / "dotnet.exe").is_file() and any((root / "sdk").glob("*/MSBuild.dll")):
                return root
    return None


def snippet(project, dotnet_root=None):
    project = project.resolve(strict=True)
    if not project.is_dir():
        raise ValueError("Expected a project directory.")
    sdk = sdk_environment(dotnet_root) if dotnet_root else {}
    server = ROOT / "env/Scripts/serena.exe"
    if not server.is_file():
        raise ValueError("Run semantic_check.py --install first.")
    local_dir(config.LOCAL)
    local_dir(ROOT)
    key = hashlib.sha256(os.path.normcase(str(project)).encode()).hexdigest()[:20]
    home = local_dir(local_dir(ROOT / "projects") / key)
    # Pre-create the configured directory so Serena's fallback never picks up
    # an unrelated .serena folder from the target repository.
    metadata = local_dir(home / "metadata")
    settings = home / "serena_config.yml"
    if not settings.exists():
        with settings.open("x", encoding="utf8") as stream:
            stream.write("projects: []\nweb_dashboard: false\nagent_interface: tools\n")
            stream.write("default_max_tool_answer_chars: 6000\n")
            stream.write("fixed_tools: " + json.dumps(QUERIES) + "\n")
            stream.write("project_serena_folder_location: " + json.dumps(str(metadata)) + "\n")
            # The upstream uvx provider requests Python 3.13 even when PiHarness
            # has a compatible 3.11. Keep all interpreter downloads disabled.
            pyright = ["uvx", "--python", sys.executable, "--from", "pyright==1.1.403", "pyright-langserver"]
            stream.write("ls_specific_settings:\n  python:\n    ls_base_cmd: " + json.dumps(pyright) + "\n")
    return {"mcpServers": {"serena": {
        "enabled": False,
        "command": str(server),
        "args": ["start-mcp-server", "--transport", "stdio", "--project", str(project),
                 "--context", "ide", "--mode", "no-memories", "--agent-interface", "tools",
                 "--enable-web-dashboard", "false", "--enable-gui-log-window", "false"],
        "cwd": str(ROOT),
        "env": {**environment(), "SERENA_HOME": str(home), **sdk},
        "exposure": "hidden",
        "toolExposure": {query: "direct" for query in QUERIES},
        "timeout": 120,
    }}}


def automatic(project):
    csharp = any(any(project.glob(mask)) for mask in ("*.csproj", "*.sln", "*.slnx", "*.cs"))
    sdk = find_sdk() if csharp else None
    if csharp and sdk is None:
        raise ValueError("C# references require a .NET SDK, not just the runtime.")
    server = snippet(project, sdk)["mcpServers"]["serena"]
    server.update(enabled=True, toolExposure={query: "deferred" for query in QUERIES},
                  description="Read source definitions, references and diagnostics")
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true")
    group.add_argument("--project", type=Path)
    group.add_argument("--session", type=Path, help="Prepare a transient server for a trusted Pi workspace.")
    parser.add_argument("--dotnet-root", type=Path, help="Use a specific .NET SDK for C# language queries.")
    args = parser.parse_args()
    if not args.project and args.dotnet_root:
        parser.error("--dotnet-root requires --project.")
    try:
        if args.install:
            install()
        elif args.session:
            print(json.dumps(automatic(args.session)))
        else:
            if not args.dotnet_root and any(any(args.project.glob(mask)) for mask in ("*.csproj", "*.sln", "*.slnx")):
                host = shutil.which("dotnet")
                if not host or not any((Path(host).parent / "sdk").glob("*/MSBuild.dll")):
                    print("No .NET SDK found next to dotnet on PATH. Use --dotnet-root for C# projects. "
                          "References and diagnostics can be empty when project loading fails.", file=sys.stderr)
            print(json.dumps(snippet(args.project, args.dotnet_root), indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
