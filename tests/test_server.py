from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import services as server


class ServerTests(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.model = self.folder / "demo.gguf"
        self.model.touch()
        self.process = Mock(pid=41)
        self.process.poll.return_value = None
        for key, value in {"LOGS": self.folder, "cuda_llama": Mock(return_value="server"),
                           "context_size": Mock(return_value=8192), "port_open": Mock(return_value=False)}.items():
            stack.enter_context(patch.object(server.platform, key, value))
        stack.enter_context(patch.object(server.subprocess, "Popen", return_value=self.process))
        stack.enter_context(patch.object(server.planning, "pressure", return_value=1024))
        stack.enter_context(patch.object(server, "stop_owned_server"))
        stack.enter_context(patch.object(server, "healthy", side_effect=[False, True]))
        self.addCleanup(server.cleanup)

    def test_reject_unexpected_vision(self):
        with patch.object(server, "active_state", return_value=(self.model, (True, 8192))):
            with self.assertRaisesRegex(RuntimeError, "unexpected model"):
                server.start_selected_server(self.model, None)

        self.process.terminate.assert_called_once()

    def test_accept_verified_listener(self):
        with patch.object(server, "active_state", return_value=(self.model, (False, 8192))), \
                patch.object(server, "check_listener", return_value=True):
            self.assertEqual(server.start_selected_server(self.model, None), 8192)

    def test_background_sleeps_without_starting_a_client(self):
        with patch.dict("os.environ", PIHARNESS_MODE="7", PIHARNESS_IDLE_SECONDS="600", LLAMA_ARG_CACHE_RAM="0"), \
                patch.object(server, "active_state", return_value=(self.model, (False, 8192))), \
                patch.object(server, "check_listener", return_value=True):
            server.start_selected_server(self.model, None)
            command = server.subprocess.Popen.call_args.args[0]
            self.assertEqual(command[command.index("--sleep-idle-seconds")+1], "600")
            self.assertEqual(server.subprocess.Popen.call_args.kwargs["env"]["LLAMA_ARG_CACHE_RAM"], "0")
            self.assertEqual(server.subprocess.Popen.call_args.kwargs["creationflags"], server.platform.CREATE_NO_WINDOW)
            state = server.read_settings(self.folder / "listener.json")
            self.assertEqual(server.planning.InferencePolicy.saved(state).idle_seconds, 600)

    def test_background_never_replaces_a_different_listener(self):
        with patch.dict("os.environ", PIHARNESS_MODE="6"), patch.object(server, "healthy", return_value=True):
            with self.assertRaisesRegex(RuntimeError, "Another configuration"):
                server.start_selected_server(self.model, None)
            server.stop_owned_server.assert_not_called()
            server.subprocess.Popen.assert_not_called()

    def test_no_retry_on_corrupt_model(self):
        self.process.poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, "Model load failed"):
            server.start_selected_server(self.model, None)
        server.subprocess.Popen.assert_called_once()

    def test_failed_proxy_start_reaps_only_new_child(self):
        with patch.object(server.platform, "wait_http", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                server.ensure_proxy()
        self.process.terminate.assert_called_once()

    def test_benchmark_recommends_largest_near_fastest_window(self):
        from piharness import benchmark
        with patch.object(benchmark, "profile_path", return_value=self.folder / "profile.json"), \
                patch.object(benchmark, "measure", side_effect=[{"context": 4096, "tokens_s": 10},
                                                               {"context": 8192, "tokens_s": 9.5}]):
            self.assertEqual(benchmark.run(self.model, None)["recommended"], 8192)

    def test_timeout_cleans_up(self):
        with patch.object(server.time, "monotonic", side_effect=[0, 301]):
            with self.assertRaises(TimeoutError):
                server.start_selected_server(self.model, None)
        self.process.terminate.assert_called_once()

    def test_recompute_context_after_releasing_previous_model(self):
        with patch.object(server, "healthy", return_value=True), \
                patch.object(server, "active_state", return_value=(self.model, (False, 16384))), \
                patch.object(server, "check_listener", return_value=True), \
                patch.object(server.platform, "recommended_context_size", return_value=16384), \
                patch.dict(server.os.environ, PIHARNESS_AUTO_CTX="1"):
            self.assertEqual(server.start_selected_server(self.model, None), 16384)
            server.stop_owned_server.assert_called_once()

    def test_retry_smaller_context_on_allocation_failure(self):
        attempts = []

        def spawn(command, **kwargs):
            attempts.append(command[command.index("--ctx-size") + 1])
            if len(attempts) <= 3:
                kwargs["stdout"].write("CUDA out of memory")
                kwargs["stdout"].flush()
                return Mock(poll=Mock(return_value=1))
            return self.process

        server.subprocess.Popen.side_effect = spawn
        with patch.object(server, "active_state", return_value=(self.model, (False, 4096))), \
                patch.object(server, "check_listener", return_value=True), \
                patch.object(server.time, "sleep"), patch.dict(server.os.environ, PIHARNESS_AUTO_CTX="1"):
            self.assertEqual(server.start_selected_server(self.model, None), 4096)
        self.assertEqual(attempts, ["8192", "8192", "8192", "4096"])

    def test_benchmark_median_resists_outlier(self):
        from piharness.benchmark import summarize
        samples = [dict(tokens_s=n, first_token_s=1) for n in (5, 6, 300)]
        self.assertEqual(summarize(samples)["tokens_s"], 6)
        self.assertIsNone(summarize(samples)["prompt_tokens_s"])

    def test_exclusive_transition(self):
        from piharness.lifecycle import transition
        with transition(self.folder), self.assertRaises((RuntimeError, OSError)):
            with transition(self.folder):
                self.fail("concurrent start")

    def test_recommendation_accounts_for_long_prompts_and_headroom(self):
        from piharness.benchmark import recommend
        rows = [{"context": 4096, "tokens_s": 12}, {"context": 8192, "tokens_s": 14, "free_vram_mb": 90},
                {"context": 16384, "tokens_s": 15, "long": {"tokens_s": 6}}]
        self.assertEqual(recommend(rows), 4096)

    def test_verified_listener_fallback_and_projector(self):
        with patch.object(server.listener, "verified_model", return_value=False) as verify, \
                patch.object(server.subprocess, "run", return_value=Mock(returncode=0)) as run:
            self.assertFalse(server.check_listener(41, None))
            run.assert_not_called()
            verify.return_value = None
            self.assertTrue(server.check_listener(41, None))
            self.assertTrue(server.check_listener(41, self.model))
            self.assertIn("-Projector", run.call_args.args[0])
            self.assertEqual(run.call_count, 2)

    def test_probe_uses_short_connect_and_separate_read_timeout(self):
        with patch.object(server.http.client, "HTTPConnection") as factory:
            connection = factory.return_value
            connection.getresponse.return_value.status = 503
            self.assertIsNone(server._probe("/health"))
            self.assertLess(factory.call_args.kwargs["timeout"], .5)
            connection.sock.settimeout.assert_called_once_with(2)
            connection.close.assert_called_once()

    def test_fast_profile_reuses_warm_window_despite_lower_free_vram(self):
        state = self.folder / "listener.json"
        state.write_text('{"pid":41, "requested":8192, "actual":8192, "plan":"fast", "kv":"auto"}')
        with patch.object(server, "healthy", return_value=True), \
                patch.object(server, "active_state", return_value=(self.model, (False, 8192))), \
                patch.object(server, "check_listener", return_value=True), \
                patch.object(server.platform, "context_size", return_value=4096), \
                patch.dict(server.os.environ, PIHARNESS_PLANNED_PROFILE="fast", CTX_SIZE="4096"):
            self.assertEqual(server.start_selected_server(self.model, None), 8192)
            server.stop_owned_server.assert_not_called()
            server.subprocess.Popen.assert_not_called()

    def test_pressure_fallback_keeps_manual_window(self):
        plans = server.planning.load_attempts(8192, False, -200, "full GPU")
        self.assertTrue(all(target and ctx == 8192 for _, target, ctx in plans))
        with patch.dict(server.os.environ, {}, clear=True):
            self.assertEqual(server.planning.InferencePolicy.current().microbatch_args(100), ["--ubatch-size", "128"])
            self.assertEqual(server.planning.InferencePolicy.current().microbatch_args(500), ["--ubatch-size", "256"])
            self.assertEqual(server.planning.InferencePolicy.current().microbatch_args(1000), [])
            server.os.environ["LLAMA_ARG_UBATCH"] = "64"
            self.assertEqual(server.planning.InferencePolicy.current().microbatch_args(100), [])

    def test_launch_persists_profile_identity(self):
        import json
        with patch.object(server, "active_state", return_value=(self.model, (False, 8192))), \
                patch.object(server, "check_listener", return_value=True), \
                patch.dict(server.os.environ, PIHARNESS_PLANNED_PROFILE="fast"):
            server.start_selected_server(self.model, None)
            self.assertEqual(json.loads((self.folder / "listener.json").read_text())["plan"], "fast")

    def test_prefer_stable_memory_over_a_transient_peak(self):
        from piharness import benchmark
        rows = [{"context": 4096, "tokens_s": 12, "minimum_free_vram_mb": 700},
                {"context": 8192, "tokens_s": 15, "minimum_free_vram_mb": 50, "free_vram_mb": 800}]
        self.assertEqual(benchmark.recommend(rows), 4096)
        options = benchmark.runtime_options(["server", "--ubatch-size", "128", "--n-gpu-layers", "auto"])
        self.assertEqual(options["ubatch"], "128")
        self.assertEqual(options["gpu_layers"], "auto")

    def test_benchmark_owns_model_through_sampling_and_cleans_up_on_error(self):
        with patch.object(server, "active_state", return_value=(self.model, (False, 8192))), \
                patch.object(server, "check_listener", return_value=True):
            with self.assertRaisesRegex(ValueError, "abort"):
                with server.benchmark_server(self.model, None, 8192) as (ctx, process):
                    self.assertEqual((ctx, process), (8192, self.process))
                    with self.assertRaises((RuntimeError, OSError)):
                        server.start_selected_server(self.model, None)
                    self.process.terminate.assert_not_called()
                    raise ValueError("abort")
        self.process.terminate.assert_called_once()

    def test_interrupted_benchmark_rejects_measurements(self):
        with patch.object(server, "active_state", return_value=(self.model, (False, 8192))), \
                patch.object(server, "check_listener", side_effect=[True, False]), \
                self.assertRaisesRegex(RuntimeError, "listener changed"):
            with server.benchmark_server(self.model, None, 8192):
                pass
        self.process.terminate.assert_called_once()


    def test_profile_change_replans_even_at_the_same_window(self):
        state = self.folder / "listener.json"
        state.write_text('{"pid":41,"requested":4096,"actual":4096,"plan":"low"}')
        with patch.object(server, "healthy", return_value=True), \
                patch.object(server, "active_state", side_effect=[(self.model, (False, 4096)), (self.model, (False, 8192))]), \
                patch.object(server, "check_listener", return_value=True), \
                patch.object(server.platform, "context_size", return_value=4096), \
                patch.object(server.planning, "automatic_context", return_value=8192), \
                patch.dict(server.os.environ, PIHARNESS_PLANNED_PROFILE="balanced", PIHARNESS_AUTO_CTX="1"):
            self.assertEqual(server.start_selected_server(self.model, None), 8192)
            server.stop_owned_server.assert_called_once()
            server.subprocess.Popen.assert_called_once()

    def test_restart_keeps_context_and_explicit_batch_without_mutating_environment(self):
        import json
        state = self.folder / "listener.json"
        state.write_text(json.dumps({"model": str(self.model), "pid": 41, "requested": 8192,
                                     "actual": 4096, "plan": "balanced", "ubatch": "64"}))
        with patch.object(server, "active_state", return_value=(self.model, (False, 4096))), \
                patch.object(server, "check_listener", return_value=True), patch.object(server.subprocess, "run"), \
                patch.dict(server.os.environ, CTX_SIZE="16384", LLAMA_ARG_UBATCH="512"):
            with self.assertRaisesRegex(RuntimeError, "changed before restart"):
                server.restart(42)
            server.subprocess.run.assert_not_called()
            server.restart(41)
            self.assertEqual(server.os.environ["CTX_SIZE"], "16384")
            self.assertEqual(server.os.environ["LLAMA_ARG_UBATCH"], "512")
            self.assertEqual(server.subprocess.Popen.call_args.kwargs["env"]["LLAMA_ARG_UBATCH"], "64")
            updated = json.loads(state.read_text())
            self.assertEqual((updated["plan"], updated["requested"], updated["actual"]), ("balanced", 8192, 4096))

    def test_explicit_batch_change_disables_warm_reuse(self):
        state = self.folder / "listener.json"
        state.write_text('{"pid":41,"requested":8192,"actual":8192,"ubatch":"128"}')
        with patch.object(server, "healthy", return_value=True), \
                patch.object(server, "active_state", return_value=(self.model, (False, 8192))), \
                patch.object(server, "check_listener", return_value=True), \
                patch.dict(server.os.environ, CTX_SIZE="8192", LLAMA_ARG_UBATCH="64"):
            server.start_selected_server(self.model, None)
            server.stop_owned_server.assert_called_once()
            self.assertEqual(server.subprocess.Popen.call_args.kwargs["env"]["LLAMA_ARG_UBATCH"], "64")

    def test_invalid_batch_does_not_interrupt_the_active_model(self):
        with patch.object(server, "healthy", return_value=True), \
                patch.dict(server.os.environ, LLAMA_ARG_UBATCH="invalid"), self.assertRaises(ValueError):
            server.start_selected_server(self.model, None)
        server.stop_owned_server.assert_not_called()

    def test_host_prompt_cache_scales_with_available_memory(self):
        with patch.dict(server.os.environ, {}, clear=True), \
                patch.object(server.planning.hardware, "system_memory") as memory:
            for available, total, limit in [(0, 0, None), (490, 8192, "0"), (2200, 16384, "512"),
                                            (4096, 16384, "1024"), (45000, 65536, "8192")]:
                memory.return_value = available, total
                policy = server.planning.InferencePolicy.current()
                self.assertEqual(policy.environment().get("LLAMA_ARG_CACHE_RAM"), limit)
            server.os.environ["PIHARNESS_PROFILE"] = "low"
            self.assertEqual(server.planning.InferencePolicy.current().prompt_cache_mb(), "512")

    def test_explicit_cache_limit_survives_restart_and_skips_probe(self):
        with patch.object(server.planning.hardware, "system_memory") as memory:
            for value in ("-1", "0", "1500"):
                with patch.dict(server.os.environ, LLAMA_ARG_CACHE_RAM=value):
                    policy = server.planning.InferencePolicy.current()
                    self.assertEqual(policy.environment()["LLAMA_ARG_CACHE_RAM"], value)
                    self.assertEqual(server.planning.InferencePolicy.saved(server.asdict(policy)), policy)
            memory.assert_not_called()
            with patch.dict(server.os.environ, LLAMA_ARG_CACHE_RAM="-2"), self.assertRaises(ValueError):
                server.planning.InferencePolicy.current()

    def test_full_offload_retried_after_memory_recovers_or_batch_changes(self):
        preferred = server.planning.preferred_fit
        cached = {"profile": "safe fallback", "headroom_mb": 150, "ubatch": "128"}
        self.assertEqual(preferred(cached, 300, "128"), "safe fallback")
        self.assertIsNone(preferred(cached, 662, "128"))
        self.assertIsNone(preferred(cached, 200, "256"))
        self.assertIsNone(preferred(cached, None, "128"))
        self.assertIsNone(preferred({"profile": "safe fallback"}, 2048, None))

    def test_context_probe_requires_both_retrieval_and_actual_fill(self):
        import check_context
        from contextlib import nullcontext
        process = Mock(args=["llama-server.exe"])
        for used, answer, passed in [(65177, "738291", True), (40, "738291", False), (65177, "999999", False)]:
            replies = [{"tokens": [1]}, {"tokens": [2, 3]}, {"content": "padded"},
                       {"usage": {"prompt_tokens": used}, "choices": [{"message": {"content": answer}}], "timings": {}}]
            with patch.object(server, "benchmark_server", return_value=nullcontext((65536, process))), \
                    patch.object(check_context, "post", side_effect=replies), \
                    patch.object(check_context.random, "randrange", return_value=738291):
                self.assertEqual(check_context.check(self.model, 65536, True), passed)

    def test_large_auto_windows_can_recover_down_to_4k(self):
        attempts = server.planning.load_attempts(65536, True, 800)
        self.assertEqual([ctx for _, _, ctx in attempts], [65536] * 3 + [k * 1024 for k in (56, 48, 40, 32, 24, 16, 8, 4)])
        self.assertTrue(all(target == server.platform.GPU_FIT_FALLBACK_TARGET_MB
                            for _, target, _ in attempts[3:]))
        self.assertEqual([ctx for _, _, ctx in server.planning.load_attempts(5120, True, -20)], [5120, 5120, 4096])
        self.assertEqual([ctx for _, _, ctx in server.planning.load_attempts(65536, False, -20)], [65536, 65536])
