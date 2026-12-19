import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
from piharness.knowledge import Library


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.lib = Library(self.root)
        self.file = self.root / "使用说明.md"
        self.file.write_text("显存预算\nGPU Memory Allocation\n" + "模型参数\n" * 200 + "checkpoint", "utf8")

    def test_unicode_boundaries_and_isolation(self):
        self.lib.add(self.file)
        self.assertEqual(self.lib.search("显存预算")[0]["path"], str(self.file))
        self.assertIn("GPU", self.lib.search("gpu MEMORY")[0]["text"])
        self.assertGreater(self.lib.search("checkpoint")[0]["line"], 1)
        self.assertEqual(self.lib.search('"""*'), [])
        self.assertEqual(Library(self.root / "other").search("显存预算"), [])

    def test_incremental_update_and_remove(self):
        doc = self.lib.add(self.file)
        self.assertEqual(self.lib.add(self.file)["status"], "unchanged")
        self.file.write_text("replacement", "utf8")
        self.assertEqual(self.lib.refresh()[0]["status"], "updated")
        self.assertFalse(self.lib.search("gpu"))
        self.assertEqual(len(self.lib.documents()), 1)
        self.assertTrue(self.lib.remove(doc["id"]))
        self.assertFalse(self.lib.search("replacement"))
        self.assertTrue(self.file.exists())

    def test_failed_refresh_preserves_last_good_index(self):
        self.lib.add(self.file)
        self.file.write_bytes(b"")
        self.assertIn("error", self.lib.refresh()[0])
        self.assertTrue(self.lib.search("GPU"))
        self.file.unlink()
        self.assertIn("error", self.lib.refresh()[0])
        self.assertEqual(len(self.lib.documents()), 1)

    def test_page_citation(self):
        with patch("piharness.knowledge.pages", return_value=[(1, "intro"), (2, "appendix")]):
            self.lib.add(self.file)
        self.assertEqual(self.lib.search("appendix")[0]["page"], 2)

    def test_command_transport(self):
        shutil.copytree(SCRIPTS / "piharness", self.root / "scripts/piharness")
        cli = shutil.copy(SCRIPTS / "knowledge.py", self.root / "scripts")
        command = [sys.executable, "-B", cli]
        subprocess.check_output([*command, "add", str(self.file)])
        import os
        with patch.dict(os.environ, PIHARNESS_LIBRARY="alternate"):
            self.assertEqual(json.loads(subprocess.check_output([*command, "list"])), [])
        hits = json.loads(subprocess.check_output([*command, "search", "--limit", "1", "--", "模型参数"]))
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["path"], str(self.file))

    def test_answer_includes_late_match(self):
        from piharness.knowledge import excerpts
        self.file.write_text("intro " * 120 + " referenceTarget1234", "utf8")
        self.lib.add(self.file)
        result = list(excerpts("referenceTarget1234", self.lib.search("referenceTarget1234")))
        self.assertIn("referenceTarget1234", result[0]["text"])
        self.assertLessEqual(len(result[0]["text"]), 650)

    def test_refresh_skips_reads_and_checks_duplicates(self):
        self.lib.add(self.file)
        with patch.object(Path, "read_bytes", side_effect=AssertionError):
            self.assertEqual(self.lib.refresh()[0]["status"], "unchanged")
        copy = self.root / "copy.md"
        shutil.copy(self.file, copy)
        self.lib.add(copy)
        self.assertEqual(len(self.lib.duplicates()), 2)
        self.lib.remove(self.lib.documents()[0]["id"])
        self.assertEqual(len(self.lib.search("GPU")), 1)
        self.assertFalse(self.lib.duplicates())

    def test_office_readers(self):
        from zipfile import ZipFile
        for ext, entry, xml in [
            ("docx", "word/document.xml", "<doc><p><t>Airport</t></p></doc>"),
            ("xlsx", "xl/worksheets/sheet1.xml", '<s><row><c t="inlineStr"><is><t>Airport</t></is></c></row></s>'),
        ]:
            path = self.root / ("office." + ext)
            with ZipFile(path, "w") as archive:
                archive.writestr(entry, xml)
            self.lib.add(path)
        self.assertEqual(len(self.lib.search("airport")), 2)

    def test_named_folder_import(self):
        from piharness.knowledge import folder_files
        lib = Library(self.root, "demo")
        self.assertFalse(lib.import_files(folder_files(self.root), lambda: True))
        self.assertEqual(len(lib.import_files(folder_files(self.root))), 1)
        self.assertFalse(self.lib.documents())
        with self.assertRaises(ValueError):
            Library(self.root, "../bad")

    def test_vector_expansion(self):
        from piharness import vectors
        import os
        self.lib.add(self.file)
        with patch.dict(os.environ, PIHARNESS_VECTORS="test.vec"), patch.object(vectors, "nearest", return_value={"gpu": .8}):
            self.assertIn("GPU", self.lib.search("graphics")[0]["text"])

    def test_ranked_limit(self):
        for n in range(12):
            path = self.root / f"topic{n}.txt"
            path.write_text("budget details " * (n + 1), "utf8")
            self.lib.add(path)
        self.assertEqual(len(self.lib.search("budget", 3)), 3)
        self.assertEqual(len(self.lib.search("budget missingterm", 2)), 2)
