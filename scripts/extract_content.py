from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".local" / "content-cache"
CACHE_FORMAT = b"piharness-content-v4"


def ensure(module: str, requirement: str) -> None:
    try:
        __import__(module)
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", requirement], check=True, stdout=sys.stderr)


def extract_pdf(source: Path, key: str) -> tuple[list[str], list[str]]:
    ensure("pypdf", "pypdf>=6,<7")
    from pypdf import PdfReader
    reader = PdfReader(source)
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("PDF is password protected")
    pages = [page.extract_text() or "" for page in reader.pages]
    text = "\n".join(pages)
    meaningful = sum(character.isalnum() for character in text)
    if meaningful >= max(80, len(reader.pages) * 40):
        return pages, []
    ensure("pypdfium2", "pypdfium2>=5,<6")
    import pypdfium2 as pdfium
    image_dir = CACHE / key
    image_dir.mkdir(parents=True, exist_ok=True)
    document = pdfium.PdfDocument(source)
    images: list[str] = []
    for index, page in enumerate(document, 1):
        target = image_dir / f"page-{index:04d}.png"
        if not target.is_file():
            page.render(scale=1.5).to_pil().save(target)
        images.append(str(target))
    return pages, images


def load_or_extract(source: Path, key: str) -> tuple[dict, bool]:
    cache_dir = CACHE / key
    manifest = cache_dir / "content.json"
    if manifest.is_file():
        return json.loads(manifest.read_text(encoding="utf-8")), True

    cache_dir.mkdir(parents=True, exist_ok=True)
    rendered_pages: list[str] = []
    if source.suffix.lower() == ".pdf":
        pages, rendered_pages = extract_pdf(source, key)
        data = {"kind": "pdf", "pages": pages, "renderedPages": rendered_pages}
    elif source.suffix.lower() in {".docx", ".xlsx"}:
        from piharness.project_brief import checked_office
        with source.open("rb") as stream:
            raw = stream.read((16 << 20) + 1)
        if len(raw) > 16 << 20:
            raise ValueError("Office document exceeds the 16 MiB reader limit")
        parts = [f"[Sheet {i}]\n{text}" if i else text
                 for i, text in checked_office(raw, source.suffix.lower())]
        data = {"kind": "office", "text": "\n".join(parts), "renderedPages": []}
    elif source.suffix.lower() in {".txt", ".md", ".json", ".csv", ".js", ".ts", ".py", ".html", ".xml"}:
        raw = source.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = raw.decode("gb18030", errors="replace")
        data = {"kind": "text", "text": text, "renderedPages": []}
    else:
        raise ValueError(
            f"no content adapter for {source.suffix or 'this file type'}; "
            "install a free parser and extend extract_content"
        )
    manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data, False


def page_text(pages: list[str], start_page: int, end_page: int) -> str:
    return "\n\n".join(
        f"--- Page {number} ---\n{pages[number - 1]}"
        for number in range(start_page, end_page + 1)
    )


def cache_key(source: Path) -> str:
    digest = hashlib.sha256()
    digest.update(CACHE_FORMAT + source.suffix.lower().encode() + b"\0")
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
