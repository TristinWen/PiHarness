"""Preview or archive old Pi sessions. No session files are deleted."""
import argparse
from pathlib import Path
import time

ROOT = Path(__file__).resolve().parent.parent
SESSION_DIR = ROOT / ".local" / "pi-data-bonsai" / "sessions"


def manage(folder: Path, days: int, action: str) -> None:
    archive = folder.with_name("session-archive")
    source, target = (archive, folder) if action == "restore" else (folder, archive)
    cutoff = time.time() - days * 86400
    count = size = 0
    for session in source.rglob("*.jsonl"):
        relative = session.relative_to(source)
        destination = target / relative
        if (session.is_symlink() or not session.is_file()
                or not session.resolve().is_relative_to(source.resolve())
                or not destination.resolve().is_relative_to(target.resolve())):
            continue
        info = session.stat()
        if action != "restore" and (info.st_mtime >= cutoff or session.with_suffix(".pin").exists()):
            continue
        if destination.exists():
            print(f"Skipped existing destination: {relative}")
            continue
        print(f"{action}: {relative}")
        if action != "preview":
            destination.parent.mkdir(parents=True, exist_ok=True)
            session.rename(destination)
        count += 1
        size += info.st_size
    print(f"{action}: {count} session(s), {size} bytes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=30)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--archive", action="store_true")
    group.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be positive")
    manage(SESSION_DIR, args.days, "archive" if args.archive else "restore" if args.restore else "preview")


if __name__ == "__main__":
    main()
