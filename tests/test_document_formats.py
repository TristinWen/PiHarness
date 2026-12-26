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

    def test_docx_run_boundaries_preserve_tabs_breaks_and_paragraphs(self):
        source = self.root / "notes.docx"
        with zipfile.ZipFile(source, "w") as package:
            package.writestr("word/document.xml", """
                <w:document xmlns:w="urn:test"><w:body>
                  <w:p><w:pPr><w:tabs><w:tab w:pos="50"/></w:tabs></w:pPr>
                    <w:r><w:t>Item</w:t><w:tab/><w:t>Cost</w:t></w:r>
                    <w:r><w:br/><w:t>Next</w:t><w:cr/><w:t>Line</w:t></w:r></w:p>
                  <w:p><w:hyperlink><w:r><w:t>Link</w:t></w:r></w:hyperlink></w:p>
                </w:body></w:document>""")
        self.assertEqual(self.read(source)["text"], "Item\tCost\nNext\nLine\nLink")

    def test_xlsx_numeric_sheet_order_and_sparse_columns(self):
        source = self.root / "expenses.xlsx"
        with zipfile.ZipFile(source, "w") as package:
            for n in (10, 1, 2):
                package.writestr(f"xl/worksheets/sheet{n}.xml", """
                    <worksheet xmlns="urn:test"><sheetData>
                      <row><c r="A1" t="inlineStr"><is><t>ID</t></is></c><c r="C1"><v>30</v></c></row>
                      <row><c r="B2"><v>1</v></c><c r="AA2"><v>5</v></c></row>
                    </sheetData></worksheet>""")
        sheets = list(documents.office(source.read_bytes(), ".xlsx", bounded=True))
        self.assertEqual([n for n, _ in sheets], [1, 2, 10])
        self.assertEqual(sheets[0][1], "ID\t\t30\n\t1" + "\t" * 25 + "5")

    def test_xlsx_sparse_columns_cannot_exceed_expansion_budget(self):
        source = self.root / "sparse.xlsx"
        with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as package:
            rows = "".join(f'<row><c r="XFD{i}"><v>0</v></c></row>' for i in range(1, 514))
            package.writestr("xl/worksheets/sheet1.xml", f"<worksheet>{rows}</worksheet>")
        with self.assertRaisesRegex(ValueError, "expansion limit"):
            list(documents.office(source.read_bytes(), ".xlsx", bounded=True))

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

    def test_pdf_text_and_unsupported_inputs_rejected_before_hashing(self):
        for name, size in [("huge.txt", 17 << 20), ("huge.pdf", 65 << 20), ("unsupported.bin", 10)]:
            source = self.root / name
            with source.open("wb") as stream:
                stream.truncate(size)
            with self.subTest(name=name), patch.object(Path, "open", side_effect=AssertionError):
                with self.assertRaisesRegex(ValueError, "MiB|no content adapter"):
                    extract_content.cache_key(source)

    def test_pdf_range_and_offset_resume_without_extracting_other_pages(self):
        try:
            from pypdf import PageObject, PdfWriter
        except ImportError:
            self.skipTest("pypdf is optional")
        source = self.root / "text.pdf"
        writer = PdfWriter()
        for _ in range(9):
            writer.add_blank_page(width=160, height=100)
        writer.write(source)
        with patch.object(PageObject, "extract_text", return_value="word " * 40) as extract:
            first = self.read(source, "--start-page", "3", "--end-page", "8", "--max-chars", "23")
            self.assertEqual(extract.call_count, 4)
            self.assertEqual((first["startPage"], first["endPage"], first["totalPages"]), (3, 6, 9))
            self.assertEqual(first["nextOffset"], 23)
            self.assertIsNone(first["nextPage"])
            self.assertIn("Page 3", first["text"])
            rest = self.read(source, "--start-page", "3", "--end-page", "8", "--offset", "23")
            self.assertTrue(rest["cacheHit"])
            self.assertTrue(rest["truncated"])
            self.assertIsNone(rest["nextOffset"])
            self.assertEqual(rest["nextPage"], 7)
            self.assertIn("Page 6", rest["text"])
            self.assertNotIn("Page 7", rest["text"])
            self.assertEqual(extract.call_count, 4)
            last = self.read(source, "--start-page", "7", "--end-page", "8")
            self.assertNotEqual(last["cache"], first["cache"])
            self.assertEqual(extract.call_count, 6)
            self.assertIn("Page 7", last["text"])
            self.assertFalse(last["truncated"])
            self.assertIsNone(last["nextPage"])
            through_end = self.read(source, "--start-page", "7")
            self.assertEqual(through_end["endPage"], 9)
            self.assertIsNone(through_end["nextPage"])
            with self.assertRaisesRegex(ValueError, "range"):
                extract_content.load_or_extract(source, extract_content.cache_key(source), 4, 2)

    def test_pdf_renders_selected_pages_only_with_pixel_limit(self):
        try:
            from pypdf import PdfWriter
            import pypdfium2
            from PIL import Image
        except ImportError:
            self.skipTest("PDF rendering is optional")
        source = self.root / "scans.pdf"
        writer = PdfWriter()
        for _ in range(8):
            writer.add_blank_page(width=400, height=400)
        writer.write(source)
        with patch.object(extract_content, "PDF_PIXELS", 100000):
            result = self.read(source, "--start-page", "5", "--end-page", "5")
        self.assertEqual(len(result["renderedPages"]), 1)
        path = Path(result["renderedPages"][0])
        self.assertEqual(path.name, "page-0005.png")
        self.assertEqual(list(self.root.rglob("*.png")), [path])
        with Image.open(path) as image:
            self.assertLessEqual(image.width * image.height, 100000)
        self.assertIsNone(result["nextPage"])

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
