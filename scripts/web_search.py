from __future__ import annotations

import argparse
import json
import sys
from html import unescape
from urllib.parse import parse_qs, urlsplit

from piharness.runtime import ensure_python_dependencies


def result_url(value):
    """Keep usable citations only. Never guess a host for opaque redirect paths."""
    try:
        url = unescape(value or "").strip()
        if url.startswith("//"):
            url = "https:" + url
        parts = urlsplit(url)
        if parts.path == "/l/" and parts.hostname in (None, "duckduckgo.com", "www.duckduckgo.com"):
            url = parse_qs(parts.query).get("uddg", [""])[0]
            parts = urlsplit(url)
        if (parts.scheme in ("https", "http") and parts.hostname and not parts.username
                and not parts.password and not any(c.isspace() for c in url)):
            return url
    except (AttributeError, TypeError, ValueError):
        pass
    return ""


def search(client, query, region, count):
    results = []
    seen = set()
    for backend in ("duckduckgo,brave,yahoo", "google,startpage"):
        try:
            items = client.text(query, region=region, max_results=count, backend=backend)
        except Exception:
            if backend == "google,startpage":
                raise RuntimeError("Search providers unavailable. Use local evidence or report the gap.") from None
            continue
        for item in items:
            url = result_url(item.get("href"))
            if not url or url in seen:
                continue
            seen.add(url)
            results.append({
                "title": unescape(str(item.get("title", ""))),
                "url": url,
                "snippet": unescape(str(item.get("body", "")))[:500],
                "published": str(item.get("published", "")),
            })
            if len(results) >= count:
                break
        if results:
            break
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Return DuckDuckGo search results as JSON.")
    parser.add_argument("query")
    parser.add_argument("--max-results", type=int, default=3)
    parser.add_argument("--region", default="wt-wt")
    args = parser.parse_args()

    ensure_python_dependencies()
    from ddgs import DDGS

    count = min(max(args.max_results, 1), 10)
    with DDGS(timeout=6) as client:
        results = search(client, args.query, args.region, count)

    # stdout is a machine protocol. ASCII escapes also make direct invocation safe
    # in legacy GBK PowerShell/cmd consoles; the Pi extension parses them back
    # into normal Unicode strings.
    sys.stdout.write(json.dumps({"query": args.query, "results": results}, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        sys.stderr.write(str(error))
        raise SystemExit(1)
