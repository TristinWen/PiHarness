import sys
import time
import subprocess
import urllib.request
import webbrowser

from llama_chat_common import ROOT, SERVER_URL, cleanup, selected_models, start_selected_server

CHAT_URL = "http://127.0.0.1:18081/"


def main() -> None:
    model, projector = selected_models()
    print(f"Model: {model.name}\nVision: {projector.name if projector else 'OFF'}")
    start_selected_server(model, projector)
    try:
        urllib.request.urlopen(CHAT_URL, timeout=2).close()
    except Exception:
        subprocess.Popen([sys.executable, str(ROOT / "scripts" / "llama_ui_proxy.py")], cwd=ROOT)
        for _ in range(50):
            try:
                urllib.request.urlopen(CHAT_URL, timeout=1).close(); break
            except Exception:
                time.sleep(.2)
        else:
            raise RuntimeError("llama.cpp UI memory proxy did not start.")
    request = urllib.request.Request(CHAT_URL, headers={"Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=5) as response:
        if response.status != 200 or response.headers.get_content_type() != "text/html":
            raise RuntimeError("llama.cpp native UI is unavailable.")
    print(f"[OK] Native UI with automatic memory: {CHAT_URL}")
    print("Original llama.cpp UI | GPU ON | Thinking OFF | Auto compaction")
    webbrowser.open(CHAT_URL)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nStopping...")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\n[ERROR] {error}")
        sys.exit(1)
    finally:
        cleanup()
