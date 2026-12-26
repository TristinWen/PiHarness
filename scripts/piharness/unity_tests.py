"""Run trusted Unity projects' existing EditMode tests and summarize NUnit XML."""
from __future__ import annotations

from collections import Counter
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from . import config, lifecycle, unity

TIMEOUT = 300
MAX_XML = 16 * 1024 * 1024


def _log_errors(log: Path) -> str:
    if not log.is_file() or config.linked(log):
        return ""
    with log.open("rb") as stream:
        stream.seek(max(0, log.stat().st_size - 131072))
        lines = stream.read(131072).decode("utf-8", "replace").splitlines()
    pattern = re.compile(r"error CS\d+|compilation failed|aborting batchmode|no valid unity editor license"
                         r"|project is open|another Unity instance|test runner failed", re.I)
    return "".join("\n" + line[:320] for line in [s for s in lines if pattern.search(s)][:4])


def _failure(node: ET.Element) -> str:
    name = node.get("fullname") or node.get("name") or "Test run"
    message = node.findtext(".//failure/message") or node.findtext(".//reason/message") or "No details"
    trace = node.findtext(".//failure/stack-trace") or ""
    location = next((line.strip() for line in trace.splitlines() if ".cs:" in line), "")
    return f"{name[:160]} — {' '.join(message.split())[:320]} {location[:200]}".rstrip()


def _report(results: Path, log: Path, code: int) -> str:
    try:
        if not results.is_file() or config.linked(results):
            raise ValueError("no test result XML. Check Unity Test Framework and editor access")
        with results.open("rb") as stream:
            data = stream.read(MAX_XML + 1)
        if len(data) > MAX_XML or b"<!DOCTYPE" in data or b"\0" in data:
            raise ValueError("oversized or unsupported test XML")
        suite = ET.fromstring(data)
        if suite.tag != "test-run":
            raise ValueError("expected NUnit test-run XML")
    except (ET.ParseError, ValueError, LookupError) as exc:
        return f"Unity EditMode ERROR (exit {code}) {exc}" + _log_errors(log)

    cases = list(suite.iter("test-case"))
    counts = Counter(case.get("result") for case in cases)
    failed = [case for case in cases if case.get("result") == "Failed"]
    passed, skipped = counts["Passed"], counts["Skipped"]
    result = suite.get("result", "")
    summary = (f"{len(cases)} tests, {passed} passed, {len(failed)} failed, "
               f"{skipped} skipped, {counts['Inconclusive']} inconclusive")
    if failed or result.startswith("Failed") or suite.get("failed", "0") != "0":
        details = "\n".join(_failure(case) for case in failed[:3] or [suite])
        return f"Unity EditMode FAIL ({summary})\n{details}"
    if code:
        return f"Unity EditMode ERROR (exit {code}, {summary})" + _log_errors(log)
    if suite.get("total", str(len(cases))) != str(len(cases)):
        return f"Unity EditMode INCOMPLETE ({summary}) XML total does not match cases"
    if not cases:
        return "Unity EditMode NO TESTS. Check EditMode test assemblies and discovery."
    if skipped == len(cases):
        return f"Unity EditMode SKIPPED ({summary})"
    if passed != len(cases) or result not in ("", "Passed"):
        return f"Unity EditMode INCOMPLETE ({summary})"
    return f"Unity EditMode PASS ({summary})"


def run(root: Path) -> str:
    """Only call after explicit opt-in. Unity loads project code, including editor scripts."""
    root = root.resolve(strict=True)
    key = hashlib.sha256(os.path.normcase(str(root)).encode()).hexdigest()[:20]
    folder = config.LOCAL / "unity-tests" / key
    busy = "Unity EditMode BUSY. Close this project in Unity or wait for the current run to finish."
    with ExitStack() as stack:
        # Serialize launches before Unity creates its own lock. Never remove Unity's lock.
        try:
            stack.enter_context(lifecycle.transition(folder))
        except (BlockingIOError, RuntimeError):
            return busy
        if (root / "Temp/UnityLockfile").exists():
            return busy
        # A Windows editor subprocess can briefly hold the log after exit.
        # Only retry our known scratch files, under the per-project lock.
        for old in folder.glob("run-*"):
            try:
                if config.linked(old) or not old.is_dir():
                    continue
                for filename in ("editor.log", "results.xml"):
                    (old / filename).unlink(missing_ok=True)
                old.rmdir()
            except OSError:
                pass
        with tempfile.TemporaryDirectory(dir=folder, prefix="run-", ignore_cleanup_errors=True) as temp:
            results, log = Path(temp) / "results.xml", Path(temp) / "editor.log"
            # -quit can close the editor before the asynchronous test runner finishes.
            cmd = [unity.editor(root), "-batchmode", "-nographics", "-projectPath", root,
                   "-runTests", "-testPlatform", "EditMode", "-testResults", results, "-logFile", log]
            try:
                proc = subprocess.run(cmd, cwd=temp, timeout=TIMEOUT, creationflags=config.CREATE_NO_WINDOW,
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except subprocess.TimeoutExpired:
                # run() kills and waits only for the process it created.
                return f"Unity EditMode TIMEOUT after {TIMEOUT}s. Results not verified."
            return _report(results, log, proc.returncode)[:2500]
