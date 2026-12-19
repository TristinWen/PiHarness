from __future__ import annotations

import hashlib
from concurrent.futures import Future, wait
from contextlib import closing
from functools import lru_cache
from contextvars import ContextVar
import json
import select
import socket
import sqlite3
import urllib.error
import urllib.request
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

from piharness.gguf import weight_files

UPSTREAM = "http://127.0.0.1:18080"
HOST, PORT = "127.0.0.1", 18081
DB_PATH = Path(__file__).resolve().parent.parent / ".local" / "llama-memory.sqlite3"
KEEP_RECENT = 4096
SUMMARY_MAX = 1600
HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade"}


class _ClientGone(Exception):
    pass


class _Summary(Future):
    waiters = 0  # Protected by _summary_lock.


_model_alias = ContextVar("model_alias", default="")
_tokenizer = ContextVar("tokenizer", default="")
_tokenizer_failed = ContextVar("tokenizer_failed", default=None)
_disconnected = ContextVar("disconnected", default=lambda: False)
_summary_lock = Lock()
_pending_summaries: dict[str, _Summary] = {}


def _check_client():
    if _disconnected.get()():
        raise _ClientGone


def tokens(text: str) -> int:
    if _tokenizer_failed.get():
        return len(text.encode("utf-8"))
    try:
        identity = _tokenizer.get()
        if not identity or len(text) > 16384:
            return _count(text)
        return _cached_count(identity, text)
    except (OSError, HTTPException, KeyError, ValueError, TypeError):
        # One unavailable endpoint must not cost a timeout for every turn.
        # Keep the fallback outside the shared LRU and scoped to this request.
        if _tokenizer_failed.get() is not None:
            _tokenizer_failed.set(True)
        return len(text.encode("utf-8"))


@lru_cache(maxsize=128)
def _cached_count(model: str, text: str) -> int:
    return _count(text)


def _count(text):
    _check_client()
    request = urllib.request.Request(UPSTREAM + "/tokenize", json.dumps({"content": text}).encode(),
                                     {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=3) as response:
        ids = json.load(response)["tokens"]
        if (not isinstance(ids, list) or (text and not ids)
                or any(type(token) is not int or token < 0 for token in ids)):
            raise ValueError("Invalid tokenizer response")
        return len(ids)


def estimate(content, *, upper=False) -> int:
    if isinstance(content, str):
        return max(1, len(content.encode("utf8")) if upper else tokens(content))
    if isinstance(content, list):
        return sum(estimate(part.get("text", ""), upper=upper) if part.get("type") == "text" else 1200 for part in content)
    return estimate(json.dumps(content, ensure_ascii=False), upper=upper)


def _tool_fields(data, names):
    fields = {name: data[name] for name in names if data.get(name)}
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":")) if fields else ""


def _message_cost(message, *, upper=False):
    cost = estimate(message.get("content", ""), upper=upper) + 12
    metadata = _tool_fields(message, ("name", "tool_calls", "tool_call_id", "function_call"))
    return cost + estimate(metadata, upper=upper) if metadata else cost


def database() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.execute("CREATE TABLE IF NOT EXISTS summaries (key TEXT PRIMARY KEY, value TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)")
    return connection


def _model_identity(alias, path):
    # Aliases can collide across folders or survive a GGUF replacement.
    if not alias or not isinstance(path, str) or not path:
        return ""
    try:
        file = Path(path)
        if not file.is_absolute() or file.drive.startswith("\\\\"):
            return ""
        fields = [alias]
        for part in weight_files(file):
            info = part.stat()
            fields.append((str(part), info.st_size, info.st_mtime_ns, info.st_ino))
    except (OSError, ValueError):
        return ""
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def active_settings(*, with_identity=False):
    _check_client()
    try:
        with urllib.request.urlopen(UPSTREAM + "/v1/models", timeout=3) as response:
            model = json.load(response)["data"][0]["id"]
            if not isinstance(model, str) or not model:
                raise ValueError("Missing model alias")
    except (OSError, HTTPException, KeyError, IndexError, TypeError, ValueError):
        model = ""
    _check_client()
    try:
        with urllib.request.urlopen(UPSTREAM + "/props", timeout=3) as response:
            props = json.load(response)
            context = int(props["default_generation_settings"]["n_ctx"])
            if context <= 0:
                raise ValueError("No active context window")
            path = props.get("model_path")
    except (OSError, HTTPException, KeyError, TypeError, ValueError):
        context, path = 4096, None
    _check_client()
    settings = (model or "local-gguf", context)
    if with_identity:
        return (*settings, _model_identity(model, path))
    return settings


def request_json(messages: list[dict], limit: int) -> str:
    _check_client()
    model = _model_alias.get() or active_settings()[0]
    body = json.dumps({
        "model": model, "messages": messages, "stream": False,
        "max_tokens": limit, "temperature": 0.2,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode("utf-8")
    request = urllib.request.Request(UPSTREAM + "/v1/chat/completions", body, {"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=1800) as response:
        content = json.load(response)["choices"][0]["message"]["content"]
        if not isinstance(content, str):
            raise ValueError("Expected a text summary")
        return content.strip()


def transcript_text(message: dict) -> str:
    content = message.get("content", "")
    if isinstance(content, list):
        content = " ".join(str(p.get("text", "")) if p.get("type") == "text" else "[attachment]" for p in content)
    return f"{message.get('role')}: {content}"


def summarize(transcript: str, context: int, limit: int, summary: str = "") -> str:
    # At most four UTF-8 bytes per character, with room for previous memory.
    room = context - 2 * limit - 256
    if room < 128:
        # Let the caller use a bounded excerpt instead of tiny or oversized batches.
        raise ValueError("Not enough context for a summary batch")
    batch = room // 4
    start = 0
    while start < len(transcript):
        end = min(len(transcript), start + batch)
        while end < len(transcript):
            candidate = min(len(transcript), end + (end - start))
            if tokens(transcript[start:candidate]) >= room:
                break
            end = candidate
        summary = request_json([
            {"role": "system", "content": "Update the concise task memory. Preserve goals, constraints, facts, progress and unresolved tasks."},
            {"role": "user", "content": summary + "\n" + transcript[start:end]},
        ], limit)
        if not summary or tokens(summary) > limit:
            raise ValueError("Invalid summary")
        start = end
    return summary


def _summary_keys(older: list[dict], model: str, context: int, limit: int) -> dict[str, int]:
    """Keep dense recent prefixes and sparse checkpoints for long imported histories."""
    digest = hashlib.sha256(f"v2:{model}:{context}:{limit}:[".encode("utf8"))
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"))
    keys = {}
    for count, message in enumerate(older, 1):
        if count % 128 == 0:
            _check_client()
        if count > 1:
            digest.update(b",")
        digest.update(encoder.encode(message).encode("utf8"))
        distance = len(older) - count
        if distance <= 256 or (distance <= 4096 and count % 32 == 0):
            prefix = digest.copy()
            prefix.update(b"]")
            keys[prefix.hexdigest()] = count
    return keys


def _longest_summary(connection, keys):
    # The newest few prefixes cover ordinary appends. Probe older ones only on
    # a miss, and read a single summary body even when hundreds of keys match.
    newest = list(reversed(keys))
    for group in (newest[:8], newest[8:]):
        if not group:
            break
        placeholders = ",".join("(?,?)" for _ in group)
        params = [value for key in group for value in (key, keys[key])]
        row = connection.execute(
            f"WITH prefixes(key, covered) AS (VALUES {placeholders}) "
            "SELECT covered, value FROM prefixes JOIN summaries USING (key) "
            "ORDER BY covered DESC LIMIT 1", params,
        ).fetchone()
        if row:
            return row
    return 0, ""


def _read_or_generate(older, keys, key, context, limit):
    covered, summary = 0, ""
    if key:
        # Release the read cursor and connection before any slow model calls.
        with closing(database()) as connection:
            covered, summary = _longest_summary(connection, keys)
    if covered == len(older):
        return summary

    transcript = "\n".join(map(transcript_text, older[covered:]))
    # One-off candidate slices and generated text should not evict the chat tail.
    marker = _tokenizer.set("")
    try:
        summary = summarize(transcript, context, limit, summary)
    except (OSError, HTTPException, ValueError, TypeError, KeyError, IndexError):
        # Share the excerpt with current waiters only. A later request can retry.
        width = max(1, (limit - 16) // 4)
        return "[Excerpt] " + (summary + "\n" + transcript[-width:])[-width:]
    finally:
        _tokenizer.reset(marker)
    if key:
        with closing(database()) as connection, connection:
            connection.execute("INSERT OR REPLACE INTO summaries(key,value) VALUES(?,?)", (key, summary))
    return summary


def _shared_summary(older, model, context, limit):
    """Coalesce identical work without blocking other conversations."""
    _check_client()
    if not model:
        return _read_or_generate(older, {}, None, context, limit)
    keys = _summary_keys(older, model, context, limit)
    key = next(reversed(keys))
    with _summary_lock:
        pending = _pending_summaries.get(key)
        leader = pending is None
        if leader:
            pending = _pending_summaries[key] = _Summary()
        else:
            pending.waiters += 1
    if not leader:
        try:
            while not pending.done():
                _check_client()
                wait((pending,), timeout=0.25)
            return pending.result()
        finally:
            with _summary_lock:
                pending.waiters -= 1

    disconnected = _disconnected.get()

    def abandoned():
        if not disconnected():
            return False
        with _summary_lock:
            if pending.waiters:
                return False
            # Detach before aborting so a new request cannot join a cancelled job.
            del _pending_summaries[key]
            return True

    marker = _disconnected.set(abandoned)
    try:
        summary = _read_or_generate(older, keys, key, context, limit)
    except BaseException as error:
        pending.set_exception(error)
        raise
    else:
        pending.set_result(summary)
        return summary
    finally:
        _disconnected.reset(marker)
        with _summary_lock:
            if _pending_summaries.get(key) is pending:
                del _pending_summaries[key]


def _requested_output(*requests) -> int | None:
    # The UI uses -1 for automatic generation. Give it the same bounded default
    # as an omitted limit, unless another alias supplies an explicit cap.
    explicit = None
    for value in requests:
        if value is None:
            continue
        if type(value) is not int or value < -1:
            raise ValueError("Invalid output limit")
        if value <= 0:
            continue
        if explicit is not None and explicit != value:
            raise ValueError("Conflicting output limits")
        explicit = value
    return explicit


def _validate_messages(messages):
    if not isinstance(messages, list):
        raise ValueError("Expected a list of messages")
    for count, message in enumerate(messages, 1):
        if count % 128 == 0:
            _check_client()
        if not isinstance(message, dict) or not isinstance(message.get("role"), str):
            raise ValueError("Expected a message with a role")
        content = message.get("content")
        if isinstance(content, list):
            for part in content:
                if not isinstance(part, dict) or not isinstance(part.get("type"), str):
                    raise ValueError("Expected a typed content part")
                if part["type"] == "text" and not isinstance(part.get("text"), str):
                    raise ValueError("Expected text in a text part")


def _prepare(messages, *requests, tools=""):
    explicit = _requested_output(*requests)
    _validate_messages(messages)
    model, context, *identity = active_settings(with_identity=True)
    # Two-field settings providers supply their own stable model ID.
    cache_key = identity[0] if identity else (model if model != "local-gguf" else "")
    output = explicit or max(1, min(4096, context // 4))
    alias = _model_alias.set(model)
    marker = _tokenizer.set(cache_key)
    failure = _tokenizer_failed.set(False)
    try:
        return _compact(messages, output, cache_key, context, tools), output
    finally:
        _tokenizer_failed.reset(failure)
        _tokenizer.reset(marker)
        _model_alias.reset(alias)


def compact(messages: list[dict], output: int = 0) -> list[dict]:
    return _prepare(messages, output)[0]


def _compact(messages, output, model, context, tools=""):
    budget = context - output - 128
    if budget <= 0:
        raise OverflowError("Output limit leaves no input context. Reduce the output limit or increase CTX_SIZE.")
    # Byte fallback bounds ordinary text without a separate HTTP request per turn.
    upper = len(tools.encode("utf-8"))
    for count, message in enumerate(messages, 1):
        if count % 128 == 0:
            _check_client()
        upper += _message_cost(message, upper=True)
        if upper > budget:
            break
    else:
        return messages
    system, conversation = [], []
    available = budget - (tokens(tools) if tools else 0)
    if available <= 0:
        raise OverflowError("Tool definitions exceed the available input context.")
    for message in messages:
        if message.get("role") == "system":
            system.append(message)
            available -= _message_cost(message)
            if available < 0 or (available == 0 and len(system) < len(messages)):
                raise OverflowError("Instructions and tools leave no room for the remaining input.")
        else:
            conversation.append(message)

    # Stop as soon as the suffix alone fills the window. Tokenizing the entire
    # prefix on every turn evicts the reusable tail from the bounded cache.
    used = recent_count = 0
    limit = max(64, min(SUMMARY_MAX, available // 4))
    keep = min(KEEP_RECENT, available - limit - 64)
    for count, message in enumerate(reversed(conversation), 1):
        if count % 128 == 0:
            _check_client()
        used += _message_cost(message)
        # A tool result is only valid together with the assistant call that
        # produced it. Decide whether to keep the group at its beginning.
        if count < len(conversation) and message["role"] in ("tool", "function"):
            continue
        if not recent_count:
            limit = min(limit, available - used - 64)
        if not recent_count or used <= keep:
            recent_count = count
        if used > available:
            break
    if used <= available:
        return messages
    if limit < 64 or recent_count == len(conversation):
        raise OverflowError("Instructions, tools or the latest turn exceed the available context. Shorten the input, reduce the output limit or increase CTX_SIZE.")
    older, recent = conversation[:-recent_count], conversation[-recent_count:]
    summary = _shared_summary(older, model, context, limit)
    memory = {"role": "system", "content": "Compressed earlier conversation memory:\n" + summary}
    return system + [memory] + recent


class Proxy(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _client_gone(self):
        try:
            readable, _, _ = select.select([self.connection], [], [], 0)
            return bool(readable) and not self.connection.recv(1, socket.MSG_PEEK)
        except (OSError, ValueError):
            return True

    def proxy(self):
        marker = _disconnected.set(self._client_gone)
        try:
            self._proxy()
        except (_ClientGone, ConnectionError):
            self.close_connection = True
        finally:
            _disconnected.reset(marker)

    def _read_body(self):
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            return None
        value = lengths[0].strip(" \t")
        if len(lengths) != 1 or not value.isascii() or not value.isdecimal():
            raise ValueError("Invalid Content-Length")
        length = int(value)
        # Grow with the bytes received, never preallocate a declared upload size.
        body = bytearray()
        while len(body) < length:
            chunk = self.rfile.read(min(256 * 1024, length - len(body)))
            if not chunk:
                raise ValueError("Incomplete request body")
            body.extend(chunk)
        return body

    def _proxy(self):
        chat = self.command == "POST" and self.path.partition("?")[0].rstrip("/") == "/v1/chat/completions"
        if "Transfer-Encoding" in self.headers:
            self.send_error(400 if "Content-Length" in self.headers else 501, "Unsupported request transfer encoding")
            return
        if chat and "Content-Length" not in self.headers:
            self.send_error(411, "Chat requests require Content-Length")
            return
        try:
            body = self._read_body()
        except ValueError:
            self.send_error(400, "Invalid Content-Length or incomplete request body")
            return
        if self.command == "GET" and self.path == "/proxy-health":
            body = b'{"status":"ok"}'
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        _check_client()
        if chat:
            try:
                payload = json.loads(body)
                if not isinstance(payload, dict) or not payload.get("messages"):
                    raise ValueError("Expected a chat request")
                payload.setdefault("chat_template_kwargs", {})["enable_thinking"] = False
                # Forward a single limit so the server cannot pick a different
                # alias or default than the one used to fit the input.
                payload["messages"], payload["max_tokens"] = _prepare(
                    payload["messages"], payload.get("max_tokens"),
                    payload.pop("max_completion_tokens", None), payload.pop("n_predict", None),
                    tools=_tool_fields(payload, ("tools", "functions")),
                )
                _check_client()
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            except OverflowError as error:
                self.send_error(413, str(error))
                return
            except (ValueError, TypeError, KeyError, RecursionError):
                self.send_error(400, "Invalid chat request")
                return
        headers = {key: value for key, value in self.headers.items()
                   if key.lower() not in HOP_HEADERS and key.lower() not in ("host", "content-length")}
        if self.command == "GET" and self.path in ("", "/"):
            headers["Accept-Encoding"] = "gzip"
        if body is not None:
            headers["Content-Length"] = str(len(body))
        request = urllib.request.Request(UPSTREAM + self.path, body, headers, method=self.command)
        _check_client()
        try:
            response = urllib.request.urlopen(request, timeout=1800)
        except urllib.error.HTTPError as error:
            response = error
        except (OSError, HTTPException):
            self.send_error(502, "Upstream unavailable")
            return
        with closing(response):
            _check_client()
            self.send_response(response.status)
            for key, value in response.headers.items():
                if key.lower() not in HOP_HEADERS and key.lower() != "content-length":
                    self.send_header(key, value)
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                while True:
                    # read1 returns available bytes without delaying SSE events.
                    chunk = response.read1(4096)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
            except (OSError, HTTPException):
                # Headers are already sent. Close both sides on partial streams.
                self.close_connection = True

    do_GET = do_POST = do_PUT = do_DELETE = proxy
    def log_message(self, format, *args):
        pass


if __name__ == "__main__":
    database().close()
    print(f"llama.cpp UI memory proxy: http://{HOST}:{PORT}", flush=True)
    ThreadingHTTPServer((HOST, PORT), Proxy).serve_forever()
