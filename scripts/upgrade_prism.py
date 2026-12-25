"""Install the tested Windows CUDA 12.4 archive, keeping the previous runtime."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from piharness.config import LOCAL, PRISM_LLAMA_DIR


SHA256 = "bd5b26ab25ad47888dd800eaebd415771f527b56e6f9b884815d6e14ffb94d6a"


def upgrade(archive: Path):
    backup = LOCAL / "prism-before-b12397"
    if backup.exists():
        raise FileExistsError(f"Existing backup left intact: {backup}")
    LOCAL.mkdir(exist_ok=True)
    with archive.open("rb") as source, tempfile.TemporaryDirectory(dir=LOCAL) as tmp:
        if hashlib.file_digest(source, "sha256").hexdigest() != SHA256:
            raise ValueError("Expected the PrismML b12397 Windows CUDA 12.4 x64 ZIP")
        stage = Path(tmp) / "runtime"
        with zipfile.ZipFile(source) as package:
            package.extractall(stage)
        for dll in ("cublas64_12.dll", "cublasLt64_12.dll", "cudart64_12.dll"):
            shutil.copy2(PRISM_LLAMA_DIR / dll, stage / dll)
        for name in ("llama-server.exe", "llama-cli.exe"):
            subprocess.run([str(stage / name), "--version"], cwd=stage, check=True, timeout=20)
        PRISM_LLAMA_DIR.rename(backup)
        try:
            stage.rename(PRISM_LLAMA_DIR)
        except BaseException:
            backup.rename(PRISM_LLAMA_DIR)
            raise
    print(f"Installed PrismML b12397. Previous runtime: {backup}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: py -3.11 scripts/upgrade_prism.py PATH_TO_ZIP")
    upgrade(Path(sys.argv[1]))
