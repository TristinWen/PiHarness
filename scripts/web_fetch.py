from __future__ import annotations

import argparse
import json
import re
import http.client
import ipaddress
import socket
from urllib.parse import urljoin, urlsplit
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


def public_address(host: str, port: int) -> str:
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for record in records:
        address = ipaddress.ip_address(record[4][0])
        if not address.is_global or address.is_multicast or address.is_reserved:
            raise ValueError("Only public web addresses are allowed")
    return records[0][4][0]


def fetch(url: str):
    for _ in range(6):
        target = urlsplit(url)
        if target.scheme not in ("http", "https") or not target.hostname or target.username is not None:
            raise ValueError("Expected a public HTTP or HTTPS URL without credentials")
        cls = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        connection = cls(target.hostname, target.port or cls.default_port, timeout=25)
        address = public_address(connection.host, connection.port)
        # Connect to the checked IP while keeping the hostname for TLS and Host.
        connection._create_connection = lambda pair, *args: socket.create_connection((address, pair[1]), *args)
        try:
            path = target.path or "/"
            if target.query:
                path += "?" + target.query
            connection.request("GET", path, headers={"User-Agent": "Mozilla/5.0 PiHarness/1.0"})
            with connection.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.getheader("Location") or "")
                    continue
                if not 200 <= response.status < 300:
                    raise ValueError(f"HTTP {response.status}")
                return (response.headers.get_content_type(), response.headers.get_content_charset() or "utf-8",
                        response.read(2_000_001), url)
        finally:
            connection.close()
    raise ValueError("Too many redirects")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch one public web page and return bounded UTF-8 text as JSON.")
    parser.add_argument("url")
    parser.add_argument("--max-chars", type=int, default=16000)
    parser.add_argument("--max-bytes", type=int)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    limit = min(max(args.max_chars, 1), 50000)
    content_type, charset, raw, final_url = fetch(args.url)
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
    offset = max(0, args.offset)
    chunk = text[offset:offset + limit]
    if args.max_bytes is not None:
        chunk = chunk.encode("utf-8")[:max(4, args.max_bytes)].decode("utf-8", errors="ignore")
    next_offset = offset + len(chunk) if offset + len(chunk) < len(text) else None
    print(json.dumps({
        "url": final_url, "contentType": content_type, "text": chunk,
        "offset": offset, "nextOffset": next_offset,
        "truncated": next_offset is not None or len(raw) > 2_000_000,
    }, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True))
        raise SystemExit(1)
