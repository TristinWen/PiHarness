from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

from freetoken_common import ROOT, cleanup, start_server

CHAT_URL = "http://127.0.0.1:1918/"


def main() -> None:
    model = Path(os.environ["FREETOKEN_MODEL"]).resolve()
    start_server(model)
    env = os.environ.copy()
    env.update({
        "QWENHARNESS_CHAT_UPSTREAM": "http://127.0.0.1:1919",
        "QWENHARNESS_CHAT_MODEL": model.name,
        "QWENHARNESS_CHAT_PORT": "1918",
    })
    proxy = subprocess.Popen([sys.executable, str(ROOT / "scripts" / "text_chat_ui.py")], cwd=ROOT, env=env)
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(CHAT_URL + "health", timeout=1).close()
                break
            except Exception:
                time.sleep(.2)
        else:
            raise RuntimeError("FreeToken chat UI did not start.")
        print(f"[OK] FreeToken WebUI chat: {CHAT_URL}")
        webbrowser.open(CHAT_URL)
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        proxy.terminate()


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\n[ERROR] {error}")
        raise SystemExit(1)
    finally:
        cleanup()
