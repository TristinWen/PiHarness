import base64
import json
import mimetypes
import re
import sys
import urllib.request
from pathlib import Path

from llama_chat_common import API_URL, MODEL_ALIAS, cleanup, selected_models, start_selected_server


def image_content(raw: str):
    match = re.match(r'^"([^"]+)"\s*(.*)$', raw)
    path_text, prompt = match.groups() if match else (raw.partition(" ")[0], raw.partition(" ")[2])
    path = Path(path_text).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    mime = mimetypes.guess_type(path)[0] or "image/jpeg"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return [
        {"type": "text", "text": prompt or "Describe this image concisely."},
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{encoded}"}},
    ]


def chat(history):
    payload = {
        "model": MODEL_ALIAS,
        "messages": history,
        "stream": True,
        "max_tokens": 2048,
        "temperature": 0.6,
        "chat_template_kwargs": {"enable_thinking": False},
    }
    request = urllib.request.Request(
        API_URL, json.dumps(payload).encode("utf-8"), {"Content-Type": "application/json"}, method="POST"
    )
    answer = ""
    with urllib.request.urlopen(request, timeout=900) as response:
        for raw_line in response:
            line = raw_line.decode("utf-8", "replace").strip()
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                text = json.loads(data).get("choices", [{}])[0].get("delta", {}).get("content") or ""
            except (ValueError, IndexError):
                text = ""
            if text:
                answer += text
                print(text, end="", flush=True)
    return answer


def main() -> None:
    model, projector = selected_models()
    print(f"Model: {model.name}\nVision: {projector.name if projector else 'OFF'}")
    start_selected_server(model, projector)
    print("\nCLI Chat | GPU ON | Thinking OFF\n/clear  /image <path> [question]  /quit")
    history = [{"role": "system", "content": "Answer directly and concisely without showing reasoning."}]
    while True:
        try:
            raw = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not raw:
            continue
        if raw.lower() in ("/quit", "quit", "exit"):
            break
        if raw.lower() == "/clear":
            history = history[:1]
            print("[History cleared]")
            continue
        content = raw
        if raw.lower().startswith("/image "):
            try:
                content = image_content(raw[7:].strip())
            except Exception as error:
                print(f"[Image error] {error}")
                continue
        history.append({"role": "user", "content": content})
        print("Assistant: ", end="", flush=True)
        try:
            answer = chat(history)
            history.append({"role": "assistant", "content": re.sub(r"<think>.*?</think>", "", answer, flags=re.S).strip()})
            print()
        except Exception as error:
            history.pop()
            print(f"\n[Chat error] {error}")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\n[ERROR] {error}")
        sys.exit(1)
    finally:
        cleanup()
