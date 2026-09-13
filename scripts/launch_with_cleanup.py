#!/usr/bin/env python3
"""Launch the main selector after cleaning old Pi Agent sessions."""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLEANUP_SCRIPT = ROOT / "scripts" / "clean_sessions_auto.py"


def main():
    """Clean old sessions and open the model/run-mode selector."""
    print("=" * 60)
    print("Pi Agent Launch with Session Cleanup")
    print("=" * 60)
    print()
    
    # Run cleanup first
    print("[Step 1] Running session cleanup...")
    result = subprocess.run([sys.executable, str(CLEANUP_SCRIPT)], 
                          capture_output=True, text=True)
    
    if result.returncode != 0:
        print("[WARN] Cleanup encountered issues:")
        print(result.stderr)
        print()
    else:
        print("[OK] Session cleanup completed.")
        print()
    
    # Open the selector after cleanup.
    print("[Step 2] Opening PiHarness launcher...")
    print()
    
    try:
        result = subprocess.run([sys.executable, str(ROOT / "scripts" / "launch.py")], cwd=ROOT)
        raise SystemExit(result.returncode)
    except KeyboardInterrupt:
        print("\n\n[OK] Pi Agent cancelled by user.")
    except Exception as e:
        print(f"\n\n[ERROR] Launch failed: {e}")
    finally:
        print()
        print("=" * 60)
        print("PiHarness launcher ended")
        print("=" * 60)


if __name__ == "__main__":
    main()
