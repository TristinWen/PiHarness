from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import restore
import launch_pi


class OrnithConfigurationTests(unittest.TestCase):
    def test_windows_launcher_prefers_windows_terminal(self) -> None:
        launcher = (ROOT / "start.bat").read_text(encoding="utf-8")
        self.assertIn("if defined WT_SESSION goto run_launcher", launcher)
        self.assertIn("where.exe wt.exe", launcher)
        self.assertIn('if /i "%~1"=="--terminal-host" goto run_launcher', launcher)
        self.assertIn('--startingDirectory "%~dp0."', launcher)
        self.assertNotIn('--startingDirectory "%~dp0"', launcher)

    def test_default_model_identity(self) -> None:
        self.assertEqual(restore.MODEL_ID, "ornith-1.5-9b")
        self.assertEqual(restore.DEFAULT_MODEL.name, "Ornith-1.5-9B-Q4_K_M.gguf")
        self.assertEqual(restore.DEFAULT_MMPROJ.name, "mmproj-Ornith-1.5-9B-BF16.gguf")

    def test_ornith_output_budget_scales_with_context(self) -> None:
        model = Path("Ornith-1.5-9B-Q4_K_M.gguf")
        self.assertEqual(restore.recommended_max_tokens(model, 24576), 6144)
        self.assertEqual(restore.recommended_max_tokens(model, 16384), 4096)
        self.assertEqual(restore.recommended_max_tokens(model, 8192), 2048)
        self.assertEqual(restore.recommended_max_tokens(model, 4096), 1024)

    def test_compaction_has_output_and_recovery_headroom(self) -> None:
        model = ROOT / "models" / "source" / "Ornith-1.5-9B-Q4_K_M.gguf"
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            with (
                patch.object(restore, "PI_DATA", data),
                patch.object(launch_pi, "git_bash", return_value=Path("C:/Program Files/Git/bin/bash.exe")),
            ):
                launch_pi.configure(model, None, 24576)
            settings = json.loads((data / "settings.json").read_text(encoding="utf-8"))
            provider = json.loads((data / "models.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["compaction"]["reserveTokens"], 10240)
        self.assertEqual(settings["compaction"]["keepRecentTokens"], 4096)
        self.assertEqual(settings["tuiMode"], "fullscreen")
        self.assertEqual(settings["fullscreenExitOutput"], "resume-hint")
        self.assertGreaterEqual(
            settings["compaction"]["reserveTokens"],
            provider["providers"]["piharness"]["models"][0]["maxTokens"] + 2048,
        )


if __name__ == "__main__":
    unittest.main()
