"""Explicitly install the optional, lockfile-pinned code map parser."""
import shutil
import subprocess

from piharness import config, runtime


def main():
    tools = config.LOCAL / "repo-tools"
    tools.mkdir(parents=True, exist_ok=True)
    if config.linked(config.LOCAL) or config.linked(tools):
        raise SystemExit("The optional tools directory must not be linked")
    node, _ = runtime.ensure_node_runtime()
    for name in ("package.json", "package-lock.json"):
        output = tools / name
        if output.exists() or output.is_symlink():
            output.unlink()
        shutil.copyfile(config.ROOT / "tools" / "repo-map" / name, output)
    npm = node.parent / "node_modules" / "npm" / "bin" / "npm-cli.js"
    subprocess.run([node, npm, "ci", "--ignore-scripts", "--no-fund", "--no-audit"],
                   cwd=tools, check=True)


if __name__ == "__main__":
    main()
