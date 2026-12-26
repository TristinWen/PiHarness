"""Offline document readers and opt-in Tesseract OCR."""
from contextlib import contextmanager
import io
import os
import re
import subprocess
import sys
from xml.etree import ElementTree
import zipfile

from .config import CREATE_NO_WINDOW, LOCAL


@contextmanager
def _office_package(raw, *, bounded):
    if bounded and raw.count(b"PK\x01\x02") > 1024:
        raise ValueError("Too many Office entries")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = archive.infolist()
        if sum(item.file_size for item in entries) > 64 * 1024**2:
            raise ValueError("Expanded Office document exceeds 64 MiB")
        if any(item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) for item in entries):
            raise ValueError("Unsupported Office compression")
        yield archive


def _xml_bytes(archive, info):
    data = archive.read(info)
    check = data.replace(b"\0", b"").upper()
    if b"<!DOCTYPE" in check or b"<!ENTITY" in check:
        raise ValueError("Unsupported Office XML")
    return data


def _word_text(root):
    # One pass also avoids counting nested paragraphs in text boxes twice.
    parts = []
    for node in root.iter():
        tag = node.tag.rpartition("}")[2]
        if tag == "t":
            parts.append(node.text or "")
        elif tag in ("p", "br", "cr"):
            parts.append("\n")
        elif tag == "tab" and not node.attrib:  # Exclude paragraph tab-stop definitions.
            parts.append("\t")
    return "".join(parts).removeprefix("\n")


def _column(reference, next_column):
    if reference is None:
        return next_column
    match = re.fullmatch("([A-Z]{1,3})[0-9]+", reference)
    if not match:
        raise ValueError("Invalid spreadsheet cell reference")
    col = 0
    for letter in match[1]:
        col = 26 * col + ord(letter) - ord("A") + 1
    if not next_column <= col <= 16384:  # Last Excel column is XFD.
        raise ValueError("Invalid spreadsheet column order or range")
    return col


def office(raw, suffix, *, bounded=False):
    """Use smaller XML and archive budgets for unattended sampling than explicit imports."""
    xml_left = (2 if bounded else 64) << 20
    text_left = (8 if bounded else 64) << 20
    with _office_package(raw, bounded=bounded) as archive:
        def tree(name):
            nonlocal xml_left
            info = archive.getinfo(name)
            xml_left -= info.file_size
            if xml_left < 0:
                raise ValueError("Office XML too large")
            return ElementTree.fromstring(_xml_bytes(archive, info))

        def text(node):
            return "".join(t.text or "" for t in node.iterfind(".//{*}t"))

        if suffix == ".docx":
            yield 0, _word_text(tree("word/document.xml"))
            return
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = [text(si) for si in tree("xl/sharedStrings.xml")]
        sheets = ((int(match[1]), name) for name in archive.namelist()
                  if (match := re.fullmatch(r"xl/worksheets/sheet([0-9]+)\.xml", name)))
        for number, name in sorted(sheets):
            rows = []
            for row in tree(name).iterfind(".//{*}row"):
                cells = []
                next_column = 1
                for cell in row.findall("{*}c"):
                    col = _column(cell.get("r"), next_column)
                    gap = col - next_column
                    next_column = col + 1
                    value = cell.findtext("{*}v") or ""
                    if cell.get("t") == "s":
                        value = shared[int(value)]
                    elif cell.get("t") == "inlineStr":
                        value = text(cell)
                    # Charge omitted columns and repeated shared strings before expanding either.
                    text_left -= gap + len(value) + 1
                    if text_left < 0:
                        raise ValueError("Spreadsheet text exceeds expansion limit")
                    cells.append("\t" * gap + value)
                rows.append("\t".join(cells))
            yield number, "\n".join(rows)


def markdown_document(raw: bytes, suffix: str) -> str:
    """Use only explicit local converters. No URI dispatch, plugins, OCR or LLM calls."""
    if suffix not in {".pptx", ".epub", ".ipynb"}:
        raise ValueError("Unsupported Markdown input")
    if suffix == ".epub" and raw.count(b"PK\x01\x02") > 1024:
        raise ValueError("Too many EPUB entries")
    if suffix == ".pptx":
        # MarkItDown's ArchiveLimits cover EPUB. Its PPTX converter delegates
        # decompression to python-pptx, so check this archive separately.
        with _office_package(raw, bounded=True) as package:
            xml_left = 8 << 20
            for item in package.infolist():
                if item.filename.lower().endswith((".xml", ".rels")):
                    xml_left -= item.file_size
                    if xml_left < 0:
                        raise ValueError("Presentation XML too large")
                    _xml_bytes(package, item)
    # Optional dependencies live outside the shared Python installation.
    local = str(LOCAL / "markitdown")
    sys.path.insert(0, local)
    try:
        try:
            from markitdown import ArchiveLimits, MissingDependencyException, StreamInfo
            from markitdown.converters import EpubConverter, IpynbConverter, PptxConverter
        except ImportError as exc:
            raise ValueError("This format requires markitdown[pptx] from requirements-optional.txt") from exc
        converter = {".pptx": PptxConverter, ".epub": EpubConverter, ".ipynb": IpynbConverter}[suffix]()
        try:
            result = converter.convert(io.BytesIO(raw), StreamInfo(extension=suffix),
                                       archive_limits=ArchiveLimits(max_total_bytes=32 << 20, max_entries=1024))
        except MissingDependencyException as exc:
            raise ValueError("PPTX reading requires the markitdown[pptx] optional dependencies") from exc
    finally:
        sys.path.remove(local)
    if len(result.markdown) > 8 << 20:
        raise ValueError("Converted document exceeds the text limit")
    return result.markdown


def ocr(raw, page=None):
    if page is not None:
        import pypdfium2
        with pypdfium2.PdfDocument(raw) as pdf:
            image = pdf[page]
            if image.get_width() * image.get_height() > 8_000_000:
                raise ValueError("PDF page too large for OCR")
            buffer = io.BytesIO()
            image.render(scale=2).to_pil().save(buffer, format="PNG")
            raw = buffer.getvalue()
    cmd = ["tesseract", "stdin", "stdout", "-l", os.getenv("PIHARNESS_OCR_LANG", "eng")]
    return subprocess.run(cmd, input=raw, capture_output=True, timeout=90, check=True,
                          creationflags=CREATE_NO_WINDOW).stdout.decode("utf8")
