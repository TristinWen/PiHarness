from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import restore
from piharness import config, hardware, memory, api, gguf
import launch_pi
import launch


def _write_gguf_string(stream, value: str) -> None:
    encoded = value.encode("utf-8")
    stream.write(struct.pack("<Q", len(encoded)))
    stream.write(encoded)


def _write_context_test_model(path: Path, *, context: int = 131072) -> None:
    metadata = [
        ("general.architecture", 8, "testarch"),
        ("testarch.context_length", 4, context),
        ("testarch.embedding_length", 4, 4096),
        ("testarch.block_count", 4, 48),
        ("testarch.attention.head_count", 4, 32),
        ("testarch.attention.head_count_kv", 4, 8),
        ("testarch.attention.key_length", 4, 128),
        ("testarch.attention.value_length", 4, 128),
        ("tokenizer.ggml.tokens", 9, ["hello", "world"]),
    ]
    with path.open("wb") as stream:
        stream.write(b"GGUF")
        stream.write(struct.pack("<IQQ", 3, 0, len(metadata)))
        for key, value_type, value in metadata:
            _write_gguf_string(stream, key)
            stream.write(struct.pack("<I", value_type))
            if value_type == 8:
                _write_gguf_string(stream, value)
            elif value_type == 4:
                stream.write(struct.pack("<I", value))
            else:
                stream.write(struct.pack("<IQ", 8, len(value)))
                for item in value:
                    _write_gguf_string(stream, item)


class HardwareTests(unittest.TestCase):
    def test_gpu_memory_uses_one_sample_from_first_device(self):
        with patch.object(hardware, "_nvml", return_value=None), patch.object(hardware.subprocess, "run") as run:
            run.return_value.stdout = "3072, 8192\n128, 4096\n"
            self.assertEqual(hardware.gpu_memory(), (3072, 8192))
            run.assert_called_once()
            self.assertIn("--query-gpu=memory.free,memory.total,utilization.gpu,temperature.gpu,power.draw", run.call_args.args[0])

    def test_gpu_memory_without_readings(self):
        with patch.object(hardware, "_nvml", return_value=None), patch.object(hardware.subprocess, "run") as run:
            for output in ("", "0", "N/A, N/A"):
                run.return_value.stdout = output
                self.assertEqual(hardware.gpu_memory(), (0, 0))


class BonsaiConfigurationTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(config, "MODELS", folder))
        self.enterContext(patch.object(config, "MANUAL_MODELS", folder / "staged"))
        for name in (
            "Ornith-1.5-9B-heretic-Q4_K_M.gguf", "mmproj-Ornith-1.5-9B-BF16.gguf",
            "Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf", "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf",
        ):
            (folder / name).write_bytes(b"GGUF")

    def test_qwen35_linear_qkv_is_not_a_growing_kv_cache(self):
        path = config.MODELS / "hybrid.gguf"
        with path.open("wb") as stream:
            stream.write(struct.pack("<4sIQQ", b"GGUF", 3, 3, 1))
            _write_gguf_string(stream, "general.architecture")
            stream.write(struct.pack("<I", 8))
            _write_gguf_string(stream, "qwen35")
            for name in ("blk.0.ssm_a", "blk.0.attn_qkv.weight", "blk.1.attn_k.weight"):
                _write_gguf_string(stream, name)
                stream.write(struct.pack("<IQIQ", 1, 32, 0, 0))
        metadata = gguf.gguf_context_metadata(path)
        self.assertEqual(metadata["_attention_layers"], (1,))
        self.assertEqual(metadata["_recurrent_layers"], (0,))

    def test_temporary_session_is_opt_in_for_both_pi_cli_providers(self):
        for provider in ("piharness", "openai"):
            for flag in ("0", "1"):
                with patch.dict(launch_pi.os.environ, PIHARNESS_TEMP_SESSION=flag), \
                        patch.object(api, "find_node_runtime", return_value=(ROOT / "node.exe", None)), \
                        patch.object(api, "native_command", side_effect=lambda args: args), \
                        patch.object(launch_pi.subprocess, "call", return_value=0) as run:
                    launch_pi.run_cli(config.MODELS, provider, "test")
                    self.assertEqual("--no-session" in run.call_args.args[0], flag == "1")
                    self.assertNotIn("PIHARNESS_TEMP_SESSION", run.call_args.kwargs["env"])

    def test_shared_launcher_dispatch(self):
        model = config.MODELS / "Ornith-1.5-9B-heretic-Q4_K_M.gguf"
        projector = config.MODELS / "mmproj-Ornith-1.5-9B-BF16.gguf"
        for mode, (_, entry) in launch.MODES.items():
            plan = launch.LaunchPlan(model, projector, mode)
            with patch.dict("os.environ", plan.environment()):
                self.assertEqual(restore.resolve_models(), (model, projector))
            if entry:
                with patch("piharness.launcher.ensure_runtime"), patch("piharness.launcher.api.print_hardware_profile"), \
                        patch("piharness.launcher.subprocess.call", return_value=0) as call:
                    self.assertEqual(plan.run(), 0)
                    self.assertEqual(Path(call.call_args.args[0][1]).name, entry)
                    self.assertEqual(call.call_args.kwargs["env"]["PIHARNESS_VISION"], "1")
        with self.assertRaises(ValueError):
            launch.LaunchPlan(model, None, "unknown").environment()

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
        model = config.MODELS / "Ternary-Bonsai-2-27B-PTQ1_0.gguf"
        self.assertEqual(restore.model_id(model), "bonsai-2-27b")

    def test_other_model_gets_own_identity_and_context(self) -> None:
        ornith = config.MODELS / "Ornith-1.5-9B-heretic-Q4_K_M.gguf"
        self.assertEqual(restore.model_id(ornith), "ornith-1-5-9b-heretic-q4-k-m")
        selected_context = restore.recommended_context_size(ornith)
        model_limit = restore._model_context_limit(ornith)
        if model_limit:
            self.assertGreaterEqual(selected_context, 4096)
            self.assertLessEqual(selected_context, model_limit[0])
        else:
            self.assertEqual(selected_context, restore.DEFAULT_CONTEXT_SIZE)
        projector = config.MODELS / "mmproj-Ornith-1.5-9B-BF16.gguf"
        self.assertTrue(restore.projector_matches(ornith, projector))
        generic_model = config.MODELS / "Llama-3.2-11B-Vision-Instruct-Q4_K_M.gguf"
        generic_projector = config.MODELS / "mmproj-Llama-3.2-11B-F16.gguf"
        self.assertTrue(restore.projector_matches(generic_model, generic_projector))

    def test_tight_cache_budget_does_not_expand_context(self):
        with patch.object(gguf, "_model_context_limit", return_value=(131072, 163840)), \
                patch.object(memory, "_context_cache_budget_mb", return_value=512):
            self.assertEqual(restore.recommended_context_size(), 4096)
        projector = config.MODELS / "mmproj-test.gguf"
        projector.write_bytes(bytes(1024**2))
        with patch.object(hardware, "gpu_memory", return_value=(4096, 8192)):
            self.assertEqual(restore._context_cache_budget_mb(None, projector), 4096 - 768 - 1)

    def test_exhausted_gpu_is_not_a_missing_gpu(self):
        from piharness import planning
        model = next(config.MODELS.glob("Ornith*.gguf"))
        with patch.object(hardware, "gpu_memory", return_value=(0, 8192)), \
                patch.object(hardware, "available_system_memory_mb") as ram, \
                patch.object(gguf, "_model_context_limit", return_value=(131072, 16384)):
            self.assertEqual(memory.recommended_context_size(model), 4096)
            headroom = planning.pressure(model, None, 4096)
            self.assertLess(headroom, 0)
            self.assertNotEqual(planning.load_attempts(4096, True, headroom)[0][0], "full GPU")
            ram.assert_not_called()
        with patch.object(hardware, "gpu_memory", return_value=(0, 0)), \
                patch.object(hardware, "available_system_memory_mb", return_value=8192):
            self.assertIsNone(planning.pressure(model, None, 4096))
            self.assertGreater(memory._context_cache_budget_mb(model), 0)

    def test_context_uses_model_metadata_and_available_memory(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary).resolve() / "context-test.gguf"
            _write_context_test_model(model)
            with (
                patch.object(hardware, "available_system_memory_mb", return_value=8192),
                patch.object(hardware, "gpu_memory", return_value=(4096, 8192)),
            ):
                selected = restore.recommended_context_size(model)
        self.assertGreaterEqual(selected, 4096)
        self.assertLess(selected, 131072)
        self.assertEqual(selected % 1024, 0)

    def test_context_is_capped_at_model_limit_even_with_override(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary).resolve() / "context-test.gguf"
            _write_context_test_model(model, context=32768)
            with patch.dict("os.environ", {"CTX_SIZE": "262144"}):
                self.assertEqual(restore.context_size(model), 32768)

    def test_context_override_can_lower_automatic_value(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary).resolve() / "context-test.gguf"
            _write_context_test_model(model)
            with patch.dict("os.environ", {"CTX_SIZE": "8192"}):
                self.assertEqual(restore.context_size(model), 8192)

    def test_context_falls_back_safely_when_metadata_is_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            model = Path(temporary).resolve() / "not-a-model.gguf"
            model.write_bytes(b"GGUF")
            self.assertIsNone(restore.gguf_context_metadata(model))
            self.assertEqual(restore.recommended_context_size(model), restore.DEFAULT_CONTEXT_SIZE)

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
        self.enterContext(patch.object(config, "LOCAL", config.MODELS / "local"))
        with tempfile.TemporaryDirectory() as temporary:
            models = Path(temporary).resolve()
            other = models / "Another-Model-Q4.gguf"
            projector = models / "mmproj-Another-Model-F16.gguf"
            suffix_projector = models / "Another-Model-mmproj-Q8.gguf"
            other.write_bytes(b"GGUF")
            projector.write_bytes(b"GGUF")
            suffix_projector.write_bytes(b"GGUF")
            config.write_settings(config.LOCAL / "desktop.json",
                                  {"default_model": str(config.MODELS / "Ornith-1.5-9B-heretic-Q4_K_M.gguf")})
            with (
                patch.object(config, "MODELS", models),
                patch.dict("os.environ", {}, clear=True),
            ):
                restore.ensure_default_models()
                self.assertEqual(restore.available_models(), [other.resolve()])
                selected, selected_projector = restore.resolve_models()
                self.assertEqual(selected, other.resolve())
                self.assertIsNone(selected_projector)

    def test_vision_prompt_defaults_to_disabled_and_enables_matching_projector(self) -> None:
        model = config.MODELS / "Ornith-1.5-9B-heretic-Q4_K_M.gguf"
        projector = config.MODELS / "mmproj-Ornith-1.5-9B-BF16.gguf"
        with patch("builtins.input", return_value=""):
            self.assertIsNone(launch.choose_projector(model))
        with patch("builtins.input", return_value="2"):
            self.assertEqual(launch.choose_projector(model), projector.resolve())

        bonsai = config.MODELS / "Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf"
        bonsai_projector = config.MODELS / "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf"
        with patch("builtins.input", return_value="2"):
            self.assertEqual(launch.choose_projector(bonsai), bonsai_projector.resolve())

    def test_minicpm_v47_matches_generic_model_projector_and_prompts_for_vision(self) -> None:
        model = config.MODELS / "MiniCPM-V-4_7-1B-Q4_K_M.gguf"
        projector = config.MODELS / "mmproj-model-f16.gguf"
        self.assertTrue(restore.projector_matches(model, projector))
        with (
            patch.object(launch, "matching_projectors", return_value=[projector.resolve()]),
            patch("builtins.input", return_value="2") as prompt,
        ):
            selected = launch.choose_projector(model)
        self.assertEqual(selected, projector.resolve())
        prompt.assert_called_once()

    def test_generic_model_projector_does_not_match_unrelated_models(self) -> None:
        model = config.MODELS / "Some-Other-Model-Q4.gguf"
        projector = config.MODELS / "mmproj-model-f16.gguf"
        self.assertFalse(restore.projector_matches(model, projector))

    def test_launcher_pairs_one_unambiguous_generic_projector_by_elimination(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            models_dir = Path(temporary).resolve()
            main_model = models_dir / "NewModel-Q4.gguf"
            generic_projector = models_dir / "mmproj-model-f16.gguf"
            main_model.write_bytes(b"GGUF")
            generic_projector.write_bytes(b"GGUF")
            with patch.object(config, "MODELS", models_dir):
                self.assertEqual(launch.matching_projectors(main_model), [generic_projector.resolve()])

    def test_multiple_projectors_and_manual_selection(self):
        model = config.MODELS / "Example-7B.gguf"
        model.touch()
        first = config.MODELS / "Example-7B-mmproj-Q8_0.gguf"
        second = config.MODELS / "mmproj-Example-7B-F16.gguf"
        first.touch()
        second.touch()
        with patch("builtins.input", return_value="3"):
            self.assertEqual(launch.choose_projector(model), second)
        with patch("builtins.input", side_effect=["4"]), patch.object(launch, "choose_gguf", return_value=first) as picker:
            self.assertEqual(launch.choose_projector(model), first)
            picker.assert_called_once_with("Select a compatible mmproj GGUF", model.parent)

    def test_generic_pair_survives_launch_validation(self):
        model = config.MODELS / "Example-7B.gguf"
        projector = config.MODELS / "mmproj-model-f16.gguf"
        model.touch()
        projector.touch()
        with patch.dict("os.environ", PIHARNESS_MODEL=str(model), PIHARNESS_MMPROJ=str(projector)):
            self.assertEqual(restore.resolve_models(), (model, projector))
            (config.MODELS / "Other.gguf").touch()
            with self.assertRaises(RuntimeError):
                restore.resolve_models()

    def test_launcher_does_not_guess_when_generic_projector_pairing_is_ambiguous(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            models_dir = Path(temporary).resolve()
            first_model = models_dir / "FirstModel-Q4.gguf"
            second_model = models_dir / "SecondModel-Q4.gguf"
            generic_projector = models_dir / "mmproj-model-f16.gguf"
            for path in (first_model, second_model, generic_projector):
                path.write_bytes(b"GGUF")
            with patch.object(config, "MODELS", models_dir):
                self.assertEqual(launch.matching_projectors(first_model), [])

    def test_bonsai_output_budget_scales_with_context(self) -> None:
        model = config.MODELS / "Ternary-Bonsai-2-27B-PTQ1_0.gguf"
        self.assertEqual(restore.recommended_max_tokens(model, 49152), 12288)
        self.assertEqual(restore.recommended_max_tokens(model, 16384), 4096)
        self.assertEqual(restore.recommended_max_tokens(model, 8192), 2048)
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

    def test_preserve_pi_customizations_and_reject_invalid_json(self):
        data = config.MODELS
        settings, models, rules = (data / name for name in ("settings.json", "models.json", "AGENTS.md"))
        settings.write_text('{"theme":"mine","skills":["extra"],"selfUpdateCommand":["custom"]}')
        models.write_text('{"providers":{"custom":{}}}')
        rules.write_text("keep me")
        with patch.object(config, "PI_DATA", data), patch.object(launch_pi, "git_bash", return_value="bash"):
            launch_pi.configure(Path("demo.gguf"), None, 8192)
            self.assertEqual(json.loads(settings.read_text())["theme"], "mine")
            self.assertIn("extra", json.loads(settings.read_text())["skills"])
            self.assertEqual(json.loads(settings.read_text())["selfUpdateCommand"], ["custom"])
            self.assertIn("custom", json.loads(models.read_text())["providers"])
            self.assertEqual(rules.read_text(), "keep me")
            self.assertTrue(settings.with_suffix(".json.bak").exists())
            settings.write_text("{")
            with self.assertRaises(ValueError):
                launch_pi.configure(Path("demo.gguf"), None, 4096)
            self.assertEqual(settings.read_text(), "{")

    def test_workspace_isolation(self):
        with patch.dict("os.environ", PIHARNESS_WORKSPACE=str(config.MODELS)):
            self.assertEqual(restore.pi_workspace(), config.MODELS)
            self.assertNotEqual(restore.pi_data_dir(), config.PI_DATA)
            self.assertEqual(restore.pi_data_dir().parent, restore.LOCAL / "workspaces")
        with patch.dict("os.environ", PIHARNESS_WORKSPACE=str(config.MODELS / "missing")):
            with self.assertRaises(ValueError):
                restore.pi_workspace()

    def test_small_context_keeps_room_for_answers(self):
        with patch.object(config, "PI_DATA", config.MODELS), patch.object(launch_pi, "git_bash", return_value="bash"):
            for ctx, budget in [(4096, 512), (49152, 6144)]:
                data = launch_pi.configure(Path("demo.gguf"), None, ctx)
                settings = json.loads((data / "settings.json").read_text())
                self.assertEqual(settings["thinkingBudgets"]["high"], budget)
                self.assertLessEqual(settings["compaction"]["reserveTokens"], ctx // 2)

    def test_native_pi_tools_migrate_only_the_previous_managed_defaults(self) -> None:
        custom = ["npm:pi-mcp-extension@1.5.0", {"source": "npm:other", "extensions": []}]
        old = {"defaultTools": launch_pi.BASE_TOOLS, "packages": ["npm:pi-mcp-extension", *custom]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(api, "PI_DIR", Path(tmp)):
            self.assertEqual(launch_pi.native_tools(old), old)
            for name in ("codemode", "mcp", "tool-search"):
                folder = Path(tmp) / "node_modules/@earendil-works/pi-coding-agent/dist/extensions" / name
                folder.mkdir(parents=True)
                (folder / "index.js").touch()
            new = launch_pi.native_tools(old)
            self.assertEqual(new["packages"], custom)
            self.assertEqual(new["defaultTools"], [*launch_pi.BASE_TOOLS, "codemode", "tool_search"])
            self.assertEqual(launch_pi.native_tools({"defaultTools": [*launch_pi.BASE_TOOLS, "codemode"]})["defaultTools"],
                             new["defaultTools"])
            self.assertEqual(launch_pi.native_tools(new), new)
            for tools in ([], ["read"], ["-codemode"], ["ls", "grep"]):
                self.assertEqual(launch_pi.native_tools({"defaultTools": tools})["defaultTools"], tools)

    def test_compaction_has_output_and_recovery_headroom(self) -> None:
        model = config.MODELS / "Ternary-Bonsai-2-27B-PTQ1_0.gguf"
        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary).resolve()
            with (
                patch.object(config, "PI_DATA", data),
                patch.object(launch_pi, "git_bash", return_value=Path("C:/Program Files/Git/bin/bash.exe")),
            ):
                launch_pi.configure(model, None, 49152)
            settings = json.loads((data / "settings.json").read_text(encoding="utf-8"))
            provider = json.loads((data / "models.json").read_text(encoding="utf-8"))
            agent_rules = (data / "AGENTS.md").read_text(encoding="utf-8")
        self.assertEqual(settings["selfUpdateCommand"][-3:],
                         [str(launch_pi.ROOT / "scripts/install_pi.ps1"), "-PiVersion", "{version}"])
        self.assertEqual(settings["compaction"]["reserveTokens"], 14336)
        self.assertEqual(settings["compaction"]["keepRecentTokens"], 4096)
        self.assertEqual(settings["tuiMode"], "regular")
        self.assertEqual(settings["defaultThinkingLevel"], "off")
        self.assertEqual(
            settings["thinkingBudgets"],
            {"minimal": 768, "low": 1536, "medium": 3072, "high": 6144},
        )
        self.assertFalse(settings["hideThinkingBlock"])
        self.assertNotIn("npm:pi-mcp-extension", settings["packages"])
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


class ConfigMigrationTests(unittest.TestCase):
    def test_legacy_upgrade_and_future_version_guard(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "prefs.json"
            path.write_text('{"language":"en"}')
            config.write_settings(path, config.read_settings(path))
            self.assertEqual(config.read_settings(path), {"language": "en"})
            path.write_text('{"schema":99}')
            with self.assertRaises(ValueError):
                config.read_settings(path)

    def test_native_launch_never_scans_node_modules(self):
        from piharness.launcher import ensure_runtime
        with patch.object(api, "find_node_runtime") as scan:
            ensure_runtime("3")
            ensure_runtime("4")
            scan.assert_not_called()

    def test_portable_node_fast_path(self):
        from piharness.runtime import find_node_runtime
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "NODE_DIR", Path(tmp)):
            folder = Path(tmp) / f"node-v{config.NODE_VERSION}-win-x64"
            for name in ("node.exe", "npm.cmd", "node_modules/npm/bin/npm-cli.js"):
                file = folder / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.touch()
            with patch.object(Path, "rglob", return_value=iter(())):
                self.assertEqual(find_node_runtime()[0], (folder / "node.exe").resolve())

    def test_failed_atomic_replace_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "settings.json"
            path.write_bytes(b"old")
            with patch.object(Path, "replace", side_effect=PermissionError), self.assertRaises(PermissionError):
                config.write_settings(path, {"new": True})
            self.assertEqual(path.read_bytes(), b"old")
            self.assertEqual(list(path.parent.iterdir()), [path])
