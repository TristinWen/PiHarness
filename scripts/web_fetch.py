from __future__ import annotations

import argparse
import http.client
import ipaddress
import json
import re
import socket
import sys
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from piharness.config import LOCAL

_INERT = ("script", "style", "svg", "noscript", "template", "iframe")


def _plain_html(source: str) -> str:
    """A fresh portable install can fetch before the first search installs ddgs."""
    parts = []

    class VisibleText(HTMLParser):
        ignored = 0

        def handle_starttag(self, tag, attrs):
            if tag in _INERT:
                self.ignored += 1

        def handle_endtag(self, tag):
            if tag in _INERT and self.ignored:
                self.ignored -= 1

        def handle_data(self, data):
            if not self.ignored and data.strip():
                parts.append(data)

    parser = VisibleText()
    parser.feed(source)
    parser.close()
    return "\n".join(parts).strip()


def html_text(decoded: str, final_url: str) -> str:
    """Convert only the response in memory. Never follow links or load remote resources."""
    if not decoded.strip():
        return ""
    local = str(LOCAL / "markitdown")
    sys.path.insert(0, local)
    try:
        try:
            from lxml import etree, html  # Already required by ddgs.
        except ImportError:
            return _plain_html(decoded)

        parser = html.HTMLParser(encoding="utf-8", no_network=True, remove_comments=True)
        try:
            body = html.document_fromstring(decoded.encode("utf-8"), parser=parser).body
        except etree.ParserError:
            return _plain_html(decoded)
        if body is None:
            return ""
        etree.strip_elements(body, *_INERT, "img", with_tail=False)
        # Use the checked response URL, not a page-controlled <base>. Bound
        # expansion when many short relative links share a long base path.
        link_budget = 2_000_000
        for anchor in body.iter("a"):
            href = anchor.attrib.pop("href", "").strip()
            if not href or len(href) > 4096 or link_budget <= 0:
                continue
            try:
                absolute = urljoin(final_url, href)
                target = urlsplit(absolute)
                if (target.scheme in ("http", "https") and target.hostname and target.username is None
                        and len(absolute) <= min(link_budget, 4096)):
                    anchor.set("href", absolute)
                    link_budget -= len(absolute)
            except ValueError:
                continue
        # Avoid sparse tables expanding to thousands of empty columns.
        for cell in body.iter("th", "td"):
            cell.attrib.pop("colspan", None)

        try:
            from markitdown.converters import HtmlConverter
        except ImportError:
            for anchor in body.iter("a"):
                if anchor.get("href"):
                    anchor.tail = f" ({anchor.get('href')})" + (anchor.tail or "")
            return "\n".join(part for part in body.itertext() if part.strip()).strip()
        # Calling HtmlConverter directly avoids plugin discovery, format
        # dispatch and a second HTTP request through a different client.
        source = html.tostring(body, encoding="unicode", with_tail=False)
        return HtmlConverter().convert_string(source).markdown
    finally:
        sys.path.remove(local)


def public_address(host: str, port: int) -> str:
    records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for record in records:
        address = ipaddress.ip_address(record[4][0])
        if not address.is_global or address.is_multicast or address.is_reserved:
            raise ValueError("Only public web addresses are allowed")
    return records[0][4][0]


def fetch(url: str, *, resource=False, timeout=25):
    """Only an explicit browser check may use a loopback development server.

    Its caller enforces an exact origin for each request. A redirect must not
    change that decision, so subrequests never follow redirects.
    """
    for _ in range(6):
        target = urlsplit(url)
        if target.scheme not in ("http", "https") or not target.hostname or target.username is not None:
            raise ValueError("Expected a public HTTP or HTTPS URL without credentials")
        cls = http.client.HTTPSConnection if target.scheme == "https" else http.client.HTTPConnection
        connection = cls(target.hostname, target.port or cls.default_port, timeout=timeout)
        if resource and target.hostname in ("localhost", "127.0.0.1", "::1"):
            address = "::1" if target.hostname == "::1" else "127.0.0.1"
        else:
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
                    if resource:
                        raise ValueError("Browser redirects require a separately requested URL")
                    url = urljoin(url, response.getheader("Location") or "")
                    continue
                if not 200 <= response.status < 300:
                    raise ValueError(f"HTTP {response.status}")
                return (response.headers.get_content_type(), response.headers.get_content_charset() or "utf-8",
                        response.read(2_000_001), url)
        finally:
            connection.close()
    raise ValueError("Too many redirects")


def dynamic_text(html: str, static: str) -> tuple[str, str]:
    """Run inline scripts only for likely empty app shells. No browser network."""
    if (len(static.strip()) > 180 or not re.search(r"<script\b", html, re.I)
            or (static.strip() and not re.search(r"loading|javascript|加载中|正在加载", static, re.I)
                and not re.search(r"<[^>]+\bid=[\"'](?:app|root|__next)[\"']", html, re.I))
            or re.search(r"<(?:input|form)\b|captcha|sign in|log in|登录", html, re.I)):
        return static, "static"
    if re.search(r"<script\b(?![^>]*\bsrc\s*=)[^>]*>\s*[^<\s]", html, re.I):
        from browser_check import render_offline
        rendered = render_offline(html)
        if rendered and rendered.strip() != static.strip():
            return rendered, "offline Playwright"
    return static, "static, possibly incomplete. Use browser_check only for a user-requested URL"


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch one public web page and return bounded UTF-8 text as JSON.")
    parser.add_argument("url")
    parser.add_argument("--max-chars", type=int, default=16000)
    parser.add_argument("--max-bytes", type=int)
    parser.add_argument("--offset", type=int, default=0)
    args = parser.parse_args()
    limit = min(max(args.max_chars, 1), 50000)
    content_type, charset, raw, final_url = fetch(args.url)
    decoded = raw[:2_000_000].decode(charset, errors="replace")
    rendering = "static"
    if content_type in {"text/html", "application/xhtml+xml"}:
        text = html_text(decoded, final_url)
        if len(raw) <= 2_000_000:
            text, rendering = dynamic_text(decoded, text)
    elif content_type.startswith("text/") or content_type in {"application/json", "application/xml"}:
        text = decoded
    else:
        raise ValueError(f"unsupported content type {content_type}; download locally and use document_read")
    offset = max(0, args.offset)
    chunk = text[offset:offset + limit]
    if args.max_bytes is not None:
        chunk = chunk.encode("utf-8")[:max(4, args.max_bytes)].decode("utf-8", errors="ignore")
    next_offset = offset + len(chunk) if offset + len(chunk) < len(text) else None
    print(json.dumps({
        "url": final_url, "contentType": content_type, "text": chunk, "rendering": rendering,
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
