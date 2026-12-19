"""Archive old unpinned sessions before opening the standard launcher."""
import subprocess
import sys

from clean_sessions_auto import SESSION_DIR, manage
from piharness.config import ROOT


def main():
    try:
        manage(SESSION_DIR, 30, "archive")
    except OSError as exc:
        print(f"[WARN] Session archive failed: {exc}", file=sys.stderr)
    return subprocess.call([sys.executable, str(ROOT / "scripts" / "launch.py")], cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
