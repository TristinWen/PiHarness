from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
import webbrowser
from pathlib import Path

from llama_chat_common import ROOT, selected_models, start_selected_server
import launch_pi
import restore


URL = "http://127.0.0.1:31415/"


def ready() -> bool:
    try:
        with urllib.request.urlopen(URL, timeout=2) as response:
            return response.status == 200
    except urllib.error.HTTPError as error:
        # A configured PI_WEB_TOKEN makes the root return 401 until the browser
        # receives the token. That still proves the installed server is ready.
        return error.code == 401
    except Exception:
        return False


def browser_url() -> str:
    env_file = Path.home() / ".config" / "pi-web" / "env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if line.startswith("PI_WEB_TOKEN="):
                token = line.partition("=")[2].strip()
                if token:
                    return URL + "?token=" + urllib.parse.quote(token, safe="")
    return URL


def main() -> None:
    model, projector = selected_models()
    context_window = restore.context_size(model)
    start_selected_server(model, projector)
    data = launch_pi.configure(model, projector, context_window)
    env = os.environ.copy()
    env["PI_CODING_AGENT_DIR"] = str(data)
    env["QWENHARNESS_ROOT"] = str(ROOT)
    runtime = restore.find_node_runtime()
    if not runtime:
        raise RuntimeError("Portable Node.js is incomplete. Run install_pi.bat first.")
    node, _ = runtime
    path_key = next((key for key in env if key.lower() == "path"), "PATH")
    # Pi Web launches `pi` for each chat request.  Its service process does
    # not inherit the interactive shell's PATH, so expose both portable Node
    # and the local Pi shim explicitly.
    pi_bin = ROOT / ".local" / "pi" / "node_modules" / ".bin"
    env[path_key] = os.pathsep.join([str(node.parent), str(pi_bin), env.get(path_key, "")])

    if not ready():
        candidates = [
            data / "bin" / "pi-web.exe",
            data / "bin" / "pi-web",
            Path.home() / ".pi" / "agent" / "bin" / "pi-web.exe",
            Path.home() / ".pi" / "agent" / "bin" / "pi-web",
        ]
        executable = next((item for item in candidates if item.is_file()), None)
        if not executable:
            raise RuntimeError(f"Pi Web is not installed. Run {ROOT / 'install_pi_web.bat'} once.")
        restore.LOGS.mkdir(parents=True, exist_ok=True)
        log = (restore.LOGS / "pi-web.log").open("a", encoding="utf-8", errors="replace")
        subprocess.Popen([str(executable)], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
                         creationflags=restore.CREATE_NO_WINDOW)
        for _ in range(30):
            if ready():
                break
            time.sleep(1)
        else:
            raise RuntimeError(f"Pi Web did not become ready. See {restore.LOGS / 'pi-web.log'}")
    print(f"[OK] Pi Web: {URL}")
    print(f"[OK] Local model: {model.name} ({context_window} token context)")
    webbrowser.open(browser_url())


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.")
        raise SystemExit(1)
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
