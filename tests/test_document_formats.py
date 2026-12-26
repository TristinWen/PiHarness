from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import extract_content
from piharness import documents


class LocalDocumentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(extract_content, "CACHE", self.root / "cache"))

    def read(self, source, *options):
        stdout = io.StringIO()
        with patch.object(sys, "argv", ["extract_content.py", str(source), *options]), redirect_stdout(stdout):
            self.assertEqual(extract_content.main(), 0)
        return json.loads(stdout.getvalue())

    def test_missing_parsers_never_install_or_run_subprocesses(self):
        before = sys.path.copy()
        with patch.dict(sys.modules, {"markitdown": None, "pypdf": None}), \
                patch("subprocess.run", side_effect=AssertionError) as child:
            with self.assertRaisesRegex(ValueError, "markitdown"):
                documents.markdown_document(b"{}", ".ipynb")
            with self.assertRaisesRegex(ValueError, "pypdf"):
                extract_content.extract_pdf(self.root / "file.pdf", "key")
            child.assert_not_called()
        self.assertEqual(before, sys.path)

    def test_oversize_inputs_and_unsupported_dispatch_rejected_before_conversion(self):
        source = self.root / "slides.pptx"
        with source.open("wb") as stream:
            stream.truncate(extract_content.DOCUMENT_LIMIT + 1)
        with self.assertRaisesRegex(ValueError, "16 MiB"):
            extract_content.cache_key(source)
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            documents.markdown_document(b"https://example.invalid/", ".url")
        for body, message in [(b"<!DOCTYPE test>", "Unsupported"), (b"x" * (9 << 20), "too large")]:
            with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as package:
                package.writestr("ppt/slides/slide1.xml", body)
            with self.assertRaisesRegex(ValueError, message):
                documents.markdown_document(source.read_bytes(), ".pptx")

    def test_low_density_pdf_uses_installed_renderer_or_reports_missing_dependency(self):
        try:
            from pypdf import PdfWriter
        except ImportError:
            self.skipTest("pypdf is optional")
        source = self.root / "blank.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=160, height=100)
        writer.write(source)
        with patch.dict(sys.modules, {"pypdfium2": None}), patch("subprocess.run", side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError, "pypdfium2"):
                extract_content.extract_pdf(source, "blank")
        try:
            import pypdfium2
            from PIL import Image
        except ImportError:
            self.skipTest("PDF rendering is optional")
        payload = self.read(source)
        self.assertTrue(payload["needsVisionOcr"])
        self.assertEqual(payload["totalPages"], 1)
        with Image.open(payload["renderedPages"][0]) as rendered:
            self.assertEqual(rendered.size, (240, 150))

    def require_markitdown(self):
        with patch.object(sys, "path", [str(documents.LOCAL / "markitdown"), *sys.path]):
            try:
                from markitdown import ArchiveLimits
            except ImportError:
                self.skipTest("markitdown is optional")

    def test_real_pptx_notes_pagination_and_cache(self):
        self.require_markitdown()
        with patch.object(sys, "path", [str(documents.LOCAL / "markitdown"), *sys.path]):
            try:
                from pptx import Presentation
            except ImportError:
                self.skipTest("python-pptx is optional")
            source = self.root / "报告.PPTX"
            deck = Presentation()
            slide = deck.slides.add_slide(deck.slide_layouts[0])
            slide.shapes.title.text = "进展汇报"
            slide.notes_slide.notes_text_frame.text = "Presenter notes"
            deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Next steps"
            deck.save(str(source))
        with patch("socket.socket.connect", side_effect=AssertionError) as connect:
            first = self.read(source, "--max-bytes", "31")
            self.assertFalse(first["cacheHit"])
            self.assertTrue(first["truncated"])
            self.assertLessEqual(len(first["text"].encode()), 31)
            with patch.object(documents, "markdown_document", side_effect=AssertionError):
                rest = self.read(source, "--offset", str(first["nextOffset"]))
            self.assertTrue(rest["cacheHit"])
            self.assertFalse(rest["truncated"])
            text = first["text"] + rest["text"]
            for expected in ("进展汇报", "Presenter notes", "Next steps"):
                self.assertIn(expected, text)
            connect.assert_not_called()

    def test_epub_keeps_chapter_text_without_following_external_resources(self):
        self.require_markitdown()
        source = self.root / "book.epub"
        with zipfile.ZipFile(source, "w") as package:
            package.writestr("mimetype", "application/epub+zip")
            package.writestr("META-INF/container.xml",
                             '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
            package.writestr("book.opf", '<package xmlns:dc="http://purl.org/dc/elements/1.1/">'
                             '<metadata><dc:title>Field guide</dc:title></metadata>'
                             '<manifest><item id="intro" href="intro.xhtml"/></manifest>'
                             '<spine><itemref idref="intro"/></spine></package>')
            package.writestr("intro.xhtml", '<html><body><h1>First chapter</h1><script>bad()</script>'
                             '<img src="https://example.invalid/p.png" /></body></html>')
        with patch("socket.socket.connect", side_effect=AssertionError) as connect:
            text = self.read(source)["text"]
            self.assertIn("Field guide", text)
            self.assertIn("First chapter", text)
            self.assertNotIn("bad()", text)
            connect.assert_not_called()

    def test_notebook_only_exposes_source_without_execution_or_output(self):
        self.require_markitdown()
        source = self.root / "demo.ipynb"
        source.write_text(json.dumps({"nbformat": 4, "nbformat_minor": 0, "cells": [
            {"cell_type": "markdown", "source": ["# Findings"]},
            {"cell_type": "code", "source": ["raise RuntimeError()"], "outputs": [{"text": "private"}]},
        ]}), encoding="utf-8-sig")
        text = self.read(source)["text"]
        self.assertIn("Findings", text)
        self.assertIn("raise RuntimeError()", text)
        self.assertNotIn("private", text)


if __name__ == "__main__":
    unittest.main()
