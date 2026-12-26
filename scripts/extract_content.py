from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".local" / "content-cache"
CACHE_FORMAT = b"piharness-content-v4"
DOCUMENT_TYPES = {".docx", ".xlsx", ".pptx", ".epub", ".ipynb"}
DOCUMENT_LIMIT = 16 << 20


def extract_pdf(source: Path, key: str) -> tuple[list[str], list[str]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError("PDF reading requires pypdf from requirements-optional.txt") from exc
    reader = PdfReader(source)
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("PDF is password protected")
    pages = [page.extract_text() or "" for page in reader.pages]
    text = "\n".join(pages)
    meaningful = sum(character.isalnum() for character in text)
    if meaningful >= max(80, len(reader.pages) * 40):
        return pages, []
    image_dir = CACHE / key
    image_dir.mkdir(parents=True, exist_ok=True)
    images: list[str] = []
    try:
        import pypdfium2 as pdfium
        with pdfium.PdfDocument(source) as document:
            for index, page in enumerate(document, 1):
                target = image_dir / f"page-{index:04d}.png"
                if not target.is_file():
                    page.render(scale=1.5).to_pil().save(target)
                images.append(str(target))
    except ImportError as exc:
        raise ValueError("PDF rendering requires pypdfium2 and Pillow from requirements-optional.txt") from exc
    return pages, images


def load_or_extract(source: Path, key: str) -> tuple[dict, bool]:
    cache_dir = CACHE / key
    manifest = cache_dir / "content.json"
    if manifest.is_file():
        return json.loads(manifest.read_text(encoding="utf-8")), True

    cache_dir.mkdir(parents=True, exist_ok=True)
    if source.suffix.lower() == ".pdf":
        pages, rendered_pages = extract_pdf(source, key)
        data = {"kind": "pdf", "pages": pages, "renderedPages": rendered_pages}
    elif source.suffix.lower() in DOCUMENT_TYPES:
        from piharness.documents import markdown_document, office
        suffix = source.suffix.lower()
        with source.open("rb") as stream:
            raw = stream.read(DOCUMENT_LIMIT + 1)
        if len(raw) > DOCUMENT_LIMIT:
            raise ValueError("Document exceeds the 16 MiB reader limit")
        if suffix in {".docx", ".xlsx"}:
            parts = [f"[Sheet {i}]\n{text}" if i else text
                     for i, text in office(raw, suffix, bounded=True)]
            data = {"kind": "office", "text": "\n".join(parts), "renderedPages": []}
        else:
            data = {"kind": "markdown", "text": markdown_document(raw, suffix), "renderedPages": []}
    elif source.suffix.lower() in {".txt", ".md", ".json", ".csv", ".js", ".ts", ".py", ".html", ".xml"}:
        raw = source.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("gb18030", errors="replace")
        data = {"kind": "text", "text": text, "renderedPages": []}
    else:
        raise ValueError(f"no content adapter for {source.suffix or 'this file type'}")
    manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data, False


def page_text(pages: list[str], start_page: int, end_page: int) -> str:
    return "\n\n".join(
        f"--- Page {number} ---\n{pages[number - 1]}"
        for number in range(start_page, end_page + 1)
    )


def cache_key(source: Path) -> str:
    if source.suffix.lower() in DOCUMENT_TYPES and source.stat().st_size > DOCUMENT_LIMIT:
        raise ValueError("Document exceeds the 16 MiB reader limit")
    digest = hashlib.sha256()
    digest.update(CACHE_FORMAT + source.suffix.lower().encode() + b"\0")
    if source.suffix.lower() in {".docx", ".xlsx"}:
        digest.update(b"office-v2\0")
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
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
        key = cache_key(source)
        CACHE.mkdir(parents=True, exist_ok=True)
        data, hit = load_or_extract(source, key)
        total_pages = len(data.get("pages", [])) or None
        start_page = args.start_page or 1
        end_page = args.end_page or total_pages
        if total_pages:
            if not 1 <= start_page <= total_pages:
                raise ValueError(f"start page must be between 1 and {total_pages}")
            end_page = min(end_page or total_pages, total_pages)
            if end_page < start_page:
                raise ValueError("end page must not be before start page")
            full_text = page_text(data["pages"], start_page, end_page)
        else:
            if args.start_page is not None or args.end_page is not None:
                raise ValueError("page ranges are only supported for PDF files")
            full_text = data["text"]
        offset = max(0, args.offset)
        text = full_text[offset:offset + max(1, args.max_chars)]
        if args.max_bytes is not None:
            # Always fit one full code point. Advance only by the characters actually returned.
            text = text.encode("utf-8")[:max(4, args.max_bytes)].decode("utf-8", errors="ignore")
        next_offset = offset + len(text) if offset + len(text) < len(full_text) else None
        rendered_pages = data.get("renderedPages", [])
        if total_pages and rendered_pages:
            rendered_pages = rendered_pages[start_page - 1:end_page]
        payload = {
            "source": str(source), "cache": str(CACHE / key / "content.json"), "cacheHit": hit,
            "renderedPages": rendered_pages, "needsVisionOcr": bool(rendered_pages),
            "text": text, "truncated": next_offset is not None, "offset": offset,
            "nextOffset": next_offset, "startPage": start_page if total_pages else None,
            "endPage": end_page if total_pages else None, "totalPages": total_pages,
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
