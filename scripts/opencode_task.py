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
SESSION_TITLE_PREFIX = "[QwenHarness isolated]"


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


def session_id_from_events(stdout: str) -> str | None:
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        session_id = event.get("sessionID")
        if isinstance(session_id, str) and session_id.startswith("ses_"):
            return session_id
    return None


def delete_session(session_id: str, workspace: Path, env: dict[str, str]) -> None:
    last_error = ""
    for attempt in range(3):
        try:
            result = subprocess.run(
                [str(OPENCODE), "session", "delete", session_id],
                cwd=workspace,
                env=env,
                text=True,
                encoding="utf-8",
                errors="replace",
                capture_output=True,
                timeout=30,
                check=False,
            )
            if result.returncode == 0:
                return
            last_error = (result.stderr or result.stdout).strip()
        except (OSError, subprocess.SubprocessError) as error:
            last_error = str(error)
        time.sleep(attempt + 1)
    raise RuntimeError(f"failed to delete temporary OpenCode session {session_id}: {last_error}")


def cleanup_stale_sessions(workspace: Path, env: dict[str, str]) -> int:
    result = subprocess.run(
        [str(OPENCODE), "session", "list", "--format", "json", "--max-count", "200"],
        cwd=workspace, env=env, text=True, encoding="utf-8", errors="replace",
        capture_output=True, timeout=30, check=False,
    )
    if result.returncode or not result.stdout.strip():
        return 0
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return 0
    sessions = payload.get("data", []) if isinstance(payload, dict) else payload
    deleted = 0
    for session in sessions if isinstance(sessions, list) else []:
        if not isinstance(session, dict) or not str(session.get("title", "")).startswith(SESSION_TITLE_PREFIX):
            continue
        session_id = session.get("id")
        if isinstance(session_id, str):
            delete_session(session_id, workspace, env)
            deleted += 1
    return deleted


def run_task(prompt: str, workspace: Path, timeout: int, max_output_chars: int) -> tuple[str, str]:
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
    cleanup_stale_sessions(workspace, env)
    temporary_title = f"{SESSION_TITLE_PREFIX} {uuid.uuid4().hex[:12]}"
    process = subprocess.Popen(
        [
            str(OPENCODE), "run", "--pure", "--auto", "--format", "json",
            "--model", MODEL, "--dir", str(workspace), "--title", temporary_title, prompt,
        ],
        cwd=workspace,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    stdout = ""
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop_tree(process)
        stdout, stderr = process.communicate()
        actual_session_id = session_id_from_events(stdout)
        if actual_session_id:
            delete_session(actual_session_id, workspace, env)
        raise TimeoutError(f"isolated OpenCode task exceeded {timeout} seconds")
    actual_session_id = session_id_from_events(stdout)
    if process.returncode:
        if actual_session_id:
            delete_session(actual_session_id, workspace, env)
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
        if actual_session_id:
            delete_session(actual_session_id, workspace, env)
        raise RuntimeError(f"isolated OpenCode returned no text: {stdout[-1000:]}")
    if not actual_session_id:
        raise RuntimeError("isolated OpenCode output did not include a session ID; refusing to leave an unknown session")
    delete_session(actual_session_id, workspace, env)
    return result[-max_output_chars:], actual_session_id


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
        result, deleted_session_id = run_task(prompt, workspace, args.timeout, args.max_output_chars)
    except Exception as error:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        log_event("failed", session_id, workspace, prompt, elapsedMs=elapsed_ms, error=str(error))
        raise
    elapsed_ms = int((time.monotonic() - started) * 1000)
    log_event(
        "completed", session_id, workspace, prompt, elapsedMs=elapsed_ms,
        resultChars=len(result), deletedOpenCodeSession=deleted_session_id,
    )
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
