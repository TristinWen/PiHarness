"""Resolve a single project directory and return a bounded evidence packet."""
import argparse
import json
import os
from pathlib import Path
import re
import sys

from piharness.config import linked
from piharness.project_brief import brief


def select_folder(folder: Path, match: str = "") -> Path:
    if str(folder).startswith(("//", "\\\\")) or not folder.is_absolute():
        raise ValueError("Choose a local absolute directory")
    if not folder.exists() and not match and len(re.findall(r"[^\W_]+", folder.name)) >= 2:
        match, folder = folder.name, folder.parent
    if linked(folder) or not folder.is_dir():
        raise ValueError("Choose a real directory without links")
    folder = folder.resolve(strict=True)
    if not match.strip():
        if folder == folder.parent or folder == Path.home().resolve():
            raise ValueError("Select a specific project folder or supply a child name")
        return folder
    tokens = re.findall(r"[^\W_]+", match.casefold())
    if not tokens or len(tokens) > 16:
        raise ValueError("Provide a few words from the child folder name")
    matches = []
    with os.scandir(folder) as entries:
        for i, entry in enumerate(entries):
            if i >= 5000:
                raise ValueError("Large directory. Supply the exact project path")
            if entry.name.startswith((".", "$", "~")) or not entry.is_dir(follow_symlinks=False):
                continue
            if not all(token in entry.name.casefold() for token in tokens):
                continue
            candidate = Path(entry.path)
            if not linked(candidate) and candidate.resolve().parent == folder:
                if entry.name.casefold() == match.casefold():
                    return candidate
                matches.append(candidate)
    if len(matches) == 1:
        return matches[0]
    names = ", ".join(sorted(p.name for p in matches)[:8])
    raise ValueError(f"{len(matches)} matching directories. Select one specific project. {names}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--match", default="")
    parser.add_argument("--query", default="")
    parser.add_argument("--bytes", type=int, default=12000)
    args = parser.parse_args()
    root = select_folder(args.path, args.match)
    print(json.dumps({"root": str(root), "evidence": brief(root, args.query, args.bytes)}))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc)[:600])
