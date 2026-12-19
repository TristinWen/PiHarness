"""PiHarness local library command line and Pi JSON transport."""
import argparse
import json
import os
from pathlib import Path
import sys

from piharness.knowledge import Library, folder_files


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
            return library.search(args.query, args.limit)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=True))
    except Exception as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True), file=sys.stderr)
        sys.exit(1)
