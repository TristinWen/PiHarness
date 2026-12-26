import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_file import verify


class ArtifactTests(unittest.TestCase):
    def test_syntax_only_and_malformed_inputs(self):
        with tempfile.TemporaryDirectory() as root:
            for suffix, good, bad in [
                ("py", "raise RuntimeError('must not execute')", "def fail("),
                ("json", '{"a": 1}', '{"a":1,"a":2}'),
                ("json", '["ok"]', '[NaN]'),
                ("xml", "<a/>", "<a>"),
                ("toml", "a=1", "a=2\na=3"),
            ]:
                with self.subTest(file=suffix):
                    p = Path(root) / ("check." + suffix)
                    p.write_text(good, encoding="utf-8-sig")
                    self.assertIn("Syntax PASS", verify(p))
                    p.write_text(bad, encoding="utf-8")
                    self.assertIn("Syntax FAIL", verify(p))

    def test_large_or_unsupported_files_never_pass(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "sample.xml"
            for data in [b"<!DOCTYPE a><a/>", b"\xff", b" " * 1048577]:
                p.write_bytes(data)
                self.assertIn("unchecked", verify(p))
