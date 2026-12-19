from __future__ import annotations

import hashlib
from functools import lru_cache
from contextvars import ContextVar
import json
import sqlite3
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

UPSTREAM = "http://127.0.0.1:18080"
HOST, PORT = "127.0.0.1", 18081
DB_PATH = Path(__file__).resolve().parent.parent / ".local" / "llama-memory.sqlite3"
KEEP_RECENT = 4096
SUMMARY_MAX = 1600
HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade"}


_tokenizer = ContextVar("tokenizer", default="")


def tokens(text: str) -> int:
    try:
        if len(text) > 16384:
            return _count(text)
        return _cached_count(_tokenizer.get(), text)
    except (OSError, KeyError, ValueError, TypeError):
        return len(text.encode("utf-8"))


@lru_cache(maxsize=128)
def _cached_count(model: str, text: str) -> int:
    return _count(text)


def _count(text):
    request = urllib.request.Request(UPSTREAM + "/tokenize", json.dumps({"content": text}).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=3) as response:
        return len(json.load(response)["tokens"])


def estimate(content, *, upper=False) -> int:
    if isinstance(content, str):
        return max(1, len(content.encode("utf8")) if upper else tokens(content))
    if isinstance(content, list):
        return sum(estimate(part.get("text", ""), upper=upper) if part.get("type") == "text" else 1200 for part in content)
    return estimate(json.dumps(content, ensure_ascii=False), upper=upper)


def database() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.execute("CREATE TABLE IF NOT EXISTS summaries (key TEXT PRIMARY KEY, value TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)")
    return connection


def active_settings() -> tuple[str, int]:
    try:
        with urllib.request.urlopen(UPSTREAM + "/v1/models", timeout=3) as response:
            model = json.load(response)["data"][0]["id"]
        with urllib.request.urlopen(UPSTREAM + "/props", timeout=3) as response:
            context = int(json.load(response)["default_generation_settings"]["n_ctx"])
        return model, max(4096, context)
    except Exception:
        return "local-gguf", 4096


def request_json(messages: list[dict], limit: int) -> str:
    model = _tokenizer.get() or active_settings()[0]
    body = json.dumps({
        "model": model, "messages": messages, "stream": False,
        "max_tokens": limit, "temperature": 0.2,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode("utf-8")
    request = urllib.request.Request(UPSTREAM + "/v1/chat/completions", body, {"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=1800) as response:
        return json.load(response)["choices"][0]["message"]["content"].strip()


def transcript_text(message: dict) -> str:
    content = message.get("content", "")
    if isinstance(content, list):
        content = " ".join(str(p.get("text", "")) if p.get("type") == "text" else "[attachment]" for p in content)
    return f"{message.get('role')}: {content}"


def summarize(transcript: str, context: int, limit: int) -> str:
    summary = ""
    # At most four UTF-8 bytes per character, with room for previous memory.
    batch = max(128, (context - 2 * limit - 256) // 4)
    while transcript:
        end = min(len(transcript), batch)
        while end < len(transcript) and tokens(transcript[:end * 2]) < context - 2 * limit - 256:
            end = min(len(transcript), end * 2)
        summary = request_json([
            {"role": "system", "content": "Update the concise task memory. Preserve goals, constraints, facts, progress and unresolved tasks."},
            {"role": "user", "content": summary + "\n" + transcript[:end]},
        ], limit)
        transcript = transcript[end:]
    return summary


def compact(messages: list[dict], output: int = 0) -> list[dict]:
    model, context = active_settings()
    marker = _tokenizer.set(model)
    try:
        return _compact(messages, output, model, context)
    finally:
        _tokenizer.reset(marker)


def _compact(messages, output, model, context):
    reserve = min(context // 2, max(output, min(4096, context // 4)))
    budget = context - reserve - 128
    # Byte fallback bounds ordinary text without a separate HTTP request per turn.
    if sum(estimate(m.get("content", ""), upper=True) + 12 for m in messages) <= budget:
        return messages
    sizes = [estimate(m.get("content", "")) + 12 for m in messages]
    if sum(sizes) <= budget:
        return messages
    system, conversation = [], []
    available = budget
    for message, size in zip(messages, sizes):
        if message.get("role") == "system":
            system.append(message)
            available -= size
        else:
            conversation.append((message, size))
    limit = max(64, min(SUMMARY_MAX, available // 4))
    keep = min(KEEP_RECENT, available - limit - 64)
    recent, used = [], 0
    for message, size in reversed(conversation):
        if recent and used + size > keep:
            break
        recent.append(message); used += size
    recent.reverse()
    old_count = len(conversation) - len(recent)
    if old_count <= 0 or used + limit + 64 > available:
        raise OverflowError("System instructions or the latest message exceed the available context. Shorten the input or increase CTX_SIZE.")
    older = [message for message, _ in conversation[:old_count]]
    serialized = json.dumps(older, ensure_ascii=False, separators=(",", ":"))
    key = hashlib.sha256(f"v2:{model}:{context}:{limit}:{serialized}".encode("utf-8")).hexdigest()
    connection = database()
    try:
        row = connection.execute("SELECT value FROM summaries WHERE key=?", (key,)).fetchone()
        if row:
            summary = row[0]
        else:
            transcript = "\n".join(map(transcript_text, older))
            try:
                summary = summarize(transcript, context, limit)
                if not summary or tokens(summary) > limit:
                    raise ValueError("Invalid summary")
            except (OSError, ValueError, TypeError, KeyError, IndexError):
                # Keep a bounded excerpt and retry summarization on the next request.
                summary = "[Excerpt] " + transcript[-max(1, (limit - 16) // 4):]
            else:
                connection.execute("INSERT OR REPLACE INTO summaries(key,value) VALUES(?,?)", (key, summary)); connection.commit()
    finally:
        connection.close()
    memory = {"role": "system", "content": "Compressed earlier conversation memory:\n" + summary}
    return system + [memory] + recent


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def proxy(self):
        if self.command == "GET" and self.path == "/proxy-health":
            body = b'{"status":"ok"}'
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length) if length else None
        if self.command == "POST" and self.path.startswith("/v1/chat/completions") and body:
            try:
                payload = json.loads(body)
                payload["messages"] = compact(payload.get("messages", []), int(payload.get("max_tokens") or 0))
                payload.setdefault("chat_template_kwargs", {})["enable_thinking"] = False
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            except OverflowError as error:
                self.send_error(413, str(error))
                return
            except (ValueError, TypeError, KeyError):
                self.send_error(400, "Invalid chat request")
                return
        headers = {key: value for key, value in self.headers.items() if key.lower() not in HOP_HEADERS and key.lower() != "host"}
        if self.command == "GET" and self.path in ("", "/"):
            headers["Accept-Encoding"] = "gzip"
        if body is not None:
            headers["Content-Length"] = str(len(body))
        request = urllib.request.Request(UPSTREAM + self.path, body, headers, method=self.command)
        try:
            response = urllib.request.urlopen(request, timeout=1800)
        except urllib.error.HTTPError as error:
            response = error
        self.send_response(response.status)
        for key, value in response.headers.items():
            if key.lower() not in HOP_HEADERS and key.lower() != "content-length":
                self.send_header(key, value)
        self.send_header("Connection", "close")
        self.end_headers()
        while True:
            # HTTPResponse.read(size) may wait for the requested buffer to fill,
            # which turns llama.cpp's token stream into visibly delayed bursts.
            # read1() returns currently available bytes and preserves SSE cadence.
            chunk = response.read1(4096)
            if not chunk:
                break
            self.wfile.write(chunk); self.wfile.flush()
        response.close()

    do_GET = do_POST = do_PUT = do_DELETE = proxy
    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    database().close()
    print(f"llama.cpp UI memory proxy: http://{HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Proxy).serve_forever()
