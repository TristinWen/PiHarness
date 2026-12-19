"""Local OpenAI-compatible chat adapters without redirects."""
import http.client
import os
import json
from .i18n import translate
from . import config

PORTS = {"llama": config.LLAMA_PORT, "ollama": 11434, "lmstudio": 1234, "openai-local": 8080}


def decode_stream(response, emit, cancelled):
    chunks = []
    for line in response:
        if cancelled():
            raise InterruptedError("Cancelled")
        if not line.startswith(b"data:"):
            continue
        data = line[5:].strip()
        if data == b"[DONE]":
            break
        event = json.loads(data)
        if event.get("error"):
            raise RuntimeError(str(event["error"]))
        for choice in event.get("choices", []):
            text = choice.get("delta", {}).get("content")
            if text:
                emit(text)
                chunks.append(text)
    if not chunks:
        raise RuntimeError("Empty model response")
    return "".join(chunks).strip()


def chat(messages, language, verify, emit, cancelled):
    engine = os.getenv("PIHARNESS_CHAT_ENGINE", "llama")
    port = PORTS[engine]
    if engine == "llama":
        verify(port)
    elif engine == "openai-local":
        port = int(os.getenv("PIHARNESS_CHAT_PORT", port))
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    try:
        connection.request("GET", "/v1/models")
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError("模型服务未就绪")
        model = json.load(response)["data"][0]["id"]
        payload = {"model": model, "messages": messages, "stream": True, "temperature": 0.15,
                   "max_tokens": 640, "chat_template_kwargs": {"enable_thinking": False}}
        if engine != "llama":
            payload.pop("chat_template_kwargs")
            payload["model"] = os.getenv("PIHARNESS_CHAT_MODEL") or model
        connection.request("POST", "/v1/chat/completions", json.dumps(payload).encode(),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(translate(language, "本地模型请求失败 (HTTP {})，请查看服务日志。", response.status))
        return decode_stream(response, emit, cancelled)
    finally:
        connection.close()
