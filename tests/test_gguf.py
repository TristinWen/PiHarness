"""GGUF tokenizer arrays must not require one file operation per token."""
from io import BytesIO
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import gguf


def string(data):
    return struct.pack("<Q", len(data)) + data


class CountingStream(BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.read_sizes = []

    def read(self, size=-1):
        self.read_sizes.append(size)
        return super().read(size)


class VocabularyTests(unittest.TestCase):
    def test_tokenizer_skips_in_bounded_blocks_and_preserves_next_field(self):
        # The second length prefix straddles the 256 KiB block boundary.
        array = string(b"x" * 262131) + (string(b"") + string(b"token")) * 20000
        stream = CountingStream(struct.pack("<IQ", 8, 40001) + array + b"next")
        gguf._skip_gguf_value(stream, 9)
        self.assertEqual(stream.read(4), b"next")
        self.assertLess(len(stream.read_sizes), 100)
        self.assertTrue(all(0 <= size <= 256 * 1024 for size in stream.read_sizes))

    def test_large_string_and_empty_array_preserve_metadata_and_tensor_count(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mock.gguf"
            path.write_bytes(
                struct.pack("<4sIQQ", b"GGUF", 3, 1, 3)
                + string(b"first") + struct.pack("<IIQ", 9, 8, 0)
                + string(b"tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 2)
                + string(b"y" * 300000) + string(b"")
                + string(b"general.architecture") + struct.pack("<I", 8) + string(b"test")
                + string(b"tensor") + struct.pack("<IQQIQ", 2, 10, 20, 1, 0)
            )
            self.assertEqual(gguf.gguf_context_metadata(path), {"general.architecture": "test", "parameters": 200})

    def test_truncated_final_vocabulary_entry_fails_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "mock.gguf"
            header = struct.pack("<4sIQQ", b"GGUF", 3, 0, 1)
            array = string(b"tokens") + struct.pack("<IIQ", 9, 8, 1)
            for payload in (b"x", struct.pack("<Q", 200) + b"short", struct.pack("<Q", 2**64 - 1)):
                path.write_bytes(header + array + payload)
                self.assertIsNone(gguf.gguf_context_metadata(path))
