import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import launch_pi
from piharness import openai_login as login


@unittest.skipUnless(os.name == "nt", "Windows DPAPI")
class OpenAILoginTests(unittest.TestCase):
    def test_cloud_launch_without_local_model(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, LOCALAPPDATA=folder):
            root = Path(folder)
            with self.assertRaises(ValueError):
                login.save("!echo invalid")
            login.save("sk-test-only")
            with patch.object(launch_pi.platform, "pi_data_dir", return_value=root), patch.object(
                launch_pi, "git_bash", return_value=root
            ), patch.object(launch_pi, "run_cli", return_value=0) as run:
                self.assertEqual(launch_pi.run_openai(), 0)
                run.assert_called_once_with(root / "openai", "openai", login.MODEL)
            auth = root / "openai/auth.json"
            for path in (auth, login.location()):
                self.assertNotIn(b"sk-test-only", path.read_bytes())
            command = launch_pi.read_object(auth)["openai"]["key"]
            self.assertTrue(command.startswith("!"))
            self.assertEqual(subprocess.check_output(command[1:]).strip(), b"sk-test-only")
