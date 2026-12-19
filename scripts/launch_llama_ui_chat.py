import sys
import time
import urllib.request
import webbrowser

from piharness.runtime import port_open
from piharness.services import ensure_proxy, cleanup, selected_models, start_selected_server

CHAT_URL = "http://127.0.0.1:18081/"


def main() -> None:
    model, projector = selected_models()
    print(f"Model: {model.name}\nVision: {projector.name if projector else 'OFF'}")
    start_selected_server(model, projector)
    proxy = ensure_proxy()
    try:
        show_ui()
    finally:
        if proxy and proxy.poll() is None:
            proxy.terminate()
            proxy.wait()


def show_ui() -> None:
    request = urllib.request.Request(CHAT_URL, headers={"Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=5) as response:
        if response.status != 200 or response.headers.get_content_type() != "text/html":
            raise RuntimeError("llama.cpp native UI is unavailable.")
    print(f"[OK] Native UI with automatic memory: {CHAT_URL}")
    print("Original llama.cpp UI | GPU ON | Thinking OFF | Auto compaction")
    webbrowser.open(CHAT_URL)
    while port_open(18081):
        time.sleep(1)
    # The desktop stopped just the proxy. Leave the shared model available.


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        cleanup()
        print("\nStopping...")
    except Exception as error:
        cleanup()
        print(f"\n[ERROR] {error}")
        sys.exit(1)
