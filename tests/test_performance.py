"""Avoid wall-clock thresholds on shared runners. Count expensive operations."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness.knowledge import Library


class PerformanceTests(unittest.TestCase):
    def test_refresh_without_content_reads_or_extra_connections(self):
        with tempfile.TemporaryDirectory() as tmp:
            library = Library(Path(tmp))
            for n in range(25):
                source = Path(tmp) / f"{n}.txt"
                source.write_text(f"needle {n}")
                library.add(source)
            with patch.object(library, "connect", wraps=library.connect) as connect, \
                    patch.object(Path, "read_bytes", side_effect=AssertionError):
                self.assertTrue(all(row["status"] == "unchanged" for row in library.refresh()))
                connect.assert_called_once()
