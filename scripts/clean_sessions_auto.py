#!/usr/bin/env python3
"""
Pi Agent Session Auto-Cleanup Script
保留最新的 N 个会话，自动清理旧会话
保留最新 1 个会话，删除旧会话
"""

import glob
import os
import sys
from pathlib import Path

# Session directory path
SESSION_DIR = Path(r"D:/Softwares/QwenHarness/.local/pi-data/sessions")
SESSIONS_PATTERN = str(SESSION_DIR / "*.jsonl")
# Number of sessions to keep (1 = latest only)
KEEP_COUNT = 1


def main():
    """自动清理旧会话"""
    sessions = sorted(glob.glob(SESSIONS_PATTERN))
    
    print("=" * 60)
    print("Pi Agent Session Auto-Cleanup")
    print("=" * 60)
    print(f"Sessions found: {len(sessions)}")
    
    if len(sessions) <= KEEP_COUNT:
        print(f"\nSessions count ({len(sessions)}) <= KEEP_COUNT ({KEEP_COUNT}), no cleanup needed.")
        print("\nCurrent sessions:")
        for s in sessions:
            print(f"  - {os.path.basename(s)}")
        return
    
    sessions_to_delete = sessions[KEEP_COUNT:]
    print(f"\nDeleting {len(sessions_to_delete)} old session(s)...")
    
    for session in sessions_to_delete:
        filename = os.path.basename(session)
        print(f"  [Delete] {filename}")
        os.remove(session)
    
    print(f"\n[OK] Cleanup complete!")
    print(f"Kept: {KEEP_COUNT} session(s)")
    print(f"Current count: {len(sessions) - len(sessions_to_delete)}")


if __name__ == "__main__":
    main()
