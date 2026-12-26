"""Offline Office readers and opt-in Tesseract OCR."""
import io
import os
import re
import subprocess
from xml.etree import ElementTree
import zipfile

from .config import CREATE_NO_WINDOW


def office(raw, suffix, *, bounded=False):
    """Use smaller XML and archive budgets for unattended sampling than explicit imports."""
    if bounded and raw.count(b"PK\x01\x02") > 1024:
        raise ValueError("Too many Office entries")
    xml_left = (2 if bounded else 64) << 20
    text_left = (8 if bounded else 64) << 20
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 64 * 1024**2:
            raise ValueError("Expanded Office document exceeds 64 MiB")

        def tree(name):
            nonlocal xml_left
            info = archive.getinfo(name)
            xml_left -= info.file_size
            if xml_left < 0 or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise ValueError("Office XML too large or unsupported")
            data = archive.read(info)
            check = data.replace(b"\0", b"").upper()
            if b"<!DOCTYPE" in check or b"<!ENTITY" in check:
                raise ValueError("Unsupported Office XML")
            return ElementTree.fromstring(data)

        def text(node):
            return "".join(t.text or "" for t in node.iterfind(".//{*}t"))

        if suffix == ".docx":
            yield 0, "\n".join(text(p) for p in tree("word/document.xml").iterfind(".//{*}p"))
            return
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            shared = [text(si) for si in tree("xl/sharedStrings.xml")]
        for name in sorted(archive.namelist()):
            match = re.fullmatch(r"xl/worksheets/sheet([0-9]+).xml", name)
            if not match:
                continue
            rows = []
            for row in tree(name).iterfind(".//{*}row"):
                cells = []
                for cell in row.findall("{*}c"):
                    value = cell.findtext("{*}v") or ""
                    if cell.get("t") == "s":
                        value = shared[int(value)]
                    elif cell.get("t") == "inlineStr":
                        value = text(cell)
                    # Bound expansion when many cells refer to one large shared string.
                    text_left -= len(value) + 1
                    if text_left < 0:
                        raise ValueError("Spreadsheet text exceeds expansion limit")
                    cells.append(value)
                rows.append("\t".join(cells))
            yield int(match[1]), "\n".join(rows)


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
