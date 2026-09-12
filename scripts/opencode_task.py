from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPENCODE = ROOT / ".local" / "opencode" / "opencode.exe"
MODEL = "qwen-local/qwen3.5-9b-heretic-vision"
LOG = ROOT / ".local" / "logs" / "opencode-router.jsonl"


def log_event(event: str, session_id: str, workspace: Path, prompt: str, **extra: object) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "time": time.time(),
        "event": event,
        "sessionId": session_id,
        "workspace": str(workspace),
        "promptChars": len(prompt),
        "promptSha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        **extra,
    }
    with LOG.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


def stop_tree(process: subprocess.Popen[str]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt" and process.pid:
        subprocess.run(
            ["taskkill.exe", "/pid", str(process.pid), "/t", "/f"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        process.kill()


def run_task(prompt: str, workspace: Path, timeout: int, max_output_chars: int) -> str:
    if not OPENCODE.is_file():
        raise RuntimeError("OpenCode is not installed; run start.bat and choose OpenCode Web UI first.")
    config = ROOT / ".local" / "opencode.json"
    if not config.is_file():
        raise RuntimeError("OpenCode config is missing; start OpenCode Web UI once first.")
    env = os.environ.copy()
    env.update({
        "OPENCODE_CONFIG": str(config),
        "OPENCODE_CONFIG_CONTENT": "{}",
        "QWENHARNESS_ISOLATED_TASK": "1",
    })
    process = subprocess.Popen(
        [
            str(OPENCODE), "run", "--pure", "--auto", "--format", "json",
            "--model", MODEL, "--dir", str(workspace), prompt,
        ],
        cwd=workspace,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_tree(process)
        process.communicate()
        raise TimeoutError(f"isolated OpenCode task exceeded {timeout} seconds")
    if process.returncode:
        detail = (stderr or stdout)[-2000:].strip()
        raise RuntimeError(f"isolated OpenCode exited with code {process.returncode}: {detail}")
    answers: list[str] = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if event.get("type") == "text":
            text = event.get("part", {}).get("text", "")
            if text:
                answers.append(text)
    result = "\n".join(answers).strip()
    if not result:
        raise RuntimeError(f"isolated OpenCode returned no text: {stdout[-1000:]}")
    return result[-max_output_chars:]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one isolated OpenCode task.")
    parser.add_argument("prompt", nargs="?", help="Task text; reads stdin when omitted.")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--max-output-chars", type=int, default=8192)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    prompt = args.prompt if args.prompt is not None else sys.stdin.read().strip()
    if not prompt:
        parser.error("a prompt argument or stdin is required")
    workspace = args.workspace.expanduser().resolve()
    if not workspace.is_dir():
        parser.error(f"workspace does not exist: {workspace}")
    session_id = f"isolated-{uuid.uuid4().hex}"
    started = time.monotonic()
    log_event("started", session_id, workspace, prompt)
    try:
        result = run_task(prompt, workspace, args.timeout, args.max_output_chars)
    except Exception as error:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        log_event("failed", session_id, workspace, prompt, elapsedMs=elapsed_ms, error=str(error))
        raise
    elapsed_ms = int((time.monotonic() - started) * 1000)
    log_event("completed", session_id, workspace, prompt, elapsedMs=elapsed_ms, resultChars=len(result))
    if args.json:
        print(json.dumps({"sessionId": session_id, "elapsedMs": elapsed_ms, "result": result}, ensure_ascii=False))
    else:
        print(result)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"OPENCODE TASK FAILED: {error}", file=sys.stderr)
        raise SystemExit(1)
