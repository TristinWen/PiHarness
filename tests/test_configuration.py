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
import launch


class BonsaiConfigurationTests(unittest.TestCase):
    def test_windows_launcher_prefers_windows_terminal(self) -> None:
        launcher = (ROOT / "start.bat").read_text(encoding="utf-8")
        self.assertIn("if defined WT_SESSION goto run_launcher", launcher)
        self.assertIn("where.exe wt.exe", launcher)
        self.assertIn('if /i "%~1"=="--terminal-host" goto run_launcher', launcher)
        self.assertIn('--startingDirectory "%~dp0."', launcher)
        self.assertNotIn('--startingDirectory "%~dp0"', launcher)

    def test_default_model_identity(self) -> None:
        self.assertEqual(restore.MODEL_ID, "bonsai-2-27b")
        self.assertEqual(restore.DEFAULT_MODEL.name, "Ternary-Bonsai-2-27B-PTQ1_0.gguf")
        self.assertEqual(restore.DEFAULT_MMPROJ.name, "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf")

    def test_other_model_gets_own_identity_and_context(self) -> None:
        ornith = restore.MODELS / "Ornith-1.5-9B-heretic-Q4_K_M.gguf"
        self.assertEqual(restore.model_id(ornith), "ornith-1-5-9b-heretic-q4-k-m")
        self.assertEqual(restore.recommended_context_size(ornith), 24576)
        projector = restore.MODELS / "mmproj-Ornith-1.5-9B-BF16.gguf"
        self.assertTrue(restore.projector_matches(ornith, projector))

    def test_launcher_discovers_main_models_without_projectors(self) -> None:
        names = {path.name for path in launch.available_models()}
        self.assertIn("Ternary-Bonsai-2-27B-PTQ1_0.gguf", names)
        self.assertIn("Ornith-1.5-9B-heretic-Q4_K_M.gguf", names)
        self.assertFalse(any(name.lower().startswith("mmproj-") for name in names))

    def test_bonsai_output_budget_scales_with_context(self) -> None:
        model = restore.DEFAULT_MODEL
        self.assertEqual(restore.recommended_max_tokens(model, 49152), 2048)
        self.assertEqual(restore.recommended_max_tokens(model, 16384), 2048)
        self.assertEqual(restore.recommended_max_tokens(model, 8192), 1024)
        self.assertEqual(restore.recommended_max_tokens(model, 4096), 1024)

    def test_compaction_has_output_and_recovery_headroom(self) -> None:
        model = restore.DEFAULT_MODEL
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            with (
                patch.object(restore, "PI_DATA", data),
                patch.object(launch_pi, "git_bash", return_value=Path("C:/Program Files/Git/bin/bash.exe")),
            ):
                launch_pi.configure(model, None, 49152)
            settings = json.loads((data / "settings.json").read_text(encoding="utf-8"))
            provider = json.loads((data / "models.json").read_text(encoding="utf-8"))
        self.assertEqual(settings["compaction"]["reserveTokens"], 4096)
        self.assertEqual(settings["compaction"]["keepRecentTokens"], 4096)
        self.assertEqual(settings["tuiMode"], "regular")
        self.assertEqual(settings["defaultThinkingLevel"], "off")
        self.assertFalse(provider["providers"]["piharness"]["models"][0]["reasoning"])
        self.assertGreaterEqual(
            settings["compaction"]["reserveTokens"],
            provider["providers"]["piharness"]["models"][0]["maxTokens"] + 2048,
        )


if __name__ == "__main__":
    unittest.main()
