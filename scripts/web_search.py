from __future__ import annotations

import argparse
import json
import sys
from html import unescape

from piharness.runtime import ensure_python_dependencies


def main() -> int:
    parser = argparse.ArgumentParser(description="Return DuckDuckGo search results as JSON.")
    parser.add_argument("query")
    parser.add_argument("--max-results", type=int, default=3)
    parser.add_argument("--region", default="wt-wt")
    args = parser.parse_args()

    ensure_python_dependencies()
    from ddgs import DDGS

    count = min(max(args.max_results, 1), 10)
    results = []
    with DDGS(timeout=15) as client:
        for item in client.text(args.query, region=args.region, max_results=count):
            results.append({
                "title": unescape(str(item.get("title", ""))),
                "url": str(item.get("href", "")),
                "snippet": unescape(str(item.get("body", "")))[:500],
                "published": str(item.get("published", "")),
            })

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
