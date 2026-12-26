"""One disposable Playwright CLI session using an installed Windows browser."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
from urllib.parse import urlsplit
from uuid import uuid4

from piharness import config, runtime

ROOT = config.LOCAL / "playwright-cli"
CLI = ROOT / "node_modules/@playwright/cli/playwright-cli.js"
MANIFEST = config.ROOT / "pi-skills/browser-check/runtime"


def install(node):
    ROOT.mkdir(parents=True, exist_ok=True)
    if config.linked(config.LOCAL) or config.linked(ROOT):
        raise ValueError("The browser tools directory must not be linked.")
    for name in ("package.json", "package-lock.json"):
        config.atomic_write(ROOT / name, (MANIFEST / name).read_bytes())
    npm = node.parent / "node_modules/npm/bin/npm-cli.js"
    env = dict(os.environ, PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD="1", npm_config_cache=str(ROOT / "cache"))
    subprocess.run([node, npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                   env=env, cwd=ROOT, check=True)


def session_environment(folder):
    # Avoid inheriting a CDP connection, persistent profile or credentials from Pi.
    keys = ("SYSTEMROOT", "COMSPEC", "PATH", "SystemDrive", "ProgramFiles", "ProgramFiles(x86)",
            "USERPROFILE", "WINDIR", "PUBLIC", "PROGRAMDATA", "ProgramW6432", "PATHEXT")
    return {**{k: os.environ[k] for k in keys if k in os.environ},
            "LOCALAPPDATA": folder, "APPDATA": folder, "HOME": folder, "TMP": folder, "TEMP": folder,
            "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD": "1"}


def inspect(node, url, *, browser="msedge", fill=(), click=(), target=None):
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None:
        raise ValueError("Use an HTTP(S) URL without embedded credentials.")
    if not CLI.is_file():
        raise ValueError("Playwright CLI is optional. Run browser_check.py --install first.")
    actions = [("fill", key, value) for key, value in fill] + [("click", key) for key in click]
    if any(arg.startswith("-") for action in actions for arg in action[1:]) or (target and target.startswith("-")):
        raise ValueError("Selectors and values must not start with a dash.")
    session = "-s=ph-" + uuid4().hex[:12]
    with tempfile.TemporaryDirectory(dir=ROOT) as folder:
        env = session_environment(folder)

        def invoke(*args, raw=False):
            result = subprocess.run([node, CLI, session, "--raw" if raw else "--json", *args],
                                    env=env, cwd=folder, capture_output=True, encoding="utf8",
                                    errors="replace", timeout=45, creationflags=config.CREATE_NO_WINDOW)
            if result.returncode:
                raise RuntimeError((result.stderr or result.stdout)[:800])
            if raw:
                return result.stdout
            data = json.loads(result.stdout)
            if data.get("isError"):
                raise RuntimeError(str(data.get("error", "Playwright action failed"))[:800])

        try:
            invoke("open", url, "--browser=" + browser, "--idle-timeout=60000")
            for action in actions:
                invoke(*action)
            snapshot = invoke("snapshot", *([target] if target else []), raw=True)
            return snapshot if len(snapshot) <= 6000 else snapshot[:6000] + "\n[Truncated. Narrow with --target.]"
        finally:
            invoke("close")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", action="store_true")
    group.add_argument("url", nargs="?")
    parser.add_argument("--browser", choices=("msedge", "chrome"), default="msedge")
    parser.add_argument("--fill", nargs=2, action="append", default=[], metavar=("SELECTOR", "TEXT"))
    parser.add_argument("--click", action="append", default=[], metavar="SELECTOR")
    parser.add_argument("--target", metavar="SELECTOR")
    args = parser.parse_args()
    portable = runtime.find_node_runtime()
    if not portable:
        parser.error("Install the PiHarness portable Node runtime first.")
    try:
        if args.install:
            install(portable[0])
        else:
            print(inspect(portable[0], args.url, browser=args.browser,
                          fill=args.fill, click=args.click, target=args.target))
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
