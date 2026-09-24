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
        self.assertIn("where.exe wt.exe", launcher)
        self.assertIn('if /i "%~1"=="--terminal-host" goto run_launcher', launcher)
        self.assertIn('--startingDirectory "%~dp0."', launcher)
        self.assertNotIn('--startingDirectory "%~dp0"', launcher)

    def test_windows_launcher_keeps_one_shot_console_open(self) -> None:
        launcher = (ROOT / "start.bat").read_text(encoding="utf-8")
        self.assertIn("%CMDCMDLINE%", launcher)
        self.assertIn('set "PIHARNESS_KEEP_OPEN=1"', launcher)
        self.assertIn("if defined WT_SESSION goto run_launcher", launcher)
        self.assertIn("PiHarness exited normally", launcher)

    def test_bonsai_model_identity(self) -> None:
        self.assertEqual(restore.MODEL_ID, "bonsai-2-27b")
        model = restore.MODELS / "Ternary-Bonsai-2-27B-PTQ1_0.gguf"
        self.assertEqual(restore.model_id(model), "bonsai-2-27b")

    def test_other_model_gets_own_identity_and_context(self) -> None:
        ornith = restore.MODELS / "Ornith-1.5-9B-heretic-Q4_K_M.gguf"
        self.assertEqual(restore.model_id(ornith), "ornith-1-5-9b-heretic-q4-k-m")
        self.assertEqual(restore.recommended_context_size(ornith), 24576)
        projector = restore.MODELS / "mmproj-Ornith-1.5-9B-BF16.gguf"
        self.assertTrue(restore.projector_matches(ornith, projector))
        generic_model = restore.MODELS / "Llama-3.2-11B-Vision-Instruct-Q4_K_M.gguf"
        generic_projector = restore.MODELS / "mmproj-Llama-3.2-11B-F16.gguf"
        self.assertTrue(restore.projector_matches(generic_model, generic_projector))

    def test_launcher_discovers_main_models_without_projectors(self) -> None:
        names = {path.name for path in launch.available_models()}
        self.assertIn("Ornith-1.5-9B-heretic-Q4_K_M.gguf", names)
        self.assertNotIn("mmproj-Ornith-1.5-9B-BF16.gguf", names)
        self.assertNotIn("Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf", names)

    def test_model_selection_requires_an_explicit_number(self) -> None:
        models = [Path("C:/models/Alpha.gguf"), Path("C:/models/Beta.gguf")]
        with (
            patch.object(launch, "available_models", return_value=models),
            patch("builtins.input", side_effect=["", "2"]) as prompt,
        ):
            selected = launch.choose_model()
        self.assertEqual(selected, models[1])
        self.assertEqual(prompt.call_count, 2)

    def test_model_discovery_does_not_require_bonsai(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            models = Path(temporary)
            other = models / "Another-Model-Q4.gguf"
            projector = models / "mmproj-Another-Model-F16.gguf"
            suffix_projector = models / "Another-Model-mmproj-Q8.gguf"
            other.write_bytes(b"GGUF")
            projector.write_bytes(b"GGUF")
            suffix_projector.write_bytes(b"GGUF")
            with (
                patch.object(restore, "MODELS", models),
                patch.dict("os.environ", {}, clear=True),
            ):
                restore.ensure_default_models()
                self.assertEqual(restore.available_models(), [other.resolve()])
                selected, selected_projector = restore.resolve_models()
                self.assertEqual(selected, other.resolve())
                self.assertIsNone(selected_projector)

    def test_vision_prompt_defaults_to_disabled_and_enables_matching_projector(self) -> None:
        model = restore.MODELS / "Ornith-1.5-9B-heretic-Q4_K_M.gguf"
        projector = restore.MODELS / "mmproj-Ornith-1.5-9B-BF16.gguf"
        with patch("builtins.input", return_value=""):
            self.assertIsNone(launch.choose_projector(model))
        with patch("builtins.input", return_value="2"):
            self.assertEqual(launch.choose_projector(model), projector.resolve())

        bonsai = restore.MODELS / "Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf"
        bonsai_projector = restore.MODELS / "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf"
        with patch("builtins.input", return_value="2"):
            self.assertEqual(launch.choose_projector(bonsai), bonsai_projector.resolve())

    def test_bonsai_output_budget_scales_with_context(self) -> None:
        model = restore.MODELS / "Ternary-Bonsai-2-27B-PTQ1_0.gguf"
        self.assertEqual(restore.recommended_max_tokens(model, 49152), 2048)
        self.assertEqual(restore.recommended_max_tokens(model, 16384), 2048)
        self.assertEqual(restore.recommended_max_tokens(model, 8192), 1024)
        self.assertEqual(restore.recommended_max_tokens(model, 4096), 1024)

    def test_gpu_offload_uses_runtime_memory_fitting(self) -> None:
        full_gpu = restore.llama_full_gpu_args()
        self.assertEqual(full_gpu[full_gpu.index("--n-gpu-layers") + 1], "all")
        self.assertEqual(full_gpu[full_gpu.index("--fit") + 1], "off")
        args = restore.llama_memory_args()
        self.assertEqual(args[args.index("--n-gpu-layers") + 1], "auto")
        self.assertEqual(args[args.index("--fit") + 1], "on")
        self.assertEqual(
            args[args.index("--fit-target") + 1],
            str(restore.GPU_FIT_TARGET_MB),
        )
        self.assertNotIn("99", args)
        fallback = restore.llama_memory_args(restore.GPU_FIT_FALLBACK_TARGET_MB)
        self.assertEqual(
            fallback[fallback.index("--fit-target") + 1],
            str(restore.GPU_FIT_FALLBACK_TARGET_MB),
        )

    def test_compaction_has_output_and_recovery_headroom(self) -> None:
        model = restore.MODELS / "Ternary-Bonsai-2-27B-PTQ1_0.gguf"
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            with (
                patch.object(restore, "PI_DATA", data),
                patch.object(launch_pi, "git_bash", return_value=Path("C:/Program Files/Git/bin/bash.exe")),
            ):
                launch_pi.configure(model, None, 49152)
            settings = json.loads((data / "settings.json").read_text(encoding="utf-8"))
            provider = json.loads((data / "models.json").read_text(encoding="utf-8"))
            agent_rules = (data / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(settings["compaction"]["reserveTokens"], 4096)
        self.assertEqual(settings["compaction"]["keepRecentTokens"], 4096)
        self.assertEqual(settings["tuiMode"], "regular")
        self.assertEqual(settings["defaultThinkingLevel"], "off")
        self.assertEqual(
            settings["thinkingBudgets"],
            {"minimal": 128, "low": 256, "medium": 512, "high": 1024},
        )
        self.assertFalse(settings["hideThinkingBlock"])
        self.assertIn("npm:pi-mcp-extension", settings["packages"])
        self.assertTrue(provider["providers"]["piharness"]["models"][0]["reasoning"])
        self.assertFalse(provider["providers"]["piharness"]["compat"]["supportsReasoningEffort"])
        self.assertEqual(
            provider["providers"]["piharness"]["compat"]["thinkingTokenBudgetField"],
            "thinking_budget_tokens",
        )
        self.assertEqual(
            provider["providers"]["piharness"]["compat"]["thinkingFormat"],
            "qwen-chat-template",
        )
        self.assertLess(len(agent_rules.split()), 180)
        self.assertGreaterEqual(
            settings["compaction"]["reserveTokens"],
            provider["providers"]["piharness"]["models"][0]["maxTokens"] + 2048,
        )


if __name__ == "__main__":
    unittest.main()
