from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".local" / "content-cache"
CACHE_FORMAT = b"piharness-content-v4"
DOCUMENT_TYPES = {".docx", ".xlsx", ".pptx", ".epub", ".ipynb"}
TEXT_TYPES = {".txt", ".md", ".json", ".csv", ".js", ".ts", ".py", ".html", ".xml"}
DOCUMENT_LIMIT = 16 << 20
PDF_LIMIT = 64 << 20
PDF_PAGES = 4
PDF_PIXELS = 8_000_000


def _pdf_end(start: int, end: int | None) -> int:
    if start < 1 or (end is not None and end < start):
        raise ValueError("Use a PDF page range starting at 1 or later, with end page at least start page")
    last = start + PDF_PAGES - 1
    return min(end, last) if end is not None else last


def _pdf_scale(page):
    width, height = page.get_size()
    if all(math.isfinite(side) and side > 0 for side in (width, height)):
        for scale in (1.5, 1.0, 0.75, 0.5, 0.25, 0.125):
            w, h = math.ceil(width * scale), math.ceil(height * scale)
            if max(w, h) <= 8192 and w * h <= PDF_PIXELS:
                return scale
    raise ValueError("PDF page dimensions exceed the local rendering budget")


def extract_pdf(source: Path, key: str, start: int = 1, end: int | None = None) -> dict:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF reading requires pypdf from requirements-optional.txt") from exc
    with source.open("rb") as stream, PdfReader(stream) as reader:
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF is password protected")
        total = len(reader.pages)
        if not 1 <= start <= total:
            raise ValueError(f"start page must be between 1 and {total}")
        last = min(total, _pdf_end(start, end))
        pages = []
        for i in range(start - 1, last):
            text = reader.pages[i].extract_text() or ""
            if len(text) > 1_000_000:
                raise ValueError(f"PDF page {i + 1} exceeds the text limit")
            pages.append(text)
    data = {"kind": "pdf", "pages": pages, "totalPages": total,
            "startPage": start, "endPage": last, "renderedPages": []}
    meaningful = sum(character.isalnum() for text in pages for character in text)
    if meaningful >= max(80, len(pages) * 40):
        return data
    image_dir = CACHE / key
    image_dir.mkdir(parents=True, exist_ok=True)
    try:
        import pypdfium2 as pdfium
        with pdfium.PdfDocument(source) as document:
            for index in range(start, last + 1):
                target = image_dir / f"page-{index:04d}.png"
                if not target.is_file():
                    with closing(document[index - 1]) as page:
                        page.render(scale=_pdf_scale(page)).to_pil().save(target)
                data["renderedPages"].append(str(target))
    except ImportError as exc:
        raise ValueError("PDF rendering requires pypdfium2 and Pillow from requirements-optional.txt") from exc
    return data


def load_or_extract(source: Path, key: str, start: int = 1, end: int | None = None) -> tuple[dict, bool]:
    cache_dir = CACHE / key
    suffix = source.suffix.lower()
    if suffix == ".pdf":
        # Share the cached pages between differently bounded requests and offset continuations.
        manifest = cache_dir / f"pages-{start}-{_pdf_end(start, end)}.json"
    else:
        manifest = cache_dir / "content.json"
    cache_dir.mkdir(parents=True, exist_ok=True)
    hit = manifest.is_file()
    if hit:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    elif suffix == ".pdf":
        data = extract_pdf(source, key, start, end)
    elif suffix in DOCUMENT_TYPES or suffix in TEXT_TYPES:
        with source.open("rb") as stream:
            raw = stream.read(DOCUMENT_LIMIT + 1)
        if len(raw) > DOCUMENT_LIMIT:
            raise ValueError("Document exceeds the 16 MiB reader limit")
        if suffix in TEXT_TYPES:
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = raw.decode("gb18030", errors="replace")
            data = {"kind": "text", "text": text, "renderedPages": []}
        elif suffix in {".docx", ".xlsx"}:
            from piharness.documents import office
            parts = [f"[Sheet {i}]\n{text}" if i else text
                     for i, text in office(raw, suffix, bounded=True)]
            data = {"kind": "office", "text": "\n".join(parts), "renderedPages": []}
        else:
            from piharness.documents import markdown_document
            data = {"kind": "markdown", "text": markdown_document(raw, suffix), "renderedPages": []}
    else:
        raise ValueError(f"no content adapter for {source.suffix or 'this file type'}")
    if not hit:
        manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    data["cache"] = str(manifest)
    return data, hit


def page_text(pages: list[str], start_page: int) -> str:
    return "\n\n".join(
        f"--- Page {number} ---\n{text}" for number, text in enumerate(pages, start_page)
    )


def cache_key(source: Path) -> str:
    suffix = source.suffix.lower()
    if suffix not in DOCUMENT_TYPES | TEXT_TYPES | {".pdf"}:
        raise ValueError(f"no content adapter for {suffix or 'this file type'}")
    if not source.is_file():
        raise ValueError("Select a regular local file")
    limit = PDF_LIMIT if suffix == ".pdf" else DOCUMENT_LIMIT
    if source.stat().st_size > limit:
        raise ValueError(f"Document exceeds the {limit >> 20} MiB reader limit")
    digest = hashlib.sha256()
    digest.update(CACHE_FORMAT + suffix.encode() + b"\0")
    if suffix in {".docx", ".xlsx"}:
        digest.update(b"office-v2\0")
    elif suffix == ".pdf":
        digest.update(b"pdf-window-v1\0")
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            limit -= len(block)
            if limit < 0:
                raise ValueError("Document grew beyond the reader limit")
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--max-chars", type=int, default=16000)
    parser.add_argument("--max-bytes", type=int)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--start-page", type=int)
    parser.add_argument("--end-page", type=int)
    args = parser.parse_args()
    try:
        source = Path(args.path).expanduser().resolve(strict=True)
        if source.suffix.lower() != ".pdf" and (args.start_page is not None or args.end_page is not None):
            raise ValueError("page ranges are only supported for PDF files")
        start = args.start_page if args.start_page is not None else 1
        data, hit = load_or_extract(source, cache_key(source), start, args.end_page)
        total_pages = data.get("totalPages")
        next_page = None
        if total_pages:
            full_text = page_text(data["pages"], data["startPage"])
            if data["endPage"] < min(total_pages, args.end_page or total_pages):
                next_page = data["endPage"] + 1
        else:
            full_text = data["text"]
        offset = max(0, args.offset)
        text = full_text[offset:offset + max(1, args.max_chars)]
        if args.max_bytes is not None:
            # Always fit one full code point. Advance only by the characters actually returned.
            text = text.encode("utf-8")[:max(4, args.max_bytes)].decode("utf-8", errors="ignore")
        next_offset = offset + len(text) if offset + len(text) < len(full_text) else None
        rendered_pages = data.get("renderedPages", [])
        payload = {
            "source": str(source), "cache": data["cache"], "cacheHit": hit,
            "renderedPages": rendered_pages, "needsVisionOcr": bool(rendered_pages),
            "text": text, "truncated": next_offset is not None or next_page is not None, "offset": offset,
            "nextOffset": next_offset, "nextPage": next_page if next_offset is None else None,
            "startPage": data.get("startPage"), "endPage": data.get("endPage"), "totalPages": total_pages,
        }
        # ASCII escapes keep the JSON transport safe in legacy GBK cmd/PowerShell;
        # the Pi extension decodes JSON back into normal Unicode.
        print(json.dumps(payload, ensure_ascii=True))
        return 0
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
