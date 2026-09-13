#!/usr/bin/env python3
"""
Pi Agent Launch Wrapper with Automatic Session Cleanup
每次启动 Pi Agent 时自动清理旧会话
"""

import subprocess
import sys
from pathlib import Path

# Cleanup script path
CLEANUP_SCRIPT = Path("D:/Softwares/QwenHarness/scripts/clean_sessions_auto.py")
PI_CMD = Path("D:/Softwares/QwenHarness/.local/pi/node_modules/.bin/pi.cmd")
ROOT = Path("D:/Softwares/QwenHarness")


def main():
    """Launch Pi Agent with automatic session cleanup"""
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
    
    # Launch Pi Agent
    print("[Step 2] Launching Pi Agent...")
    print()
    
    try:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "launch_pi.py")])
    except KeyboardInterrupt:
        print("\n\n[OK] Pi Agent cancelled by user.")
    except Exception as e:
        print(f"\n\n[ERROR] Launch failed: {e}")
    finally:
        print()
        print("=" * 60)
        print("Pi Agent session ended")
        print("=" * 60)


if __name__ == "__main__":
    main()
