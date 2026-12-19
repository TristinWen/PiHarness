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


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError("Cancelled")


def _local_context(connection, language, cancelled):
    _check_cancelled(cancelled)
    connection.request("GET", "/props")
    response = connection.getresponse()
    if response.status == 200:
        context = json.load(response).get("default_generation_settings", {}).get("n_ctx")
        if type(context) is int and context > 0:
            return context
    raise RuntimeError(translate(language, "模型服务未就绪"))


def _local_tokens(connection, text, cancelled):
    _check_cancelled(cancelled)
    connection.request("POST", "/tokenize", json.dumps({"content": text}).encode(),
                       {"Content-Type": "application/json"})
    response = connection.getresponse()
    raw = response.read()
    if response.status == 200:
        tokens = json.loads(raw).get("tokens")
        if isinstance(tokens, list) and tokens:
            return len(tokens)
    # Conservative bound for servers without a tokenizer endpoint.
    return len(text.encode("utf-8"))


def chat(messages, language, verify, emit, cancelled, *, prepare_local=None):
    _check_cancelled(cancelled)
    engine = os.getenv("PIHARNESS_CHAT_ENGINE", "llama")
    port = PORTS[engine]
    if engine == "llama":
        verify(port)
    elif engine == "openai-local":
        port = int(os.getenv("PIHARNESS_CHAT_PORT", port))
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    try:
        _check_cancelled(cancelled)
        connection.request("GET", "/v1/models")
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError("模型服务未就绪")
        model = json.load(response)["data"][0]["id"]
        output = 640
        if engine == "llama" and prepare_local:
            context = _local_context(connection, language, cancelled)
            output = min(output, max(1, context // 4))
            messages = prepare_local(context - output, lambda text: _local_tokens(connection, text, cancelled))
        payload = {"model": model, "messages": messages, "stream": True, "temperature": 0.15,
                   "max_tokens": output, "chat_template_kwargs": {"enable_thinking": False}}
        if engine != "llama":
            payload.pop("chat_template_kwargs")
            payload["model"] = os.getenv("PIHARNESS_CHAT_MODEL") or model
        _check_cancelled(cancelled)
        connection.request("POST", "/v1/chat/completions", json.dumps(payload).encode(),
                           {"Content-Type": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise RuntimeError(translate(language, "本地模型请求失败 (HTTP {})，请查看服务日志。", response.status))
        return decode_stream(response, emit, cancelled)
    finally:
        connection.close()
