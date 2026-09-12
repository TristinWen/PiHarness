from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".local" / "content-cache"


def ensure(module: str, requirement: str) -> None:
    try:
        __import__(module)
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", requirement], check=True)


def extract_pdf(source: Path, key: str) -> tuple[str, list[str]]:
    ensure("pypdf", "pypdf>=6,<7")
    from pypdf import PdfReader
    reader = PdfReader(source)
    if reader.is_encrypted and not reader.decrypt(""):
        raise ValueError("PDF is password protected")
    text = "\n\n".join(
        f"--- Page {index} ---\n{page.extract_text() or ''}"
        for index, page in enumerate(reader.pages, 1)
    )
    meaningful = sum(character.isalnum() for character in text)
    if meaningful >= max(80, len(reader.pages) * 40):
        return text, []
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
    return text, images


def cache_key(source: Path) -> str:
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("path")
    parser.add_argument("--max-chars", type=int, default=50000)
    args = parser.parse_args()
    try:
        source = Path(args.path).expanduser().resolve(strict=True)
        key = cache_key(source)
        CACHE.mkdir(parents=True, exist_ok=True)
        cached = CACHE / f"{key}.txt"
        hit = cached.is_file()
        rendered_pages: list[str] = []
        if hit:
            text = cached.read_text(encoding="utf-8")
        elif source.suffix.lower() == ".pdf":
            text, rendered_pages = extract_pdf(source, key)
            cached.write_text(text, encoding="utf-8")
        elif source.suffix.lower() in {".txt", ".md", ".json", ".csv", ".js", ".ts", ".py", ".html", ".xml"}:
            text = source.read_text(encoding="utf-8", errors="replace")
            cached.write_text(text, encoding="utf-8")
        else:
            raise ValueError(f"no content adapter for {source.suffix or 'this file type'}; use capability-recovery to install a free parser and extend extract_content")
        if hit:
            image_dir = CACHE / key
            rendered_pages = [str(item) for item in sorted(image_dir.glob("page-*.png"))]
        payload = {"source": str(source), "cache": str(cached), "cacheHit": hit,
                   "renderedPages": rendered_pages, "needsVisionOcr": bool(rendered_pages),
                   "text": text[:args.max_chars], "truncated": len(text) > args.max_chars}
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
