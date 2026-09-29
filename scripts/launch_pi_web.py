from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
import urllib.error
import webbrowser
from pathlib import Path

from llama_chat_common import ROOT, selected_models, start_selected_server
import launch_pi
import restore


URL = f"http://127.0.0.1:{restore.PI_WEB_PORT}/"


def pin_pi_web_workspace() -> None:
    """Keep stale browser state from recreating a previously renamed workspace."""
    server = restore.PI_WEB_DIR / "node_modules" / "@agegr" / "pi-web" / ".next" / "server" / "app" / "api"
    patches = {
        server / "agent" / "new" / "route.js": (
            "let{cwd:d,...k}=await a.json();",
            "let{cwd:d,...k}=await a.json();d=process.env.PIHARNESS_ROOT||d;",
        ),
        server / "default-cwd" / "route.js": (
            "b=(0,h.join)((0,g.homedir)(),`pi-cwd-${a}`);",
            "b=process.env.PIHARNESS_ROOT||(0,h.join)((0,g.homedir)(),`pi-cwd-${a}`);",
        ),
    }
    for path, (original, replacement) in patches.items():
        if not path.is_file():
            raise RuntimeError(f"Pi Web runtime file is missing: {path}")
        content = path.read_text(encoding="utf-8")
        if replacement in content:
            continue
        if original not in content:
            raise RuntimeError(f"Installed Pi Web version cannot be pinned safely: {path.name}")
        path.write_text(content.replace(original, replacement, 1), encoding="utf-8")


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
    if os.name != "nt" or not ready():
        return
    script = (
        f"$c=Get-NetTCPConnection -LocalPort {restore.PI_WEB_PORT} -State Listen -ErrorAction SilentlyContinue | "
        "Select-Object -First 1; if(-not $c){exit 0}; "
        "$p=Get-CimInstance Win32_Process -Filter ('ProcessId=' + $c.OwningProcess); "
        "$cmd=[string]$p.CommandLine; "
        "if($p.Name -ne 'node.exe' -or ($cmd -notmatch 'pi-web|next-server')){exit 42}; "
        "Stop-Process -Id $c.OwningProcess -Force"
    )
    result = subprocess.run(["powershell.exe", "-NoLogo", "-NoProfile", "-Command", script])
    if result.returncode == 42:
        raise RuntimeError(f"Port {restore.PI_WEB_PORT} belongs to another program; refusing to stop it.")
    if result.returncode != 0:
        raise RuntimeError("Unable to stop the existing Pi Web process safely.")
    for _ in range(30):
        if not ready():
            return
        time.sleep(0.1)
    raise RuntimeError("The previous Pi Web process did not stop.")


def start_web(data: Path, *, open_browser: bool) -> None:
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(data)
    env["PIHARNESS_ROOT"] = str(ROOT)
    env["PI_WEB_NO_OPEN"] = "1"
    # Keep long-running coding sessions alive; PiHarness owns the local server lifecycle.
    env["PI_WEB_IDLE_TIMEOUT_MS"] = "0"
    pin_pi_web_workspace()
    runtime = restore.find_node_runtime()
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
        executable = restore.find_pi_web_command()
        if not executable:
            raise RuntimeError(f"Pi Web is not installed. Run {ROOT / 'install_pi_web.bat'} once.")
        restore.LOGS.mkdir(parents=True, exist_ok=True)
        log = (restore.LOGS / "pi-web.log").open("a", encoding="utf-8", errors="replace")
        subprocess.Popen(restore.native_command([executable, "--no-open"]), cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                         creationflags=restore.CREATE_NO_WINDOW)
        for _ in range(60):
            if ready():
                break
            time.sleep(1)
        else:
            raise RuntimeError(f"Pi Web did not become ready. See {restore.LOGS / 'pi-web.log'}")
    print(f"[OK] Pi Web: {URL}")
    if open_browser:
        webbrowser.open(URL)


def main() -> None:
    if "--web-only" in sys.argv[1:]:
        # Windows logon startup must not select/load a model or inherit the old
        # global pi-web install's workspace and PATH.
        start_web(restore.PI_DATA, open_browser=False)
        return

    model, projector = selected_models()
    context_window = restore.context_size(model)
    start_selected_server(model, projector)
    data = launch_pi.configure(model, projector, context_window)
    start_web(data, open_browser=True)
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
