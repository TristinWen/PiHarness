from __future__ import annotations

import argparse
import json
import re
import urllib.request
from html import unescape
from html.parser import HTMLParser


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.ignored = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in {"script", "style", "svg", "noscript"}:
            self.ignored += 1
        elif tag in {"p", "div", "article", "section", "main", "h1", "h2", "h3", "li", "br", "tr"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style", "svg", "noscript"} and self.ignored:
            self.ignored -= 1

    def handle_data(self, data: str) -> None:
        if not self.ignored:
            self.parts.append(data)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch one public web page and return bounded UTF-8 text as JSON.")
    parser.add_argument("url")
    parser.add_argument("--max-chars", type=int, default=16000)
    args = parser.parse_args()
    limit = min(max(args.max_chars, 1000), 50000)
    request = urllib.request.Request(args.url, headers={"User-Agent": "Mozilla/5.0 QwenHarness/1.0"})
    with urllib.request.urlopen(request, timeout=25) as response:
        content_type = response.headers.get_content_type()
        charset = response.headers.get_content_charset() or "utf-8"
        raw = response.read(2_000_000)
        final_url = response.geturl()
    decoded = raw.decode(charset, errors="replace")
    if content_type in {"text/html", "application/xhtml+xml"}:
        extractor = TextExtractor()
        extractor.feed(decoded)
        text = "".join(extractor.parts)
    elif content_type.startswith("text/") or content_type in {"application/json", "application/xml"}:
        text = decoded
    else:
        raise ValueError(f"unsupported content type {content_type}; download locally and use document_read")
    text = unescape(text)
    text = re.sub(r"[ \t\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text).strip()
    print(json.dumps({"url": final_url, "contentType": content_type, "text": text[:limit], "truncated": len(text) > limit}, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True))
        raise SystemExit(1)
