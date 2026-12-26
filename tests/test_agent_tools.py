import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import launch_pi
from runtime_swap import activate


class AgentToolsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "workspaces" / "中文" / "openai"
        self.data.mkdir(parents=True)
        runtime = self.root / "pi"
        self.enterContext(patch.object(launch_pi.platform, "PI_DIR", runtime))
        self.touch(runtime / "node_modules/@earendil-works/pi-coding-agent/dist/extensions/codemode/index.js")
        self.stage = self.root / "agent-tools.stage-test"
        for entry in ("pi-shell-jobs/src/index.ts", "pi-file-diff/src/index.ts"):
            self.touch(self.stage / "node_modules" / entry)

    def touch(self, file):
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()

    def install(self):
        self.touch(self.stage / "node_modules/diff/package.json")
        activate(self.root, "agent-tools", self.stage)

    def test_install_and_load_once_without_snapshots_or_duplicate_packages(self):
        with self.assertRaises(RuntimeError):
            activate(self.root, "agent-tools", self.stage)
        self.assertFalse(launch_pi.agent_tools(self.data, {})["packages"])
        self.install()
        configured = launch_pi.agent_tools(self.data, {})
        self.assertEqual([Path(p).name for p in configured["packages"]], ["pi-shell-jobs", "pi-file-diff"])
        self.assertTrue(all((self.data / p).is_dir() for p in configured["packages"]))
        config = self.data / "file-diff.json"
        self.assertEqual(json.loads(config.read_text())["bashTracking"], "off")
        config.write_text('{"bashTracking":"on"}')
        self.assertEqual(launch_pi.agent_tools(self.data, configured), configured)
        self.assertEqual(json.loads(config.read_text()), {"bashTracking": "on"})
        configured["defaultTools"] = ["read"]
        limited = launch_pi.agent_tools(self.data, configured)
        self.assertEqual([Path(p).name for p in limited["packages"]], ["pi-file-diff"])
        (self.root / "agent-tools").rename(self.stage)
        self.assertFalse(launch_pi.agent_tools(self.data, configured)["packages"])

    def test_package_filters_and_manual_installs_take_priority(self):
        self.install()
        jobs, _ = launch_pi.agent_tools(self.data, {})["packages"]
        packages = [{"source": jobs, "extensions": []}, "npm:pi-file-diff@0.1.8"]
        self.assertEqual(launch_pi.agent_tools(self.data, {"packages": packages})["packages"], packages)
