from __future__ import annotations

import argparse
import hashlib
import json
import os
import queue
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DSH = ROOT / ".local" / "harness" / "node_modules" / ".bin" / "dsh.cmd"
SDK_HOME = ROOT / ".local" / "sdk-home"
DEFAULT_MODEL = "qwen3.5-9b-heretic-vision"
DEFAULT_PROVIDER = "deepseek-official"
ROUTER_LOG = ROOT / ".local" / "logs" / "sdk-router.jsonl"


def log_event(event: str, session_id: str, workspace: Path, prompt: str, **extra: Any) -> None:
    ROUTER_LOG.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "time": time.time(),
        "event": event,
        "sessionId": session_id,
        "workspace": str(workspace),
        "promptChars": len(prompt),
        "promptSha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        **extra,
    }
    with ROUTER_LOG.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")


class SdkRuntime:
    def __init__(self, workspace: Path, timeout: int) -> None:
        if not DSH.is_file():
            raise RuntimeError("Harness is not installed; run restore.py first.")
        env = os.environ.copy()
        env.update({
            "DSH_HOME": str(SDK_HOME),
            "DEEPSEEK_API_KEY": "local-only",
            "DEEPSEEK_BASE_URL": env.get("LOCAL_LLM_BASE_URL", "http://127.0.0.1:18080/v1"),
            "DSH_CONTEXT_WINDOW": "24576",
            "DSH_SYSTEM_PROMPT": (
                "You are a concise isolated task worker. Complete only the supplied task, "
                "never reveal reasoning, keep tool output small, verify once, and return only "
                "the result needed by the parent agent."
            ),
        })
        self.timeout = timeout
        self.process = subprocess.Popen(
            [str(DSH), "--profile", "sdk-minimal"],
            cwd=workspace,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self.messages: queue.Queue[dict[str, Any]] = queue.Queue()
        threading.Thread(target=self._read_stdout, daemon=True).start()

    def _read_stdout(self) -> None:
        assert self.process.stdout
        for line in self.process.stdout:
            try:
                self.messages.put(json.loads(line))
            except json.JSONDecodeError:
                continue

    def send(self, message: dict[str, Any]) -> None:
        if not self.process.stdin:
            raise RuntimeError("SDK runtime stdin is unavailable.")
        self.process.stdin.write(json.dumps(message, separators=(",", ":")) + "\n")
        self.process.stdin.flush()

    def receive(self, deadline: float) -> dict[str, Any]:
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                error = self.process.stderr.read() if self.process.stderr else ""
                raise RuntimeError(f"SDK runtime exited early: {error[-2000:]}")
            try:
                return self.messages.get(timeout=min(1.0, max(0.01, deadline - time.monotonic())))
            except queue.Empty:
                pass
        raise TimeoutError(f"SDK task exceeded {self.timeout} seconds.")

    def request(self, request_id: int, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        message: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        self.send(message)
        deadline = time.monotonic() + self.timeout
        while True:
            response = self.receive(deadline)
            if response.get("id") == request_id:
                if "error" in response:
                    raise RuntimeError(f"SDK {method} failed: {response['error']}")
                return response.get("result", {})

    def close(self) -> None:
        if self.process.poll() is not None:
            return
        try:
            self.request(99, "shutdown")
            self.process.wait(timeout=15)
        except Exception:
            self.process.terminate()


def assistant_text(event: dict[str, Any]) -> str:
    if event.get("type") != "assistant/message":
        return ""
    blocks = event.get("data", {}).get("message", {}).get("content", [])
    return "".join(block.get("text", "") for block in blocks if block.get("type") == "text").strip()


def run_task(prompt: str, workspace: Path, session_id: str, timeout: int, max_tokens: int) -> str:
    runtime = SdkRuntime(workspace, timeout)
    try:
        runtime.request(1, "initialize", {
            "cwd": str(workspace),
            "provider": DEFAULT_PROVIDER,
            "model": DEFAULT_MODEL,
            "maxTokens": max_tokens,
        })
        runtime.send({
            "jsonrpc": "2.0",
            "id": 2,
            "method": "session/prompt",
            "params": {"sessionId": session_id, "contentBlocks": [{"type": "text", "text": prompt}]},
        })
        deadline = time.monotonic() + timeout
        running = False
        answers: list[str] = []
        while True:
            message = runtime.receive(deadline)
            if message.get("method") == "session.event":
                params = message.get("params", {})
                if params.get("sessionId") == session_id:
                    text = assistant_text(params.get("event", {}))
                    if text:
                        answers.append(text)
            elif message.get("method") == "session.status":
                params = message.get("params", {})
                if params.get("sessionId") != session_id:
                    continue
                running = running or params.get("status") == "running"
                if running and params.get("status") == "idle":
                    break
        if not answers:
            raise RuntimeError("SDK task completed without an assistant result.")
        return answers[-1]
    finally:
        runtime.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an isolated one-shot task through DSH sdk-minimal.")
    parser.add_argument("prompt", nargs="?", help="Task text; reads stdin when omitted.")
    parser.add_argument("--workspace", type=Path, default=Path(os.getenv("DSH_CWD", os.getcwd())))
    parser.add_argument("--session-id", default=None, help="Reuse deliberately; omitted creates a fresh session.")
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--json", action="store_true", help="Emit a machine-readable result envelope.")
    args = parser.parse_args()
    prompt = args.prompt if args.prompt is not None else sys.stdin.read().strip()
    if not prompt:
        parser.error("a prompt argument or stdin is required")
    workspace = args.workspace.expanduser().resolve()
    if not workspace.is_dir():
        parser.error(f"workspace does not exist: {workspace}")
    session_id = args.session_id or f"isolated-{uuid.uuid4().hex}"
    started = time.monotonic()
    log_event("started", session_id, workspace, prompt)
    try:
        result = run_task(prompt, workspace, session_id, args.timeout, args.max_tokens)
    except Exception as error:
        log_event("failed", session_id, workspace, prompt, error=str(error), elapsedMs=int((time.monotonic() - started) * 1000))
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
        print(f"SDK TASK FAILED: {error}", file=sys.stderr)
        raise SystemExit(1)
