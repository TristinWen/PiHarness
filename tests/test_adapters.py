"""Exercise local integrations without downloads or installed model weights."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import engines, knowledge


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.library = knowledge.Library(self.folder)

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "Optional NumPy")
    def test_word_vectors_find_a_semantic_match(self):
        source = self.folder / "test.txt"
        source.write_text("A car on the road", "utf8")
        self.library.add(source)
        vectors = self.folder / "words.vec"
        vectors.write_text("3 2\nautomobile 1 0\ncar 0.99 0.05\nroad 0 1\n", "utf8")
        with patch.dict(os.environ, PIHARNESS_VECTORS=str(vectors)):
            self.assertEqual(self.library.search("automobile")[0]["path"], str(source))

    def test_offline_image_ocr(self):
        image = self.folder / "scan.png"
        image.write_bytes(b"fake image")
        with patch("piharness.documents.subprocess.run") as run:
            run.return_value.stdout = b"An indexed scan"
            self.library.add(image)
            self.assertEqual(run.call_args.kwargs["input"], image.read_bytes())
            self.assertEqual(self.library.search("indexed")[0]["page"], 1)

    def test_external_adapters_keep_requests_on_loopback(self):
        for name, port in (("ollama", 11434), ("lmstudio", 1234), ("openai-local", 4567)):
            with patch.dict(os.environ, PIHARNESS_CHAT_ENGINE=name, PIHARNESS_CHAT_PORT="4567",
                            PIHARNESS_CHAT_MODEL="test"), patch.object(engines.http.client, "HTTPConnection") as http:
                conn = http.return_value
                models = Mock(status=200)
                models.read.return_value = b'{"data":[{"id":"other"}]}'
                stream = Mock(status=200)
                stream.__iter__ = lambda _: iter([b'data: {"choices":[{"delta":{"content":"done"}}]}', b'data: [DONE]'])
                conn.getresponse.side_effect = [models, stream]
                self.assertEqual(engines.chat([], "en", self.fail, Mock(), lambda: False), "done")
                http.assert_called_once_with("127.0.0.1", port, timeout=120)
                self.assertEqual(json.loads(conn.request.call_args.args[2])["model"], "test")
                conn.close.assert_called_once()
