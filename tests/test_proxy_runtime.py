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
            self.server.tokenized.append(payload["content"])
            if self.server.token_error:
                status, data = self.server.token_error
                self.send_json(data, status)
            else:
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
        model.tokenized, model.token_error = [], None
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

    def test_small_context_reserves_full_output_and_rejects_conflicts(self):
        self.model.context = 2048
        messages = [{"role": "user", "content": "界" * 508}]
        payload = self.read_chat(self.submit(messages, max_tokens=-1, max_completion_tokens=1400))
        self.assertEqual(payload["max_tokens"], 1400)
        self.assertNotIn("max_completion_tokens", payload)
        self.assertEqual(payload["messages"], messages)
        messages[0]["content"] += "界"
        with self.submit(messages, n_predict=1400).getresponse() as response:
            self.assertEqual(response.status, 413)
        with self.submit(messages, max_tokens=50, max_completion_tokens=100).getresponse() as response:
            self.assertEqual(response.status, 400)
        self.assertEqual(len(self.model.chats), 1)
        self.assertFalse(self.model.summaries)

    def test_unavailable_window_uses_fallback_but_small_window_is_respected(self):
        messages = [{"role": "user", "content": "你好"}]
        for context in (None, "", 0, -1):
            with self.subTest(context=context):
                self.model.context = context
                payload = self.read_chat(self.submit(messages))
                self.assertEqual(payload["max_tokens"], 1024)
        self.model.context = 128
        with self.submit(messages).getresponse() as response:
            self.assertEqual(response.status, 413)
        self.assertFalse(self.model.tokenized)

    def test_system_and_tools_exhaust_budget_before_user_tokenization(self):
        tools = [{"type": "function", "function": {"name": "query", "description": "工" * 1600}}]
        messages = [{"role": "system", "content": "指" * 1400}, {"role": "user", "content": "用户正文"}]
        with self.submit(messages, tools=tools).getresponse() as response:
            self.assertEqual(response.status, 413)
        self.assertNotIn(messages[-1]["content"], self.model.tokenized)
        self.assertFalse(self.model.summaries)
        self.assertFalse(self.model.chats)

    def test_tool_definitions_and_call_arguments_consume_input_budget(self):
        tool = {"type": "function", "function": {"name": "lookup", "description": "说" * 3000}}
        call = {"type": "function", "id": "one", "function": {"name": "lookup", "arguments": "x" * 3000}}
        messages = [{"role": "user", "content": "查找"}]
        with self.submit(messages, tools=[tool]).getresponse() as response:
            self.assertEqual(response.status, 413)
        messages.append({"role": "assistant", "content": None, "tool_calls": [call]})
        messages.append({"role": "tool", "content": "结果", "tool_call_id": "one"})
        with self.submit(messages).getresponse() as response:
            self.assertEqual(response.status, 413)
        self.assertFalse(self.model.chats)
        self.assertFalse(self.model.summaries)

    def test_compaction_preserves_latest_tool_call_and_result_as_a_unit(self):
        tools = [{"type": "function", "function": {"name": "lookup", "description": "工具定义"}}]
        call = {"type": "function", "id": "one", "function": {"name": "lookup", "arguments": "{}"}}
        messages = [
            {"role": "user", "content": "历史" * 600},
            {"role": "assistant", "content": "查询" * 800, "tool_calls": [call]},
            {"role": "tool", "content": "结果" * 400, "tool_call_id": "one"},
        ]
        payload = self.read_chat(self.submit(messages, tools=tools))
        self.assertEqual(payload["tools"], tools)
        self.assertEqual(payload["messages"][1:], messages[1:])
        self.assertIn(self.model.summary, payload["messages"][0]["content"])
        self.assertNotIn("工具定义", repr(self.model.summaries))

    def test_tokenizer_failure_is_scoped_to_one_request_and_never_cached(self):
        for run, error in enumerate(((503, {}), (200, {"tokens": []}), (200, {"tokens": [None]}))):
            with self.subTest(error=error):
                history = [{"role": "user", "content": f"{run}:{i}" + "字" * 477} for i in range(3)]
                self.model.tokenized.clear()
                self.model.token_error = error
                degraded = self.read_chat(self.submit(history))
                self.assertEqual(self.model.tokenized, [history[-1]["content"]])
                self.assertIn(self.model.summary, degraded["messages"][0]["content"])
                self.model.token_error = None
                self.model.tokenized.clear()
                self.assertEqual(self.read_chat(self.submit(history))["messages"], history)
                self.assertEqual(self.model.tokenized, [m["content"] for m in reversed(history)])
                self.model.tokenized.clear()
                self.assertEqual(self.read_chat(self.submit(history))["messages"], history)
                self.assertFalse(self.model.tokenized)

    def test_multimodal_upload_keeps_recent_image_out_of_summary_and_tokenizer(self):
        def image_message(label, pixels):
            url = "data:image/png;base64," + pixels * 300_000
            return {"role": "user", "content": [{"type": "text", "text": label},
                                                {"type": "image_url", "image_url": {"url": url}}]}

        messages = [
            {"role": "system", "content": "仅供主对话使用的指令"},
            image_message("第一张图", "A"),
            {"role": "assistant", "content": "旧答" * 400},
            image_message("第二张图", "B"),
        ]
        chat = self.read_chat(self.submit(messages))
        self.assertEqual(chat["messages"][0], messages[0])
        self.assertEqual(chat["messages"][2:], messages[2:])
        self.assertEqual(len(self.model.summaries), 1)
        prompt = self.model.summaries[0]["messages"][-1]["content"]
        self.assertIn("第一张图 [attachment]", prompt)
        self.assertNotIn(messages[0]["content"], prompt)
        self.assertNotIn("base64,", prompt)
        self.assertFalse(any("base64," in text for text in self.model.tokenized))

    def test_same_alias_cannot_reuse_counts_or_memory_after_model_replacement(self):
        proxy.compact(self.history)
        self.model.tokenized.clear()
        proxy.compact(self.history)
        self.assertFalse(self.model.tokenized)
        self.assertEqual(len(self.model.summaries), 1)
        self.model.model.write_bytes(b"replacement")
        self.model.summary = "另一个模型"
        self.assertIn(self.model.summary, proxy.compact(self.history)[0]["content"])
        self.assertIn(self.history[-1]["content"], self.model.tokenized)
        self.assertEqual(len(self.model.summaries), 2)
        self.model.model.unlink()
        for _ in range(2):
            self.model.tokenized.clear()
            proxy.compact(self.history)
            self.assertIn(self.history[-1]["content"], self.model.tokenized)
        self.assertEqual(len(self.model.summaries), 4)
        self.assertTrue(all(payload["model"] == "test-model" for payload in self.model.summaries))
