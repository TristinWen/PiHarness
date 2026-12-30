import gc
import os
from pathlib import Path
import sys
import tempfile
from threading import Thread
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import desktop_runtime as backend, config, tasks
from piharness.launcher import LaunchPlan


class DesktopTests(unittest.TestCase):
    def setUp(self):
        # Cleanups are LIFO. Collect Tk reference cycles on this thread *after*
        # destroy() and the patches holding widget callbacks have been released.
        self.addCleanup(gc.collect)
        self.workers = []

        def track_worker(*args, **kwargs):
            worker = Thread(*args, **kwargs)
            self.workers.append(worker)
            return worker

        self.enterContext(patch.object(tasks, "Thread", track_worker))
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.model = self.folder / "example.gguf"
        self.model.touch()
        self.enterContext(patch.object(config, "MODELS", self.folder))
        self.enterContext(patch.object(config, "LOCAL", self.folder / "local"))
        self.enterContext(patch.object(backend, "PREFERENCES", self.folder / "desktop.json"))
        self.enterContext(patch.dict(os.environ, PIHARNESS_WORKSPACE=str(self.folder), CTX_SIZE="8192"))

    def tearDown(self):
        # A result can reach Tk's queue just before its worker returns.
        for worker in self.workers:
            worker.join(timeout=5)
            self.assertFalse(worker.is_alive(), f"Desktop worker still running: {worker.name}")

    def test_streaming_and_cancellation(self):
        from piharness.engines import decode_stream
        data = [b'data: {"choices":[{"delta":{"content":"Hi"}}]}', b'data: [DONE]']
        chunks = []
        self.assertEqual(decode_stream(data, chunks.append, lambda: False), "Hi")
        self.assertEqual(chunks, ["Hi"])
        with self.assertRaises(InterruptedError):
            decode_stream(data, chunks.append, lambda: True)

    def test_monitor_reads_properties_once(self):
        with patch.object(backend.runtime, "port_open", return_value=True), \
                patch.object(backend.telemetry, "server_stats", return_value=""), \
                patch.object(backend.hardware, "gpu_sample", return_value=((1, 2), [])), \
                patch.object(backend.services, "active_state", return_value=("demo", (True, 8192))) as state:
            self.assertEqual(backend.snapshot()["active"], (True, 8192))
            state.assert_called_once()

    def test_launch_profile_is_child_local(self):
        plan = LaunchPlan(self.model, None, "2")
        profile = next(iter(backend.PROFILES))
        env = backend.launch_environment(plan, self.folder, profile, "")
        self.assertNotIn("CTX_SIZE", env)
        self.assertEqual(os.getenv("CTX_SIZE"), "8192")
        self.assertEqual(env["PIHARNESS_MODE"], "2")
        self.assertEqual(env["PIHARNESS_MODEL"], str(self.model))
        with self.assertRaises(ValueError):
            backend.launch_environment(plan, self.folder, profile, "-1")

    def test_permission_default_requires_confirmation_and_tracks_chat_changes(self):
        from piharness import desktop
        try:
            app = desktop.Center(False)
        except desktop.tk.TclError as exc:
            if "display" in str(exc):
                self.skipTest(str(exc))
            raise
        self.addCleanup(app.destroy)
        app.withdraw()
        app.update_idletasks()
        preference = config.LOCAL / "permission-mode"
        self.assertEqual(app.permission.current(), 1)
        with patch.object(desktop.messagebox, "askyesno", side_effect=[False, True]):
            app.permission.current(2)
            app.change_permission(None)
            self.assertEqual(app.permission.current(), 1)
            self.assertFalse(preference.exists())
            app.permission.current(2)
            app.change_permission(None)
        self.assertEqual(preference.read_text().strip(), "full")
        preference.write_text("readonly\n")
        app.sync_permission()
        self.assertEqual(app.permission.current(), 0)
        preference.write_text("invalid")
        app.sync_permission()
        self.assertEqual(app.permission.current(), 1)

    def test_pinned_model_survives_switches_refresh_and_other_launches(self):
        import launch
        from piharness import desktop, models
        old = self.folder / "Ternary-Bonsai-2-27B-Abliterated-PTQ1_0.gguf"
        new = self.folder / "Ternary-Bonsai-2.5-27B-Uncensored-PTQ1_0.gguf"
        projection = self.folder / "Ternary-Bonsai-2-27B-mmproj-Q8_0.gguf"
        for file in (old, new, projection):
            file.touch()
        backend.PREFERENCES = config.LOCAL / "desktop.json"
        backend.save({"model": str(old), "mode": "Pi Agent CLI", "vision": str(projection), "profile": "long", "context": "32768"})
        try:
            app = desktop.Center(False)
        except desktop.tk.TclError as exc:
            if "display" in str(exc):
                self.skipTest(str(exc))
            raise
        app.withdraw()
        self.addCleanup(app.destroy)

        def select(model):
            app.model_buttons[app.models.index(model)].invoke()
            app.update()
            self.assertEqual(app.current_model, model)

        select(new)
        self.assertEqual(app.projector_paths, [None])
        self.assertEqual(app.ctx.get(), "")
        app.ctx.insert(0, "65536")
        app.pin_model()
        self.assertEqual(models.launch_default(), (new, "65536"))
        self.assertIn("64K", app.banner.itemcget(app.banner.caption, "text"))
        with patch.dict(os.environ, {}, clear=True), patch.object(config, "MANUAL_MODELS", self.folder / "stage"):
            self.assertEqual(models.resolve_models(), (new, None))
        with patch("builtins.input", return_value=""):
            self.assertEqual(launch.choose_model(new), new)
        select(old)
        app.scan()
        app.toggle_language()
        self.assertEqual(app.current_model, old)
        self.assertEqual(app.ctx.get(), "32768")
        self.assertEqual(app.profile_id(), "long")
        self.assertEqual(app.vision.current(), 1)
        with patch.object(backend, "start_console") as start:
            app.launch(False)
            self.assertEqual(start.call_args.args[0]["PIHARNESS_MMPROJ"], str(projection))
        reopened = desktop.Center(False)
        reopened.withdraw()
        reopened.update_idletasks()
        self.addCleanup(reopened.destroy)
        self.assertEqual(reopened.current_model, new)
        self.assertEqual(reopened.ctx.get(), "65536")
        self.assertEqual(reopened.vision.current(), 0)
        self.assertIn("64K", reopened.banner.itemcget(reopened.banner.caption, "text"))
        with patch.object(backend, "start_console") as start:
            reopened.launch(False)
            env = start.call_args.args[0]
            self.assertEqual(env["CTX_SIZE"], "65536")
            self.assertEqual(env["PIHARNESS_MODEL"], str(new))
            self.assertEqual(env["PIHARNESS_MMPROJ"], "")
        new.unlink()
        self.assertEqual(models.launch_default(), (None, ""))
        app.scan()
        self.assertEqual(app.current_model, old)

    def test_model_picker_disambiguates_variants_and_updates_context(self):
        from piharness import desktop
        variants = [self.folder / f"Ternary-Bonsai-2.5-27B-{s}.gguf" for s in ("PTQ1_0", "Q2_0")]
        for model in variants:
            model.touch()
        try:
            app = desktop.Center(False)
        except desktop.tk.TclError as exc:
            if "display" in str(exc):
                self.skipTest(str(exc))
            raise
        self.addCleanup(app.destroy)
        app.withdraw()
        app.update()
        self.assertFalse(app.model_buttons)
        self.assertEqual(app.model.winfo_manager(), "pack")
        app.model.current(app.models.index(variants[1]))
        app.model.event_generate("<<ComboboxSelected>>")
        app.update()
        self.assertEqual(app.current_model, variants[1])
        app.ctx.insert(0, "32768")
        self.assertIn("32K", app.banner.itemcget(app.banner.caption, "text"))
        app.ctx.delete(0, "end")
        self.assertNotIn("32K", app.banner.itemcget(app.banner.caption, "text"))

    def test_tray_status_only_queries_verified_listener(self):
        import tray
        with patch.object(tray.listener, "verified_model", return_value=False) as verified, \
                patch("http.client.HTTPConnection") as connection:
            self.assertIsNone(tray.sleeping(123))
            connection.assert_not_called()
            verified.return_value = True
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'{"is_sleeping":true}'
            self.assertTrue(tray.sleeping(123))
            connection.return_value.request.assert_called_once_with("GET", "/props")
            connection.return_value.close.assert_called_once()

    def test_editor_monitor_waits_for_first_window_and_tolerates_reloads(self):
        from tray import EditorWatch
        watch = EditorWatch()
        for visible in (False, False, False, True, False, False, True, False, None, False, False):
            self.assertFalse(watch.closed(visible))
        self.assertTrue(watch.closed(False))

    def test_background_modes_keep_their_identity_after_language_change(self):
        from piharness import desktop
        backend.save({"language": "zh", "context": "8192"})
        try:
            app = desktop.Center(False)
        except desktop.tk.TclError as exc:
            if "display" in str(exc):
                self.skipTest(str(exc))
            raise
        self.addCleanup(app.destroy)
        app.withdraw()
        app.update()
        self.assertEqual(app.mode.get(), "系统托盘")
        app.toggle_language()
        self.assertEqual(app.mode.get(), "System tray")
        app.close_on_ready.set(False)
        with patch.object(app, "submit", side_effect=lambda key, work, done, notice: done(work())), \
                patch.object(backend, "start_background", return_value="localhost") as start, \
                patch.object(backend, "start_console") as console:
            app.launch(False)
            env = start.call_args.args[0]
            self.assertEqual(env["PIHARNESS_MODE"], "7")
            self.assertEqual(env["PIHARNESS_IDLE_SECONDS"], "0")
            self.assertEqual(env["PIHARNESS_FOLLOW_CODE"], "0")
            app.follow_code.set(True)
            app.sleep_idle.set(True)
            for minutes in ("10", "30", "60"):
                app.idle_minutes.set(minutes)
                app.launch(False)
                self.assertEqual(start.call_args.args[0]["PIHARNESS_IDLE_SECONDS"], str(int(minutes)*60))
            app.mode.set("Background API")
            app.sleep_idle.set(False)
            app.launch(False)
            env = start.call_args.args[0]
            self.assertEqual(env["PIHARNESS_FOLLOW_CODE"], "1")
            self.assertEqual(env["PIHARNESS_MODE"], "6")
            self.assertEqual(env["PIHARNESS_IDLE_SECONDS"], "0")
            self.assertEqual(backend.settings()["mode"], "Background API")
            console.assert_not_called()

    def test_settings_and_workspaces(self):
        backend.save({"workspace": str(self.folder)})
        self.assertEqual(backend.settings()["workspace"], str(self.folder))
        self.assertEqual(config.pi_data_dir(self.folder), config.pi_data_dir())
        backend.PREFERENCES.write_text("{")
        self.assertEqual(backend.settings(), {})

    def test_no_unverified_inference_requests(self):
        with patch.object(backend.runtime, "port_open", return_value=True), \
                patch.object(backend, "service", side_effect=RuntimeError), \
                patch("http.client.HTTPConnection") as http:
            with self.assertRaises(RuntimeError):
                backend.answer("demo", [{"text": "private"}])
            http.assert_not_called()

    def test_switch_language_and_restore_legacy_profile(self):
        try:
            from piharness import desktop
        except ImportError as exc:
            self.skipTest(str(exc))
        backend.save({"profile": "快速 · 8K 以内", "context": "8192", "mode": "Llama Web"})
        try:
            app = desktop.Center(False)
        except desktop.tk.TclError as exc:
            if "display" in str(exc):
                self.skipTest(str(exc))
            raise
        app.withdraw()
        try:
            app.show(3)
            app.query.insert(0, "GPU")
            self.assertEqual(app.heading.cget("text"), "性能记录")
            app.toggle_language()
            app.update()
            self.assertEqual(app.heading.cget("text"), "Benchmarks")
            self.assertEqual(app.query.get(), "GPU")
            self.assertEqual(app.profile.get(), "Fast · Up to 8K")
            self.assertEqual(app.mode.get(), "Llama Web")
            self.assertEqual(app.ctx.get(), "8192")
            self.assertEqual(backend.settings()["profile"], "fast")
            self.assertEqual(backend.settings()["language"], "en")

            def inspect(parent):
                for widget in parent.winfo_children():
                    if "text" in widget.keys():
                        self.assertNotRegex(str(widget.cget("text")), r"[\u3400-\u9fff]")
                    inspect(widget)

            inspect(app)
        finally:
            app.destroy()
        restored = desktop.Center(False)
        self.addCleanup(restored.destroy)
        self.assertEqual(restored.language, "en")
        self.assertEqual(restored.profile_id(), "fast")
        restored.toggle_language()
        self.assertEqual(restored.profile.get(), "快速 · 8K 以内")
        self.assertEqual(restored.language, "zh")

    def test_desktop_navigation_and_document_actions(self):
        try:
            from piharness import desktop
        except ImportError as exc:
            self.skipTest(str(exc))
        try:
            app = desktop.Center(False)
        except desktop.tk.TclError as exc:
            if "display" in str(exc):
                self.skipTest(str(exc))
            raise
        app.withdraw()
        self.addCleanup(app.destroy)
        errors = []
        app.report_callback_exception = lambda *args: errors.append(str(args[1]))
        self.enterContext(patch.object(desktop.messagebox, "showerror", side_effect=lambda *a, **k: errors.append(a)))
        def wait():
            until = time.monotonic() + 8
            while app.busy and time.monotonic() < until:
                app.update()
                time.sleep(.02)
            self.assertFalse(app.busy)
            self.assertFalse(errors)

        for i in [2, 3, 0, 1]:
            app.show(i)
            app.update()
            self.assertEqual(app.current, i)
            wait()
        source = self.folder / "test.md"
        source.write_text("本地知识库 示例", "utf8")
        with patch.object(desktop.filedialog, "askopenfilenames", return_value=[str(source)]):
            app.add_docs()
            wait()
        app.query.insert(0, "知识库")
        app.search()
        wait()
        self.assertIn("test.md", app.results.get("1.0", "end"))
        app.docs.selection_set(app.docs.get_children()[0])
        with patch.object(desktop.messagebox, "askyesno", return_value=True):
            app.remove_doc()
            wait()
        self.assertEqual(app.docs.get_children(), ())
        self.assertTrue(source.exists())
        app.show(0)
        app.mode.current(0)
        with patch.object(backend, "start_console") as start:
            app.launch(False)
            self.assertEqual(start.call_args.args[0]["PIHARNESS_MODEL"], str(self.model))

    def test_portable_backup_excludes_local_paths(self):
        from piharness import maintenance
        backup = self.folder / "portable.json"
        maintenance.backup(backup, {"workspace": "private", "language": "en"})
        self.assertNotIn("private", backup.read_text())
        self.assertEqual(maintenance.restore(backup, {"workspace": "current"}),
                         {"workspace": "current", "language": "en"})

    def test_transient_read_retries(self):
        from queue import Queue
        from unittest.mock import Mock
        queue = Queue()
        work = Mock(side_effect=[OSError(), 42])
        tasks.start(queue, "monitor", work, None, retries=1)
        self.assertEqual(queue.get(timeout=5)[2:], (42, None))
        self.assertEqual(work.call_count, 2)

    def test_slot_context_usage(self):
        with patch("http.client.HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b'[{"n_ctx":4096,"n_ctx_used":1024}]'
            self.assertIn("25%", backend.telemetry.slot_usage())
