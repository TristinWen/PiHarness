"""Build the Windows launcher ZIP from a committed Git tree, never from local runtime state."""
import argparse
from datetime import datetime, timezone
import hashlib
import io
from pathlib import Path, PurePosixPath
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = {
    "README.md", "README.en.md", "ARCHITECTURE.md", "QUICKSTART.txt", "QUICKSTART.en.txt",
    "control_center.bat", "start.bat", "stop.bat",
    "install_pi.bat", "install_pi_web.bat", "diagnose.bat", "deploy.cmd", "restore.py",
}
SCREENSHOTS = {
    f"docs/screenshots/{locale}/{page}.png"
    for locale in ("zh", "en")
    for page in ("launch", "knowledge", "services", "benchmarks")
}
OPTIONAL = {"CHANGELOG.md", "CONTRIBUTING.md", "requirements-optional.txt", "docs/agent-evaluation.md"}
OPTIONAL.update({"tools/repo-map/compress.mjs", "pi-skills/browser-check/runtime/render.mjs",
                 "docs/browser-check.md", "docs/semantic-check.md", "docs/checkpoint.md"})
for folder in ("tools/repo-map", "tools/agent-tools", "pi-skills/browser-check/runtime"):
    OPTIONAL.update(f"{folder}/{name}" for name in ("package.json", "package-lock.json"))
SUFFIXES = {"scripts": {".py", ".ps1", ".bat"}, "pi-extensions": {".ts"}, "pi-skills": {".md"}}


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def included(name):
    path = PurePosixPath(name)
    return name in FILES or name in OPTIONAL or name in SCREENSHOTS or path.suffix in SUFFIXES.get(path.parts[0], set())


def build(version: str, ref: str, destination: Path) -> Path:
    if not re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.]+)?", version):
        raise ValueError("Use a tag such as v0.1.0")
    commit = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
    epoch = int(git("show", "-s", "--format=%ct", commit))
    stamp = datetime.fromtimestamp(epoch, timezone.utc).timetuple()[:6]
    source = io.BytesIO(git("archive", "--format=zip", commit))
    directory = f"PiHarness-{version}-windows-x64"
    destination.mkdir(parents=True, exist_ok=True)
    archive = destination / (directory + ".zip")
    output = io.BytesIO()
    with zipfile.ZipFile(source) as tree, zipfile.ZipFile(output, "w") as package:
        files = {name for name in tree.namelist() if not name.endswith("/") and included(name)}
        required = FILES | {
            "scripts/launch.py", "scripts/control_center.py", "scripts/piharness/desktop.py",
            "scripts/piharness/knowledge.py", "pi-extensions/piharness-tools.ts",
        }
        if "scripts/piharness/i18n.py" in files:
            required.update(SCREENSHOTS)
        else:
            # Older release tags predate the bilingual desktop and guides.
            required.difference_update({"README.en.md", "QUICKSTART.en.txt"})
        if missing := required - files:
            raise ValueError(f"Incomplete source tree: {sorted(missing)}")

        def write(name, content):
            entry = zipfile.ZipInfo(f"{directory}/{name}", stamp)
            entry.create_system = 0
            entry.external_attr = 0x10 if name.endswith("/") else 0x20
            package.writestr(entry, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)

        for name in sorted(files):
            info = tree.getinfo(name)
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError(f"Refusing symlink: {name}")
            data = tree.read(name)
            if name.endswith((".bat", ".cmd", ".ps1", ".txt")):
                data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
            write(name, data)
        for folder in ("llama-prism/", "models/source/", "workspace/"):
            write(folder, b"")
        write("VERSION.txt", f"{version}\r\n{commit}\r\n".encode())
    data = output.getvalue()
    with zipfile.ZipFile(io.BytesIO(data)) as package:
        if broken := package.testzip():
            raise ValueError(f"Bad ZIP member: {broken}")
    if archive.exists() and archive.read_bytes() != data:
        raise FileExistsError(f"Refusing to replace a different release: {archive}")
    archive.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    archive.with_suffix(".zip.sha256").write_bytes(f"{digest}  {archive.name}\n".encode())
    print(commit, digest, archive)
    return archive


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    build(args.version, args.ref, args.output)
