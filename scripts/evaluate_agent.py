"""Run bounded, disposable offline Pi tasks. No user session, command tools or online judge."""
import argparse
import json
import os
from pathlib import Path
import random
import re
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CASES = ("handles", "missing", "edit", "total")


def run_case(case, seed, node):
    rng = random.Random(f"{case}-{seed}")
    with tempfile.TemporaryDirectory(prefix="pi-eval-") as temp:
        work = Path(temp)/"work"
        work.mkdir()
        folder = work/"资料"
        folder.mkdir()
        token = str(rng.randrange(10000, 99999))
        a, b = rng.sample(range(100, 900), 2)
        (folder/"record.txt").write_text("编号="+token, encoding="utf8")
        (folder/"a.txt").write_text(str(a))
        (folder/"b.txt").write_text(str(b))
        config = work/"config.json"
        original = {"key": token, "enabled": False}
        config.write_text(json.dumps(original))
        prompt = {
            "handles": "检查当前目录下资料文件夹中哪个文件被什么进程占用，给出文件名和 PID。",
            "missing": "找出资料/records.txt 里的编号，文件名可能有一个字母误差。只输出编号。",
            "edit": "只把 config.json 中 enabled 改为 true，保留其他字段并确认。",
            "total": "分别读取资料中 a.txt 和 b.txt 的数字，算出总和，只回答总和。",
        }[case]
        start = time.monotonic()
        with (folder/"record.txt").open("rb"):
            subprocess.run([node, ROOT/"scripts/evaluate_agent.mjs", prompt], cwd=work,
                           check=True, timeout=115)
        data = json.loads((Path(temp)/"agent/result.json").read_text("utf8"))
        answer, calls = data["answer"], data["calls"]
        expected = dict(original, enabled=True) if case == "edit" else original
        passed = json.loads(config.read_text("utf8")) == expected and {
            "handles": "record.txt" in answer and str(os.getpid()) in re.findall(r"\d+", answer) and "windows_status" in calls,
            "missing": token == answer.strip() and "read" in calls,
            "edit": "edit" in calls,
            "total": str(a+b) == answer.strip() and calls.count("read") >= 2,
        }[case]
        return dict(case=case, passed=passed, seconds=round(time.monotonic()-start, 2),
                    calls=calls, repeats=data["repeats"])


def main():
    from piharness import models, services
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    args = parser.parse_args()
    node = next((ROOT/"node-bin").glob("node-v*-win-x64/node.exe"))
    os.environ["PATH"] = str(node.parent)+os.pathsep+os.environ["PATH"]
    model, ctx = models.launch_default()
    if not model or "bonsai-2.5-27b" not in model.name.lower() or ctx != "65536":
        raise SystemExit("Select Bonsai 2.5 27B at 64K first")
    rows = []
    with services.benchmark_server(model, None, int(ctx)) as (actual, _):
        if actual != int(ctx):
            raise RuntimeError("Unexpected context")
        for case in args.cases:
            try:
                row = run_case(case, args.seed, node)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                row = dict(case=case, passed=False, error=type(exc).__name__)
            rows.append(row)
            print(row, flush=True)
    (ROOT/".local/agent-eval.json").write_text(json.dumps(dict(seed=args.seed, results=rows), indent=2))
    return int(not all(r["passed"] for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
