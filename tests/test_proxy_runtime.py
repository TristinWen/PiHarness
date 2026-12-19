from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from urllib.request import ProxyHandler, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import llama_ui_proxy as proxy

TRUNCATED = object()


class LocalModel(BaseHTTPRequestHandler):
    """Deterministic loopback stand-in. The model file is an empty identity marker."""

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/v1/models":
            self.send_json({"data": [{"id": "test-model"}]})
        elif self.path == "/props":
            self.send_json({"model_path": str(self.server.model),
                            "default_generation_settings": {"n_ctx": self.server.context}})
        else:
            self.send_error(404)

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/tokenize":
            self.send_json({"tokens": [1] * len(payload["content"])})
        elif self.path != "/v1/chat/completions":
            self.send_error(404)
        elif payload.get("stream") is False:
            self.server.summaries.append(payload)
            self.server.started.set()
            if not self.server.release.wait(10):
                self.send_error(504)
                return
            if self.server.summary is TRUNCATED:
                self.send_response(200)
                self.send_header("Content-Length", "10")
                self.end_headers()
                self.wfile.write(b"{")
                return
            self.send_json({"choices": [{"message": {"content": self.server.summary}}]})
        else:
            self.server.chats.append(payload)
            self.send_json(payload)

    def log_message(self, *args):
        pass


class ProxyRuntimeTests(unittest.TestCase):
    def serve(self, handler):
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), handler))
        server.daemon_threads = False
        thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(proxy, "DB_PATH", folder / "memory.sqlite3"))
        self.addCleanup(proxy._cached_count.cache_clear)
        model = self.model = self.serve(LocalModel)
        model.model = folder / "stub.gguf"
        model.model.touch()
        model.context = 4096
        model.summary = "旧对话摘要"
        model.summaries, model.chats = [], []
        model.started, model.release = Event(), Event()
        model.release.set()
        self.enterContext(patch.object(proxy, "UPSTREAM", f"http://127.0.0.1:{model.server_port}"))
        # Ignore system proxy settings even on machines with an HTTP proxy configured.
        opener = build_opener(ProxyHandler({}))
        self.enterContext(patch.object(proxy.urllib.request, "urlopen", opener.open))
        self.web = self.serve(proxy.Proxy)
        self.addCleanup(model.release.set)
        self.history = [{"role": "user", "content": str(i) + "中" * 999} for i in range(3)]

    def submit(self, messages, **options):
        client = HTTPConnection(*self.web.server_address, timeout=10)
        self.addCleanup(client.close)
        client.request("POST", "/v1/chat/completions", json.dumps({"messages": messages, **options}).encode())
        return client

    def read_chat(self, client):
        with client.getresponse() as response:
            self.assertEqual(response.status, 200)
            return json.load(response)

    def assert_waiters(self, expected):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with proxy._summary_lock:
                counts = [job.waiters for job in proxy._pending_summaries.values()]
            if counts == expected:
                return
            time.sleep(0.01)
        self.fail(f"Expected pending waiter counts {expected}, got {counts}")

    def test_concurrent_chats_survive_leader_and_waiter_disconnects(self):
        self.model.release.clear()
        leader = self.submit(self.history)
        self.assertTrue(self.model.started.wait(5))
        dropped, first, second = [self.submit(self.history) for _ in range(3)]
        self.assert_waiters([3])
        dropped.close()
        self.assert_waiters([2])
        leader.close()
        self.model.release.set()
        for client in (first, second):
            chat = self.read_chat(client)
            self.assertIn(self.model.summary, chat["messages"][0]["content"])
            self.assertEqual(chat["messages"][1:], self.history[1:])
        self.assert_waiters([])
        self.assertEqual(len(self.model.summaries), 1)
        self.assertEqual(len(self.model.chats), 2)

    def test_null_or_truncated_summary_uses_excerpt_then_retries(self):
        for summary in (None, TRUNCATED):
            self.model.summary = summary
            result = self.read_chat(self.submit(self.history))
            self.assertIn("[Excerpt]", result["messages"][0]["content"])
            self.assert_waiters([])
        self.model.summary = "恢复正常"
        self.assertIn(self.model.summary, proxy.compact(self.history)[0]["content"])
        self.assertEqual(len(self.model.summaries), 3)
