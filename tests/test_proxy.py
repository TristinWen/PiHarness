from contextlib import closing
import hashlib
import json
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

    def test_long_history_reuses_only_the_identical_prefix(self):
        messages = [{"role": "user", "content": f"turn {i:03d} " + "a" * 120} for i in range(301)]
        with patch.object(proxy, "request_json", return_value="stored memory") as call:
            initial = proxy.compact(messages[:-1])
            self.assertGreater(call.call_count, 1)
            call.reset_mock()
            proxy.tokens.reset_mock()
            extended = proxy.compact(messages)
            call.assert_called_once()
            prompt = call.call_args.args[0][-1]["content"]
            self.assertIn("stored memory", prompt)
            self.assertIn(initial[1]["content"], prompt)
            self.assertNotIn(messages[0]["content"], prompt)
            self.assertLess(proxy.tokens.call_count, 30)
            self.assertEqual(extended[-1], messages[-1])

            call.reset_mock()
            self.assertEqual(proxy.compact(messages), extended)
            call.assert_not_called()
            messages[0]["content"] = "edited first message"
            proxy.compact(messages)
            self.assertIn("edited first message", call.call_args_list[0].args[0][-1]["content"])

    def test_exact_count_still_keeps_a_fitting_multibyte_history(self):
        messages = [{"role": "user", "content": "早" * 500} for _ in range(5)]
        with patch.object(proxy, "request_json") as call:
            self.assertIs(proxy.compact(messages), messages)
            call.assert_not_called()

    def test_sparse_prefix_reuse_after_bulk_import(self):
        # The mock counts 64 tokens per turn including overhead. The retained
        # tail has 33 turns, leaving a checkpoint at message 5504.
        messages = [{"role": "assistant" if i % 2 else "user", "content": f"{i:05d} " + "话" * 46}
                    for i in range(5504 + 33 + 320)]
        with patch.object(proxy, "request_json", return_value="第一批摘要") as generate:
            initial = proxy.compact(messages[:-320])
            self.assertEqual(initial[1:], messages[5504:5504 + 33])
            generate.reset_mock()
            generate.return_value = "增量摘要"
            updated = proxy.compact(messages)
            prompts = [call.args[0][-1]["content"] for call in generate.call_args_list]
            self.assertIn("第一批摘要", prompts[0])
            self.assertIn(messages[5504]["content"], prompts[0])
            self.assertNotIn(messages[0]["content"], "".join(prompts))
            self.assertEqual(updated[1:], messages[-33:])
            self.assertIn("增量摘要", updated[0]["content"])
            generate.reset_mock()
            self.assertEqual(proxy.compact(messages), updated)
            generate.assert_not_called()

    def test_shrink_summary_to_keep_large_latest_turn(self):
        messages = [{"role": "user", "content": "x" * size} for size in (800, 2400)]
        with patch.object(proxy, "request_json", return_value="memory"):
            result = proxy.compact(messages)
        self.assertEqual(result[-1], messages[-1])
        self.assertIn("memory", result[0]["content"])

    def test_legacy_summary_key_and_failed_extension(self):
        messages = [{"role": "user", "content": str(i) + "中" * 900} for i in range(5)]
        serialized = json.dumps(messages[:2], ensure_ascii=False, separators=(",", ":"))
        key = hashlib.sha256(f"v2:demo:4096:736:{serialized}".encode()).hexdigest()
        with closing(proxy.database()) as db:
            db.execute("INSERT INTO summaries(key,value) VALUES(?,?)", (key, "legacy memory"))
            db.commit()
        with patch.object(proxy, "request_json", side_effect=TimeoutError) as call:
            self.assertIn("legacy memory", proxy.compact(messages[:4])[0]["content"])
            call.assert_not_called()
            self.assertIn("[Excerpt]", proxy.compact(messages)[0]["content"])
        with patch.object(proxy, "request_json", return_value="new memory") as call:
            self.assertIn("new memory", proxy.compact(messages)[0]["content"])
            call.assert_called_once()
            self.assertIn("legacy memory", call.call_args.args[0][-1]["content"])

    def test_system_text_and_attachments_stay_out_of_summary(self):
        messages = [
            {"role": "system", "content": "private instruction"},
            {"role": "user", "content": [{"type": "image_url", "image_url": "private pixels"}]},
            {"role": "user", "content": "A" * 1100},
            {"role": "user", "content": "B" * 1100},
        ]
        with patch.object(proxy, "request_json", return_value="summary") as call:
            result = proxy.compact(messages)
            self.assertEqual(result[0], messages[0])
            self.assertIn("[attachment]", call.call_args_list[0].args[0][-1]["content"])
            self.assertNotIn("private", repr(call.call_args_list))
