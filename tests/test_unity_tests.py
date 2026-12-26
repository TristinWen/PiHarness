"""Exercise the EditMode runner with synthetic Unity output, without opening an editor."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import unity_tests


class UnityTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = base / "Unity 空格"
        self.root.mkdir()
        self.editor = base / "Unity Editor" / "Unity.exe"
        self.enterContext(patch.object(unity_tests.config, "LOCAL", base / "local"))
        self.enterContext(patch.object(unity_tests.unity, "editor", return_value=self.editor))
        self.launch = self.enterContext(patch.object(subprocess, "run"))
        self.xml = '<test-run total="1" result="Passed"><test-case result="Passed"/></test-run>'
        self.exit_code = 0
        self.log = ""
        self.paths = []
        self.launch.side_effect = self.respond

    def respond(self, cmd, **kwargs):
        self.assertEqual(Path(cmd[0]), self.editor)
        self.assertIn("-batchmode", cmd)
        self.assertIn("-runTests", cmd)
        self.assertNotIn("-quit", cmd)
        self.assertFalse(kwargs.get("shell"))
        self.assertEqual(kwargs["timeout"], 300)
        self.assertEqual(Path(cmd[cmd.index("-projectPath") + 1]), self.root)
        self.assertEqual(cmd[cmd.index("-testPlatform") + 1], "EditMode")
        results = Path(cmd[cmd.index("-testResults") + 1])
        self.assertTrue(results.is_relative_to(unity_tests.config.LOCAL))
        self.assertFalse(results.exists())
        self.assertNotIn(results, self.paths)
        self.paths.append(results)
        if self.xml is not None:
            results.write_text(self.xml, encoding="utf-8")
        Path(cmd[cmd.index("-logFile") + 1]).write_text(self.log, encoding="utf-8")
        return subprocess.CompletedProcess(cmd, self.exit_code)

    def test_requires_fresh_results_and_removes_artifacts(self):
        self.assertIn("EditMode PASS", unity_tests.run(self.root))
        self.xml = None
        self.assertIn("EditMode ERROR", unity_tests.run(self.root))
        self.assertFalse(any(path.parent.exists() for path in self.paths))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_no_tests_skipped_and_incomplete_are_not_success(self):
        for case, status in [("", "NO TESTS"), ('<test-case result="Skipped"/>', "SKIPPED"),
                             ('<test-case result="Inconclusive"/>', "INCOMPLETE"),
                             ('<test-case result="Passed"/><test-case result="Skipped"/>', "INCOMPLETE")]:
            with self.subTest(case=case):
                self.xml = f'<test-run>{case}</test-run>'
                self.assertIn("EditMode " + status, unity_tests.run(self.root))

    def test_nunit_failure_text_and_stack_location_are_bounded(self):
        self.exit_code = 2
        self.xml = """<test-run result="Failed" total="1"><test-suite>
          <test-case fullname="Damage.Armor" result="Failed">
            <failure><message><![CDATA[Expected 8 but was 5]]></message>
            <stack-trace>at Damage.Armor() in Assets/Tests/Damage.cs:33</stack-trace></failure>
            <output>not a diagnostic</output>
          </test-case></test-suite></test-run>"""
        report = unity_tests.run(self.root)
        for token in ["EditMode FAIL", "Damage.Armor", "Expected 8 but was 5", "Damage.cs:33"]:
            self.assertIn(token, report)
        self.assertNotIn("not a diagnostic", report)
        self.exit_code = 0
        self.xml = self.xml.replace("was 5", "was " + "x" * 50000)
        self.assertLessEqual(len(unity_tests.run(self.root)), 2500)

    def test_discovery_failure_malformed_xml_and_nonzero_exit(self):
        self.xml = '<test-run result="Failed"><failure><message>Setup failed</message></failure></test-run>'
        self.assertIn("Setup failed", unity_tests.run(self.root))
        for xml in ["<bad>", "<no-results/>", '<test-run total="3"><test-case result="Passed"/></test-run>',
                    '<!DOCTYPE test-run><test-run><test-case result="Passed"/></test-run>']:
            self.xml = xml
            self.assertNotIn("EditMode PASS", unity_tests.run(self.root))
        self.xml = '<test-run><test-case result="Passed"/></test-run>'
        self.exit_code = 1
        self.assertIn("EditMode ERROR", unity_tests.run(self.root))
        self.xml = None
        self.log = "confidential output\nAssets/Foo.cs(12,5): error CS0246: type not found\n"
        report = unity_tests.run(self.root)
        self.assertIn("error CS0246", report)
        self.assertNotIn("confidential", report)

    def test_busy_projects_and_timeout_release_the_lock(self):
        lock = self.root / "Temp/UnityLockfile"
        lock.parent.mkdir()
        lock.touch()
        self.assertIn("EditMode BUSY", unity_tests.run(self.root))
        self.launch.assert_not_called()
        self.assertTrue(lock.exists())
        lock.unlink()
        def concurrent(cmd, **kwargs):
            self.assertIn("EditMode BUSY", unity_tests.run(self.root))
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        self.launch.side_effect = concurrent
        self.assertIn("EditMode TIMEOUT", unity_tests.run(self.root))
        self.launch.assert_called_once()
        self.launch.side_effect = self.respond
        self.assertIn("EditMode PASS", unity_tests.run(self.root))
