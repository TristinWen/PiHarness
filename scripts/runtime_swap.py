"""Activate a staged Pi package, retaining the last installation for rollback."""
import argparse
from pathlib import Path
import uuid

from piharness import config
from launch_pi_web import pin_pi_web_workspace


def activate(root: Path, name: str, candidate: Path) -> None:
    root = root.resolve(strict=True)
    if name not in ("pi", "pi-web", "agent-tools"):
        raise ValueError("Unknown runtime")
    current = root / name
    candidate = candidate.absolute()
    if candidate.parent != root or candidate.resolve(strict=True) != candidate or current.resolve() != current:
        raise ValueError("Runtime directories must be direct local children")
    if not candidate.name.startswith((name + ".stage-", name + ".backup-")):
        raise ValueError("Expected a staged install or backup")
    entries = (["pi-shell-jobs/src/index.ts", "pi-file-diff/src/index.ts", "diff/package.json"]
               if name == "agent-tools" else [f".bin/{name}.cmd"])
    for entry in entries:
        if not (candidate / "node_modules" / entry).is_file():
            raise RuntimeError(f"Missing runtime entry: {entry}")
    if name == "pi-web":
        pin_pi_web_workspace(candidate)
    backup = root / (name + ".backup-" + uuid.uuid4().hex)
    if current.exists():
        current.rename(backup)
    try:
        candidate.rename(current)
    except BaseException:
        if backup.exists() and not current.exists():
            backup.rename(current)
        raise
    if backup.exists():
        print("Previous runtime saved at", backup)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", choices=["pi", "pi-web", "agent-tools"])
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    activate(config.LOCAL, args.name, args.candidate)
