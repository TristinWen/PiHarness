import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import repo_map


class RepoMapTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "示例 project"
        self.root.mkdir()

    def put(self, name, text="pass"):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf8")
        return file

    def test_no_install_no_content_without_optional_parser(self):
        self.put("src/target.py", "MUST_NOT_READ")
        self.put("node_modules/lib/index.js")
        self.put("secrets.ts")
        self.put("repomix.config.ts")
        os.link(self.put("../external.py"), self.root / "aliased.py")
        with patch.object(repo_map, "_parser", return_value=None), \
                patch.object(repo_map, "_snapshots", side_effect=AssertionError), \
                patch.object(repo_map, "_compress", side_effect=AssertionError):
            result = repo_map.repo_map(self.root)
        self.assertEqual(result["engine"], "paths")
        self.assertEqual(result["sourceFiles"], [])
        self.assertIn("partial scan: True", result["evidence"])
        self.assertIn("src/target.py", result["evidence"])
        for hidden in ("MUST_NOT_READ", "index.js", "secrets.ts", "repomix.config.ts", "aliased.py"):
            self.assertNotIn(hidden, result["evidence"])

    @unittest.skipUnless(shutil.which("git"), "Git required")
    def test_git_excludes_are_checked_before_opening_source(self):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        subprocess.run(["git", "init", "-q"], cwd=self.root, env=env, check=True)
        self.put(".gitignore", "src/*.ts\n!src/public.ts\n")
        self.put("src/private.ts")
        self.put("src/public.ts")
        with patch.object(repo_map, "_parser", return_value="node"), \
                patch.object(repo_map, "_compress", return_value={"src/public.ts": ""}) as compress:
            output = repo_map.repo_map(self.root)
        self.assertEqual([f["path"] for f in compress.call_args.args[1]], ["src/public.ts"])
        self.assertNotIn("private.ts", output["evidence"])
        self.assertIn("src/public.ts", output["evidence"])

    def test_input_output_and_failure_limits(self):
        for index in range(68):
            self.put(f"模块{index}.py", "x" * 32000)
        self.put("a.py", "x" * (repo_map.FILE_LIMIT + 1))
        self.put("b.ts", "const password = 'must not send'")
        self.put("c.ts", "nul\0content")
        os.link(self.put("../other.py"), self.root / "d.py")
        with patch.object(repo_map, "_parser", return_value="node"), \
                patch.object(repo_map, "_compress", side_effect=subprocess.TimeoutExpired("node", 12)) as run:
            result = repo_map.repo_map(self.root, max_bytes=499)
        sample = run.call_args.args[1]
        self.assertTrue(sample)
        self.assertLessEqual(len(sample), repo_map.SAMPLE_LIMIT)
        self.assertLessEqual(sum(len(f["content"].encode()) for f in sample), repo_map.READ_LIMIT)
        self.assertTrue(all(f["path"].startswith("模块") for f in sample))
        self.assertLessEqual(len(result["evidence"].encode()), 499)
        self.assertEqual(result["engine"], "paths")
        self.assertEqual(result["sourceFiles"], [])
        for hidden in ("must not send", "a.py", "b.ts", "c.ts", "d.py"):
            self.assertNotIn(hidden, result["evidence"])

    def test_only_small_complete_checked_inventory_can_end_a_review(self):
        app = self.put("app.py", "class App: pass")
        extra = self.put("report.ts", "export function show() {}")
        parsed = {"app.py": "class App", "report.ts": ""}
        with patch.object(repo_map, "_parser", return_value="node"), \
                patch.object(repo_map, "_compress", return_value=parsed):
            result = repo_map.repo_map(self.root)
            self.assertCountEqual(result["sourceFiles"], [str(app), str(extra)])
            self.assertEqual(repo_map.repo_map(self.root, max_bytes=64)["sourceFiles"], [])
            self.put("sensitive.py", "password = 'must not send'")
            self.put("denied.ts")
            result = repo_map.repo_map(self.root)
        self.assertEqual(result["sourceFiles"], [])
        self.assertIn("app.py", result["evidence"])
        self.assertIn("report.ts", result["evidence"])
        for hidden in ("sensitive.py", "denied.ts", "must not send"):
            self.assertNotIn(hidden, result["evidence"])

    def test_query_prioritizes_symbol_and_keeps_context_bounded(self):
        self.put("a.py")
        self.put("z.py")
        parsed = {"a.py": "class Root", "z.py": "# notes\nclass Team\ndef lookup(key)\n" + "略" * 1000}
        with patch.object(repo_map, "_parser", return_value="node"), \
                patch.object(repo_map, "_compress", return_value=parsed):
            text = repo_map.repo_map(self.root, "lookup", max_bytes=650)["evidence"]
        self.assertLess(text.index("z.py"), text.index("a.py"))
        self.assertIn("z.py\n  def lookup(key)", text)
        self.assertLessEqual(len(text.encode()), 650)

    @unittest.skipUnless(repo_map._parser(), "Install optional Repomix to run real compression")
    def test_real_repomix_uses_only_stdin_and_scans_for_secrets(self):
        marker = self.root / "executed"
        self.put("repomix.config.js", f"require('fs').writeFileSync({marker.as_posix()!r}, 'yes')")
        self.put("foo.py", "class Engine:\n    def start(self):\n        return 12345\n")
        self.put("src/action.ts", "export function buy() {\n return 'RAW_BODY';\n}\n")
        self.put("Shop.cs", "public class Shop {\n public void Pay() { }\n}\n")
        webhook = "/".join(("https://hooks.slack.com/services", "T" + "0" * 8, "B" + "0" * 8, "X" * 24))
        self.put("blocked.py", f"class NeverExpose:\n    pass\nurl = {webhook!r}")
        before = set(self.root.rglob("*"))
        with patch.dict(os.environ, {"NODE_OPTIONS": "--require=does-not-exist",
                                     "REPOMIX_WORKER_PATH": "bogus", "REPOMIX_WASM_DIR": "bogus"}):
            result = repo_map.repo_map(self.root)
        self.assertEqual(result["engine"], "repomix")
        for symbol in ("class Engine", "def start", "function buy", "class Shop"):
            self.assertIn(symbol, result["evidence"])
        self.assertEqual(result["sourceFiles"], [])
        for hidden in ("NeverExpose", "RAW_BODY", "blocked.py", webhook):
            self.assertNotIn(hidden, result["evidence"])
        self.assertEqual(before, set(self.root.rglob("*")))


if __name__ == "__main__":
    unittest.main()
