"""PiHarness local library command line and Pi JSON transport."""
import argparse
import json
import os
from pathlib import Path
import sys

from piharness.knowledge import Library, excerpts, folder_files


def search_excerpts(query, hits, budget):
    """Center small Pi results on query terms before the extension fits the final citations."""
    for hit in hits:
        text = hit["text"]
        size = len(text.encode("utf-8"))
        # Allow for the path, result number and page/line label. Estimate the width
        # from this passage so Chinese and ASCII get comparable byte allowances.
        allowance = max(96, budget // len(hits) - len(hit["path"].encode("utf-8")) - 24)
        if size <= allowance:
            yield hit
        else:
            yield from excerpts(query, [hit], width=max(1, len(text) * allowance // size))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", default=os.getenv("PIHARNESS_LIBRARY", "default"))
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("add").add_argument("paths", nargs="+", type=Path)
    commands.add_parser("folder").add_argument("path", type=Path)
    commands.add_parser("list")
    commands.add_parser("duplicates")
    commands.add_parser("refresh").add_argument("--verify", action="store_true")
    commands.add_parser("remove").add_argument("id", type=int)
    find = commands.add_parser("search")
    find.add_argument("query")
    find.add_argument("--limit", type=int, default=5)
    find.add_argument("--excerpt-bytes", type=int, help="Target total excerpt size for Pi, including citations")
    args = parser.parse_args()
    library = Library(name=args.library)
    match args.action:
        case "add":
            return [dict(path=str(path), **library.add(path)) for path in args.paths]
        case "folder":
            return library.import_files(folder_files(args.path))
        case "list":
            return library.documents()
        case "refresh":
            return library.refresh(verify=args.verify)
        case "duplicates":
            return library.duplicates()
        case "remove":
            return {"removed": library.remove(args.id)}
        case "search":
            hits = library.search(args.query, args.limit)
            if args.excerpt_bytes is not None:
                return list(search_excerpts(args.query, hits, args.excerpt_bytes))
            return hits


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=True))
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True), file=sys.stderr)
        sys.exit(1)
