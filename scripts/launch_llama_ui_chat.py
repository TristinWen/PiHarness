import sys
import time
import urllib.request
import webbrowser

from llama_chat_common import SERVER_URL, cleanup, selected_models, start_selected_server


def main() -> None:
    model, projector = selected_models()
    print(f"Model: {model.name}\nVision: {projector.name if projector else 'OFF'}")
    start_selected_server(model, projector)
    request = urllib.request.Request(SERVER_URL + "/", headers={"Accept-Encoding": "gzip"})
    with urllib.request.urlopen(request, timeout=5) as response:
        if response.status != 200 or response.headers.get_content_type() != "text/html":
            raise RuntimeError("llama.cpp native UI is unavailable.")
    print(f"[OK] Native UI: {SERVER_URL}/")
    print("GPU ON | Thinking OFF | Ctrl+C stops a server started by this launcher")
    webbrowser.open(SERVER_URL + "/")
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
