"""Windows user-scoped credentials for Pi's native OpenAI provider."""
import base64
import os
from pathlib import Path
import subprocess

from . import config

MODEL = "gpt-5.4-mini"
INIT = "$ErrorActionPreference='Stop'; [void][Reflection.Assembly]::LoadWithPartialName('System.Security'); "


def location():
    return Path(os.environ["LOCALAPPDATA"]) / "PiHarness" / "openai.dpapi"


def powershell():
    return str(Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe")


def save(key):
    if not key.startswith("sk-") or not key.isascii() or not key.isprintable() or " " in key or len(key) <= 3:
        raise ValueError("请输入有效的 OpenAI API Key")
    # Pass the secret through stdin only.
    result = subprocess.run(
        [powershell(), "-NoProfile", "-NonInteractive", "-Command",
         INIT + "$b=[Text.Encoding]::ASCII.GetBytes([Console]::In.ReadToEnd()); "
         "[Convert]::ToBase64String([Security.Cryptography.ProtectedData]::Protect($b,$null,'CurrentUser'))"],
        input=key.encode(), capture_output=True, creationflags=config.CREATE_NO_WINDOW, timeout=10)
    if result.returncode or not result.stdout.strip():
        raise OSError("无法加密 API Key")
    config.atomic_write(location(), result.stdout.strip())


def credential():
    script = (
        INIT + "$file=[IO.Path]::Combine($env:LOCALAPPDATA,'PiHarness/openai.dpapi'); "
        "$b=[Convert]::FromBase64String([IO.File]::ReadAllText($file)); "
        "[Text.Encoding]::ASCII.GetString([Security.Cryptography.ProtectedData]::Unprotect($b,$null,'CurrentUser'))"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    return {"type": "api_key", "key": f'!"{powershell()}" -NoProfile -NonInteractive -EncodedCommand {encoded}'}
