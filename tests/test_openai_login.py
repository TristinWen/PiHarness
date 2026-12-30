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
    def test_environment_overrides_managed_login_without_saving_key(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(
            os.environ, LOCALAPPDATA=folder, OPENAI_API_KEY="sk-fake-only", PIHARNESS_OPENAI_ENV="1"
        ):
            root = Path(folder)
            auth = root / "openai/auth.json"
            login.config.write_json(auth, {"openai": login.credential(), "other": {}})
            with patch.object(launch_pi.platform, "pi_data_dir", return_value=root), patch.object(
                launch_pi, "git_bash", return_value=root
            ), patch.object(launch_pi.platform, "find_node_runtime", return_value=(root, None)), patch.object(
                subprocess, "call", return_value=0
            ) as run:
                self.assertEqual(launch_pi.run_openai(), 0)
                self.assertEqual(run.call_args.kwargs["env"]["OPENAI_API_KEY"], "sk-fake-only")
                self.assertEqual(launch_pi.read_object(auth), {"other": {}})
                self.assertFalse(login.location().exists())
                os.environ["OPENAI_API_KEY"] = ""
                with self.assertRaises(RuntimeError):
                    launch_pi.run_openai()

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
                settings = launch_pi.read_object(root / "openai/settings.json")
                self.assertEqual(Path(settings["sessionDir"]), launch_pi.ROOT / ".local" / "sessions")
            settings = launch_pi.read_object(root / "openai/settings.json")
            self.assertEqual(settings["selfUpdateCommand"], launch_pi.self_update_command())
            auth = root / "openai/auth.json"
            for path in (auth, login.location()):
                self.assertNotIn(b"sk-test-only", path.read_bytes())
            command = launch_pi.read_object(auth)["openai"]["key"]
            self.assertTrue(command.startswith("!"))
            self.assertEqual(subprocess.check_output(command[1:]).strip(), b"sk-test-only")
