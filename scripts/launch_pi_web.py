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


def main() -> None:
    model, projector = selected_models()
    context_window = restore.context_size(model)
    start_selected_server(model, projector)
    data = launch_pi.configure(model, projector, context_window)
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(data)
    env["PIHARNESS_ROOT"] = str(ROOT)
    env["PI_WEB_NO_OPEN"] = "1"
    # Keep long-running coding sessions alive; PiHarness owns the local server lifecycle.
    env["PI_WEB_IDLE_TIMEOUT_MS"] = "0"
    runtime = restore.find_node_runtime()
    if not runtime:
        raise RuntimeError("Portable Node.js is incomplete. Run install_pi.bat first.")
    node, _ = runtime
    path_key = next((key for key in env if key.lower() == "path"), "PATH")
    # Expose the portable Node runtime and local Pi command to the web process.
    pi_bin = ROOT / ".local" / "pi" / "node_modules" / ".bin"
    env[path_key] = os.pathsep.join([str(node.parent), str(pi_bin), env.get(path_key, "")])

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
    print(f"[OK] Local model: {model.name} ({context_window} token context)")
    webbrowser.open(URL)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
