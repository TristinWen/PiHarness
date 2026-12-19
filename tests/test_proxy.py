from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import llama_ui_proxy as proxy


class ProxyTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(proxy, "DB_PATH", Path(folder) / "cache.db"))
        self.enterContext(patch.object(proxy, "active_settings", return_value=("demo", 4096)))
        self.enterContext(patch.object(proxy, "tokens", side_effect=len))

    def test_short_history_skips_tokenizer_requests(self):
        messages = [{"role": "user", "content": f"消息 {n}"} for n in range(60)]
        self.assertIs(proxy.compact(messages), messages)
        proxy.tokens.assert_not_called()

    def test_counts_are_scoped_to_the_model(self):
        with patch.object(proxy, "_count", side_effect=[2, 4]) as count:
            proxy._cached_count.cache_clear()
            self.assertEqual(proxy._cached_count("first", "hello"), 2)
            self.assertEqual(proxy._cached_count("first", "hello"), 2)
            self.assertEqual(proxy._cached_count("second", "hello"), 4)
            self.assertEqual(count.call_count, 2)
            proxy._cached_count.cache_clear()

    def test_small_window_and_summary_failure(self):
        messages = [{"role": "user", "content": "a" * 1500} for _ in range(4)]
        with patch.object(proxy, "request_json", side_effect=TimeoutError):
            result = proxy.compact(messages)
        self.assertIn("[Excerpt]", result[0]["content"])
        self.assertEqual(result[-1], messages[-1])
        self.assertLess(sum(len(item["content"]) for item in result), 3072)
        with patch.object(proxy, "request_json", return_value="summary") as call:
            self.assertIn("summary", proxy.compact(messages)[0]["content"])
            self.assertGreater(call.call_count, 1)

    def test_oversized_input_and_images(self):
        with self.assertRaises(OverflowError):
            proxy.compact([{"role": "user", "content": "a" * 3800}])
        self.assertNotIn("secret", proxy.transcript_text({"content": [{"type": "image_url", "url": "secret"}]}))
