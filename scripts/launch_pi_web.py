from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import urllib.request
import urllib.error
import webbrowser
from pathlib import Path

from piharness.services import ROOT, cleanup, selected_models, start_selected_server
import launch_pi
from piharness import api as platform


URL = f"http://127.0.0.1:{platform.PI_WEB_PORT}/"


def pin_pi_web_workspace(folder: Path | None = None) -> None:
    """Keep stale browser state from recreating a previously renamed workspace."""
    package = (folder or platform.PI_WEB_DIR) / "node_modules" / "@agegr" / "pi-web"
    server = package / ".next" / "server" / "app" / "api"
    version = json.loads((package / "package.json").read_text("utf-8"))["version"]
    # The previous build remains usable when restoring a runtime backup.
    if version == "0.9.1":
        parse = "let{cwd:d,...k}=await a.json();"
        default = "b=(0,h.join)((0,g.homedir)(),`pi-cwd-${a}`);"
    elif version == "0.25.0":
        parse = 'let{cwd:d,...n}=await a.json().catch(()=>{throw(0,m.x5)("Request body must be JSON",400)});'
        default = "a=function(a=new Date,b=(0,f.homedir)()){return h().join(b,i.mm,(0,i.rq)(a))}();"
    else:
        raise RuntimeError(f"Unsupported Pi Web workspace routes in {version}")
    patches = {
        server / "agent" / "new" / "route.js": (
            parse, parse + "d=process.env.PIHARNESS_ROOT||d;",
        ),
        server / "default-cwd" / "route.js": (
            default, default.replace("=", "=process.env.PIHARNESS_ROOT||", 1),
        ),
    }
    changes = {}
    for path, (original, replacement) in patches.items():
        if not path.is_file():
            raise RuntimeError(f"Pi Web runtime file is missing: {path}")
        content = path.read_text(encoding="utf-8")
        if replacement in content:
            continue
        if content.count(original) != 1:
            raise RuntimeError(f"Installed Pi Web version cannot be pinned safely: {path.name}")
        changes[path] = content.replace(original, replacement, 1)
    for path, content in changes.items():
        launch_pi.atomic_write(path, content.encode("utf-8"))


def ready() -> bool:
    try:
        with urllib.request.urlopen(URL, timeout=2) as response:
            return response.status == 200
    except urllib.error.HTTPError as error:
        # Password-protected Pi Web may return 401 before authentication.
        # That response still proves the installed server is ready.
        return error.code == 401
    except Exception:
        return False


def stop_existing_pi_web() -> None:
    """Stop only a Pi Web/Next.js listener on the configured local port."""
    if os.name != "nt" or not platform.port_open(platform.PI_WEB_PORT):
        return
    result = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                             str(ROOT / "scripts" / "service.ps1"), "-Port", str(platform.PI_WEB_PORT), "-Stop"])
    if result.returncode == 42:
        raise RuntimeError(f"Port {platform.PI_WEB_PORT} belongs to another program; refusing to stop it.")
    if result.returncode != 0:
        raise RuntimeError("Unable to stop the existing Pi Web process safely.")
    for _ in range(30):
        if not platform.port_open(platform.PI_WEB_PORT):
            return
        time.sleep(0.1)
    raise RuntimeError("The previous Pi Web process did not stop.")


def start_web(data: Path, *, open_browser: bool) -> None:
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(data)
    env["PIHARNESS_ROOT"] = str(platform.pi_workspace())
    env["PI_WEB_NO_OPEN"] = "1"
    # Keep long-running coding sessions alive; PiHarness owns the local server lifecycle.
    env["PI_WEB_IDLE_TIMEOUT_MS"] = "0"
    pin_pi_web_workspace()
    runtime = platform.find_node_runtime()
    if not runtime:
        raise RuntimeError("Portable Node.js is incomplete. Run install_pi.bat first.")
    node, _ = runtime
    path_key = next((key for key in env if key.lower() == "path"), "PATH")
    # Expose the portable Node runtime and local Pi command to the web process.
    pi_bin = ROOT / ".local" / "pi" / "node_modules" / ".bin"
    env[path_key] = os.pathsep.join([str(node.parent), str(pi_bin), env.get(path_key, "")])

    # Never reuse a server started with stale environment variables from a renamed folder.
    stop_existing_pi_web()
    if not ready():
        executable = platform.find_pi_web_command()
        if not executable:
            raise RuntimeError(f"Pi Web is not installed. Run {ROOT / 'install_pi_web.bat'} once.")
        platform.LOGS.mkdir(parents=True, exist_ok=True)
        log = (platform.LOGS / "pi-web.log").open("a", encoding="utf-8", errors="replace")
        subprocess.Popen(platform.native_command([executable, "--no-open"]), cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                         creationflags=platform.CREATE_NO_WINDOW)
        for _ in range(60):
            if ready():
                break
            time.sleep(1)
        else:
            raise RuntimeError(f"Pi Web did not become ready. See {platform.LOGS / 'pi-web.log'}")
    print(f"[OK] Pi Web: {URL}")
    if open_browser:
        webbrowser.open(URL)


def main() -> None:
    if "--web-only" in sys.argv[1:]:
        # Windows logon startup must not select/load a model or inherit the old
        # global pi-web install's workspace and PATH.
        start_web(platform.pi_data_dir(), open_browser=False)
        return

    platform.pi_workspace()
    model, projector = selected_models()
    context_window = start_selected_server(model, projector)
    try:
        data = launch_pi.configure(model, projector, context_window)
        start_web(data, open_browser=True)
    except BaseException:
        cleanup()
        raise
    print(f"[OK] Local model: {model.name} ({context_window} token context)")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
