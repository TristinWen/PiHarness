#!/usr/bin/env python3
"""Keep the newest Pi Agent sessions and remove older sessions."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SESSION_DIR = ROOT / ".local" / "pi-data-bonsai" / "sessions"
# Number of sessions to keep (1 = latest only)
KEEP_COUNT = 1


def main():
    """Keep the newest sessions according to their modification time."""
    sessions = sorted(SESSION_DIR.glob("*.jsonl"), key=lambda item: item.stat().st_mtime, reverse=True)
    
    print("=" * 60)
    print("Pi Agent Session Auto-Cleanup")
    print("=" * 60)
    print(f"Sessions found: {len(sessions)}")
    
    if len(sessions) <= KEEP_COUNT:
        print(f"\nSessions count ({len(sessions)}) <= KEEP_COUNT ({KEEP_COUNT}), no cleanup needed.")
        print("\nCurrent sessions:")
        for s in sessions:
            print(f"  - {s.name}")
        return
    
    sessions_to_delete = sessions[KEEP_COUNT:]
    print(f"\nDeleting {len(sessions_to_delete)} old session(s)...")
    
    for session in sessions_to_delete:
        filename = session.name
        print(f"  [Delete] {filename}")
        session.unlink()
    
    print(f"\n[OK] Cleanup complete!")
    print(f"Kept: {KEEP_COUNT} session(s)")
    print(f"Current count: {len(sessions) - len(sessions_to_delete)}")


if __name__ == "__main__":
    main()
