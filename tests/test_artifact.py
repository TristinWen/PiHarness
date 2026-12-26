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

    def test_rebound_forwarder_is_not_a_successful_check(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "ledger.py"
            p.write_text("from pricing import total\ndef _total(x): return total(x)\ntotal = _total")
            self.assertIn("Recursive wrapper", verify(p))
            for source in ("from pricing import total",
                           "from pricing import total as f\ndef total(x): return f(x)",
                           "def f(x): return f(x-1) if x else 0",
                           "def f(f): return f(0)",
                           "def f(x): return f(x)\nf = abs"):
                p.write_text(source)
                self.assertIn("Syntax PASS", verify(p))

    def test_large_or_unsupported_files_never_pass(self):
        with tempfile.TemporaryDirectory() as root:
            p = Path(root) / "sample.xml"
            for data in [b"<!DOCTYPE a><a/>", b"\xff", b" " * 1048577]:
                p.write_bytes(data)
                self.assertIn("unchecked", verify(p))
