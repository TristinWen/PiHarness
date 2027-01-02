"""CPU-only inference policy checks. All probes, process launches and HTTP calls are mocked."""
from contextlib import nullcontext, redirect_stdout
from io import BytesIO, StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import api, benchmark, config, gguf, hardware, memory, planning, services


class InferencePolicyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.model = self.root / "demo.gguf"
        self.binary = self.root / "llama-server.exe"
        self.model.touch()
        self.binary.touch()
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(patch.dict(os.environ, {"PIHARNESS_KV_CACHE": "auto"}, clear=True))
        self.enterContext(patch.object(config, "PRISM_LLAMA_DIR", self.root))
        self.enterContext(patch.multiple(api, LOCAL=self.root, LOGS=self.root / "logs",
                                         PRISM_LLAMA_DIR=self.root, port_open=Mock(return_value=False)))
        self.enterContext(patch.object(services.subprocess, "Popen", side_effect=AssertionError("Unexpected child")))
        self.http = self.enterContext(patch.object(benchmark.urllib.request, "urlopen",
                                                   side_effect=AssertionError("Unexpected HTTP")))
        self.enterContext(patch.object(hardware, "gpu_memory", return_value=(4096, 8192)))
        self.enterContext(patch.object(hardware, "system_memory", return_value=(8192, 16384)))
        self.enterContext(patch.object(gguf, "weight_bytes", return_value=512 * 1024**2))
        metadata = (32768, 18 * 8192)
        for module in (gguf, api):
            self.enterContext(patch.object(module, "_model_context_limit", return_value=metadata))

    def test_qwen4_uses_separate_cuda_runtime_even_if_renamed(self):
        from piharness import runtime
        folder = self.root / "qwen4"
        folder.mkdir()
        with patch.multiple(config, PRISM_LLAMA_DIR=self.root, QWEN_LLAMA_DIR=folder), \
                patch.object(gguf, "gguf_context_metadata") as metadata:
            (self.root / "ggml-cuda.dll").touch()
            metadata.return_value = {"general.architecture": "qwen4exp"}
            with self.assertRaisesRegex(RuntimeError, "qwen4 tokenizer"):
                runtime.cuda_llama(self.model)
            for name in ("llama-server.exe", "llama-cli.exe", "ggml-cuda.dll"):
                (folder / name).touch()
            self.assertEqual(runtime.cuda_llama(self.model), folder / "llama-server.exe")
            self.assertEqual(runtime.llama_executable("llama-cli.exe", self.model), folder / "llama-cli.exe")
            profile = planning.profile_path(self.model, None)
            metadata.return_value = {"general.architecture": "qwen35"}
            self.assertEqual(runtime.cuda_llama(self.model), self.binary)
            self.assertNotEqual(profile, planning.profile_path(self.model, None))

    def test_hybrid_cache_rounds_separate_k_and_v_rows_and_keeps_ambiguous_layers(self):
        metadata = {"m.block_count": 3, "m.attention.head_count_kv": (1, 4, 2),
                    "m.attention.key_length": (33, 64, 57), "m.attention.value_length": (1, 64, 17),
                    "_recurrent_layers": (1,), "_attention_layers": (0, 2)}
        # Layer 0 needs 2+1 blocks, layer 2 needs 4+2. Layer 1 is recurrent only.
        q4 = gguf._kv_bytes_per_token(metadata, "m.")
        self.assertEqual(q4, 9 * 18 * 1.25)
        self.assertEqual(memory.kv_bytes(q4, "q8_0"), 9 * 34 * 1.25)
        self.assertEqual(memory.kv_bytes(q4, "f16"), 9 * 64 * 1.25)
        for layers in ((0,), (0, 1, 2)):
            metadata["_attention_layers"] = layers
            self.assertEqual(gguf._kv_bytes_per_token(metadata, "m."), 25 * 18 * 1.25)

    def test_long_prefill_limits_scratch_space_without_overriding_user_batch(self):
        args = (self.model, None, 65536, 900)
        policy = planning.InferencePolicy(None, False, None, None)
        self.assertEqual(policy.server_batch_args(*args, benchmark=True), ["--ubatch-size", "256"])
        manual = planning.InferencePolicy(None, False, "64", None)
        self.assertEqual(manual.server_batch_args(*args, benchmark=True), [])

    def test_long_windows_above_64k_require_estimated_space(self):
        with patch.dict(os.environ, PIHARNESS_PROFILE="long"), patch.object(
            api, "_model_context_limit", return_value=(262144, 11520)
        ):
            for budget, target in ((32, 64), (67, 64), (100, 96), (164, 128)):
                with patch.object(api, "recommended_context_size", return_value=budget * 1024):
                    self.assertEqual(planning.automatic_context(self.model, None), target * 1024)

    def test_auto_kv_keeps_compute_reserve_and_distinguishes_zero_from_unknown_vram(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(planning.InferencePolicy.current().kv, "auto")
            self.assertEqual(planning.InferencePolicy.saved({}).kv, "q4_0")
        # 512 MiB weights + 1088 MiB Q8 KV + 768 MiB compute reserve.
        for free, expected in ((2368, "q8_0"), (2367, "q4_0"), (0, "q4_0")):
            with self.subTest(free=free):
                self.assertEqual(memory.select_kv(self.model, None, 4096, "auto", gpu=(free, 8192)), expected)
        self.assertIsNone(planning.pressure(self.model, None, 4096, gpu=(0, 0)))
        remaining = planning.pressure(self.model, None, 4096, gpu=(0, 8192))
        self.assertEqual(remaining, -1088)
        self.assertTrue(all(target is not None for _, target, _ in planning.load_attempts(4096, True, remaining)))

    def test_profile_identity_includes_all_shards_libraries_and_inference_options(self):
        model = self.root / "demo-00001-of-00002.gguf"
        other = self.root / "demo-00002-of-00002.gguf"
        model.touch()
        other.touch()
        original = planning.profile_path(model, None)
        with patch.dict(os.environ, PIHARNESS_PROFILE="measured"):
            self.assertEqual(planning.profile_path(model, None), original)
        for key, value in (("PIHARNESS_KV_CACHE", "f16"), ("PIHARNESS_SPECULATIVE", "ngram"),
                           ("LLAMA_ARG_UBATCH", "128"), ("LLAMA_ARG_CACHE_RAM", "0")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                self.assertNotEqual(planning.profile_path(model, None), original)
        other.write_bytes(b"changed shard")
        updated = planning.profile_path(model, None)
        self.assertNotEqual(updated, original)
        (self.root / "ggml-cuda.dll").touch()
        self.assertNotEqual(planning.profile_path(model, None), updated)

    def test_auto_kv_retries_compact_cache_before_offloading_and_remembers_success(self):
        launches = []

        def spawn(args, **kwargs):
            launches.append(benchmark.runtime_options(args))
            if len(launches) == 1:
                kwargs["stdout"].write("CUDA out of memory")
                kwargs["stdout"].flush()
                return Mock(poll=Mock(return_value=1))
            return Mock(pid=77, poll=Mock(return_value=None))

        with patch.object(services, "_preflight", return_value=(self.binary, [])), \
                patch.object(services, "healthy", side_effect=[False, True, False, True]), \
                patch.object(services, "check_listener", return_value=True), \
                patch.object(services, "active_state", return_value=(self.model, (False, 4096))), \
                patch.object(services, "server_process", None), patch.object(services, "server_log", None), \
                patch.object(services.lifecycle, "event"), patch.object(services.time, "sleep"), \
                patch.object(services.subprocess, "Popen", side_effect=spawn), \
                patch.dict(os.environ, CTX_SIZE="4096"):
            for _ in range(2):
                try:
                    self.assertEqual(services._start(self.model, None, None), 4096)
                finally:
                    services.cleanup()
        self.assertEqual([(r["gpu_layers"], r["kv"]) for r in launches],
                         [("all", "q8_0"), ("all", "q4_0"), ("all", "q4_0")])

    def test_low_ram_streams_only_full_gpu_loads_and_respects_user_options(self):
        key = "LLAMA_ARG_LOAD_MODE"
        for available, total, expected in ((3200, 16384, "none"), (8192, 16384, None), (0, 0, None)):
            with self.subTest(available=available), patch.object(hardware, "system_memory", return_value=(available, total)):
                env = {"LLAMA_ARG_CACHE_RAM": "512"}
                chosen = planning.full_gpu_environment(env, self.model, None)
                self.assertEqual(chosen.get(key), expected)
                self.assertNotIn(key, env)
                self.assertEqual(chosen["LLAMA_ARG_CACHE_RAM"], "512")
                for override in ({key: "mmap"}, {"LLAMA_ARG_MMAP": "1"}, {"LLAMA_ARG_DIO": "1"},
                                 {"LLAMA_ARG_MLOCK": "1"}):
                    self.assertEqual(planning.full_gpu_environment(dict(override), self.model, None), override)

    def test_low_ram_loading_option_is_not_inherited_by_cpu_offload_retry(self):
        modes = []

        def spawn(args, **kwargs):
            modes.append(kwargs["env"].get("LLAMA_ARG_LOAD_MODE"))
            if len(modes) == 1:
                kwargs["stdout"].write("CUDA out of memory")
                kwargs["stdout"].flush()
                return Mock(poll=Mock(return_value=1))
            return Mock(pid=77, poll=Mock(return_value=None))

        with patch.dict(os.environ, PIHARNESS_KV_CACHE="q4_0"), \
                patch.object(hardware, "system_memory", return_value=(2048, 16384)), \
                patch.object(services, "_preflight", return_value=(self.binary, [])), \
                patch.object(services, "healthy", side_effect=[False, True]), \
                patch.object(services, "check_listener", return_value=True), \
                patch.object(services, "active_state", return_value=(self.model, (False, 4096))), \
                patch.object(services, "server_process", None), patch.object(services.time, "sleep"), \
                patch.object(services.subprocess, "Popen", side_effect=spawn):
            with services.benchmark_server(self.model, None, 4096):
                self.assertEqual(modes, ["none", None])
        self.assertNotIn("LLAMA_ARG_LOAD_MODE", os.environ)

    def test_stream_requires_visible_tokens_finite_speed_and_explicit_end(self):
        self.http.side_effect = None
        for text, speed, done in (("", 12, True), ("ok", 0, True), ("ok", float("nan"), True),
                                  ("ok", float("inf"), True), ("ok", True, True), ("ok", 12, False)):
            payload = {"choices": [{"delta": {"content": text}}], "timings": {"predicted_per_second": speed}}
            self.http.return_value = BytesIO(b"data:" + json.dumps(payload).encode() + b"\n" +
                                             (b"data: [DONE]\n" if done else b""))
            with self.subTest(speed=speed, done=done), self.assertRaises(RuntimeError):
                benchmark.sample(self.model, "question")

    def test_auto_kv_benchmark_records_headroom_for_actual_fallback_precision(self):
        process = Mock(args=["server", *memory.llama_full_gpu_args(precision="q4_0")])
        with patch.object(services, "benchmark_server", return_value=nullcontext((4096, process))), \
                patch.object(benchmark, "sample", return_value={"tokens_s": 20, "first_token_s": 0.2}), \
                patch.object(benchmark, "context_prompt", return_value="context"), \
                patch.object(api, "gpu_free_memory_mb", return_value=1024), \
                patch.object(api, "available_system_memory_mb", return_value=8192):
            result = benchmark.measure(self.model, None, 4096)
        # The selected Q8 plan failed at load time. Its estimate differs by 512 MiB,
        # enough for server_batch_args to reject the otherwise compatible tuning.
        self.assertEqual(result["runtime"]["kv"], "q4_0")
        self.assertEqual(result["headroom_mb"], 4096 - 512 - 576)

    def test_partial_runs_and_unstable_memory_leave_existing_profile_untouched(self):
        path = planning.profile_path(self.model, None)
        path.parent.mkdir()
        previous = b'{"recommended": 2048}'
        path.write_bytes(previous)
        small = {"context": 4096, "tokens_s": 12, "initial_free_vram_mb": 4096}
        large = dict(small, context=8192)
        for rows in ([small, RuntimeError("interrupted")],
                     [small, dict(large, initial_free_vram_mb=3584)],
                     [dict(small, minimum_free_vram_mb=255), dict(large, free_ram_mb=767)]):
            with self.subTest(rows=rows), patch.object(api, "context_size", return_value=8192), \
                    patch.object(benchmark, "measure", side_effect=rows):
                self.assertFalse(benchmark.run(self.model, None)["saved"])
                self.assertEqual(path.read_bytes(), previous)

    def test_first_calibration_never_publishes_a_profile_without_memory_reserves(self):
        path = planning.profile_path(self.model, None)
        for reading in ({"minimum_free_vram_mb": 255}, {"free_ram_mb": 657}):
            row = {"context": 4096, "tokens_s": 30, **reading}
            with self.subTest(reading=reading), patch.object(api, "context_size", return_value=4096), \
                    patch.object(benchmark, "measure", return_value=row), \
                    patch.object(benchmark, "tune_batch", return_value=None) as tune:
                result = benchmark.run(self.model, None)
                self.assertFalse(result.get("saved", True))
                self.assertFalse(path.exists())
                tune.assert_not_called()

    def test_calibration_keeps_memory_lows_even_when_the_last_sample_recovers(self):
        from threading import Event
        observed = Event()

        def ram():
            observed.set()
            return 657, 16384

        def sample(*args):
            self.assertTrue(observed.wait(2), "No RAM sample during inference")
            return {"tokens_s": 20}

        with patch.object(services, "benchmark_server", return_value=nullcontext((4096, Mock(args=[])))), \
                patch.object(benchmark, "sample", side_effect=sample), \
                patch.object(benchmark, "context_prompt", return_value="context"), \
                patch.object(hardware, "system_memory", side_effect=ram), \
                patch.object(api, "gpu_free_memory_mb", return_value=1024), \
                patch.object(api, "available_system_memory_mb", return_value=2048):
            row = benchmark.measure(self.model, None, 4096)
        self.assertEqual(row["free_ram_mb"], 2048)
        self.assertEqual(row["minimum_free_ram_mb"], 657)
        self.assertEqual(row["peak_vram_mb"], 8192 - 1024)
        self.assertFalse(benchmark.has_headroom(row))

    def test_runtime_replacement_during_sampling_publishes_neither_profile(self):
        original = planning.profile_path(self.model, None)

        def changed_runtime(model, projector, context):
            self.binary.write_bytes(b"updated")
            return {"context": context, "tokens_s": 18}

        with patch.object(api, "context_size", return_value=2048), \
                patch.object(benchmark, "measure", side_effect=changed_runtime), \
                self.assertRaisesRegex(RuntimeError, "runtime changed"):
            benchmark.run(self.model, None)
        self.assertFalse(original.exists())
        self.assertFalse(planning.profile_path(self.model, None).exists())

    def test_apply_only_comparable_batch_trials_and_reject_stale_measurements(self):
        runtime = benchmark.runtime_options(["server", *memory.llama_full_gpu_args(precision="q8_0")])
        baseline = {"context": 8192, "headroom_mb": 1500, "tokens_s": 20, "runtime": runtime}
        # A faster trial that changed layer placement is not a valid comparison.
        invalid = dict(baseline, tokens_s=50, runtime=dict(runtime, gpu_layers="auto", ubatch="128"))
        valid = dict(baseline, tokens_s=23, runtime=dict(runtime, ubatch="256"))
        with patch.object(benchmark, "measure", side_effect=[invalid, valid]):
            tuning = benchmark.tune_batch(self.model, None, baseline)
        self.assertEqual(tuning["ubatch"], "256")
        self.assertEqual(tuning["trials"], [valid])
        path = planning.profile_path(self.model, None)
        path.parent.mkdir()
        path.write_text(json.dumps({"batch_tuning": tuning}), encoding="utf8")
        policy = planning.InferencePolicy.current()
        for ctx, precision, headroom, expected in (
            (8192, "q8_0", 2011, ["--ubatch-size", "256"]),
            (8192, "q8_0", 2012, []),
            (8192, "q4_0", 1500, []),
            (4096, "q8_0", 1500, []),
            (8192, "q8_0", 170, ["--ubatch-size", "128"]),
        ):
            with self.subTest(context=ctx, precision=precision, headroom=headroom):
                args = policy.server_batch_args(self.model, None, ctx, headroom, precision=precision)
                self.assertEqual(args, expected)

    def test_short_manual_benchmark_round_trips_to_measured_profile(self):
        with patch.object(api, "context_size", return_value=2048), \
                patch.object(benchmark, "measure", return_value={"context": 2048, "tokens_s": 14}) as measure:
            benchmark.run(self.model, None)
            measure.assert_called_once_with(self.model, None, 2048)
        with patch.dict(os.environ, PIHARNESS_PROFILE="measured"), \
                patch.object(api, "recommended_context_size", return_value=8192):
            self.assertEqual(planning.automatic_context(self.model, None), 2048)
