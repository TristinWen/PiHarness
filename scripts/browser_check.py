"""One disposable Playwright CLI session using an installed Windows browser."""
import argparse
from contextlib import contextmanager
import base64
import http.client
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from urllib.parse import urlsplit
from uuid import uuid4

from piharness import config, runtime


@contextmanager
def browser_folder():
    directory = tempfile.TemporaryDirectory(dir=ROOT)
    try:
        yield directory.name
    finally:
        # On Windows the CLI can acknowledge close before its worker
        # releases the session's working directory. Never rerun the action.
        for delay in (0.05, 0.1, 0.2, 0.4, 0.8, None):
            try:
                directory.cleanup()
                break
            except PermissionError:
                if delay is None:
                    raise
                time.sleep(delay)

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


def checked_page(node, url, *, html=None, browser="msedge", fill=(), click=(), target=None):
    """Isolated Playwright page. Serve only checked GET requests without credentials."""
    from web_fetch import fetch

    def origin(value):
        parsed = urlsplit(value)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username is not None
                or "\\" in value or parsed.port == 0):
            raise ValueError("Expected a public URL or an explicit loopback URL without credentials.")
        return parsed.scheme, parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80)

    expected = origin(url)
    if not CLI.is_file():
        raise ValueError("Playwright unavailable. Use webfetch for public HTML.")
    job = dict(url=url, browser=browser, fill=fill, click=click, target=target, live=html is None)
    with browser_folder() as folder, subprocess.Popen(
            [node, MANIFEST / "render.mjs", CLI], cwd=folder, env=session_environment(folder),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, encoding="utf8", creationflags=config.CREATE_NO_WINDOW) as child:
        try:
            print(json.dumps(job), file=child.stdin, flush=True)
            budget = 8_000_000
            for count, line in enumerate(child.stdout):
                event = json.loads(line)
                if "request" not in event:
                    if "error" in event:
                        raise ValueError(event["error"])
                    if job["live"] and len(event["text"]) > 6000:
                        event["text"] = event["text"][:6000] + "\n[Truncated. Narrow with target.]"
                    return event
                resource = event["request"]
                reply = {}
                if html is not None:
                    if count == 0:
                        reply = dict(body=base64.b64encode(html.encode()).decode(), contentType="text/html; charset=utf-8")
                elif count < 32 and budget > 0:
                    try:
                        if len(resource) <= 4096 and origin(resource) == expected:
                            mime, charset, raw, _ = fetch(resource, resource=True, timeout=4)
                            budget -= len(raw)
                            if budget >= 0 and len(raw) <= 2_000_000:
                                reply = dict(body=base64.b64encode(raw).decode(), contentType=mime + "; charset=" + charset)
                    except (OSError, ValueError, http.client.HTTPException):
                        pass  # The route is aborted. No browser-side fallback.
                print(json.dumps(reply), file=child.stdin, flush=True)
            raise ValueError("The installed browser did not respond. Try webfetch for public HTML.")
        finally:
            child.stdin.close()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()


def render_offline(html):
    if not CLI.is_file():
        return ""
    portable = runtime.find_node_runtime()
    if portable:
        try:
            return checked_page(portable[0], "https://piharness.invalid/", html=html)["text"]
        except (OSError, ValueError, subprocess.SubprocessError):
            pass  # Preserve the original text if a browser cannot start.
    return ""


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
    with browser_folder() as folder:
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
    parser.add_argument("--json", action="store_true", help="Use the restricted agent browser and return JSON.")
    args = parser.parse_args()
    portable = runtime.find_node_runtime()
    if not portable:
        parser.error("Install the PiHarness portable Node runtime first.")
    try:
        if args.install:
            install(portable[0])
        elif args.json:
            result = checked_page(portable[0], args.url, browser=args.browser,
                                  fill=args.fill, click=args.click, target=args.target)
            print(json.dumps(result))
        else:
            print(inspect(portable[0], args.url, browser=args.browser,
                          fill=args.fill, click=args.click, target=args.target))
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
