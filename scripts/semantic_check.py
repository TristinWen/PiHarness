"""Install an optional Serena environment or print a disabled Pi MCP entry."""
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


def snippet(project):
    project = project.resolve(strict=True)
    if not project.is_dir():
        raise ValueError("Expected a project directory.")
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
        "env": {**environment(), "SERENA_HOME": str(home)},
        "exposure": "hidden",
        "toolExposure": {query: "direct" for query in QUERIES},
        "timeout": 120,
    }}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true")
    group.add_argument("--project", type=Path)
    args = parser.parse_args()
    try:
        if args.install:
            install()
        else:
            print(json.dumps(snippet(args.project), indent=2))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
