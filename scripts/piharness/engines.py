"""Local OpenAI-compatible chat adapters without redirects."""
from contextlib import contextmanager
import http.client
import os
import json
import socket
from threading import Event, Thread
from .i18n import translate
from . import config

PORTS = {"llama": config.LLAMA_PORT, "ollama": 11434, "lmstudio": 1234, "openai-local": 8080}


def decode_stream(response, emit, cancelled):
    _check_cancelled(cancelled)
    chunks = []
    for line in response:
        _check_cancelled(cancelled)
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
    _check_cancelled(cancelled)
    if not chunks:
        raise RuntimeError("Empty model response")
    return "".join(chunks).strip()


def _check_cancelled(cancelled):
    if cancelled():
        raise InterruptedError("Cancelled")


@contextmanager
def _requests(port, cancelled):
    """Interrupt blocking headers and body reads on this chat's connection only."""
    _check_cancelled(cancelled)
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=120)
    done = Event()
    active = response = None

    def watch():
        while not done.wait(0.1):
            if cancelled():
                sock = connection.sock or active
                if sock is None:
                    continue
                try:
                    # close() alone leaves a socket open while HTTPResponse holds a file.
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # The request finished concurrently.
                return

    def request(method, path, payload=None):
        nonlocal active, response
        active = None
        body = json.dumps(payload).encode() if payload is not None else None
        _check_cancelled(cancelled)
        if body is None:
            connection.request(method, path)
        else:
            connection.request(method, path, body, {"Content-Type": "application/json"})
        # getresponse() detaches the socket for a Connection: close response.
        active = connection.sock
        _check_cancelled(cancelled)
        response = connection.getresponse()
        _check_cancelled(cancelled)
        return response

    watcher = Thread(target=watch, name="knowledge-chat-cancel", daemon=True)
    watcher.start()
    try:
        yield request
        _check_cancelled(cancelled)
    except (OSError, http.client.HTTPException, ValueError, RuntimeError):
        # A shutdown may surface as EOF, a partial JSON body, or a socket error.
        if cancelled():
            raise InterruptedError("Cancelled") from None
        raise
    finally:
        done.set()
        watcher.join()
        try:
            if response is not None:
                response.close()
        finally:
            connection.close()


def _local_context(request, language):
    response = request("GET", "/props")
    if response.status == 200:
        context = json.load(response).get("default_generation_settings", {}).get("n_ctx")
        if type(context) is int and context > 0:
            return context
    raise RuntimeError(translate(language, "模型服务未就绪"))


def _local_tokens(request, text):
    response = request("POST", "/tokenize", {"content": text})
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
    with _requests(port, cancelled) as request:
        response = request("GET", "/v1/models")
        if response.status != 200:
            raise RuntimeError("模型服务未就绪")
        model = json.load(response)["data"][0]["id"]
        output = 640
        if engine == "llama" and prepare_local:
            context = _local_context(request, language)
            output = min(output, max(1, context // 4))
            messages = prepare_local(context - output, lambda text: _local_tokens(request, text))
        payload = {"model": model, "messages": messages, "stream": True, "temperature": 0.15,
                   "max_tokens": output, "chat_template_kwargs": {"enable_thinking": False}}
        if engine != "llama":
            payload.pop("chat_template_kwargs")
            payload["model"] = os.getenv("PIHARNESS_CHAT_MODEL") or model
        response = request("POST", "/v1/chat/completions", payload)
        if response.status != 200:
            raise RuntimeError(translate(language, "本地模型请求失败 (HTTP {})，请查看服务日志。", response.status))
        return decode_stream(response, emit, cancelled)
