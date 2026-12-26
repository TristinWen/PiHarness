"""Pi extension bridge. Arguments are passed without a shell."""
import argparse
from pathlib import Path
import subprocess
import sys

from piharness import unity


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "test", "index"])
    parser.add_argument("workspace", type=Path)
    parser.add_argument("value", nargs="?", default="")
    args = parser.parse_args()
    root = unity.project(args.workspace)
    if args.action == "index":
        from piharness import unity_index
        print(unity_index.search(root, args.value))
    elif args.action == "test":
        from piharness import unity_tests
        print(unity_tests.run(root))
    elif args.action == "check":
        print(unity.check(root, args.workspace / args.value if args.value else None))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Unity check unavailable: {str(exc)[:500]}")
