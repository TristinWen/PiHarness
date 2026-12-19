from contextlib import ExitStack
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import llama_chat_common as server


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
            stack.enter_context(patch.object(server.restore, key, value))
        stack.enter_context(patch.object(server.subprocess, "Popen", return_value=self.process))
        stack.enter_context(patch.object(server, "active_model", return_value=self.model))
        stack.enter_context(patch.object(server, "stop_owned_server"))
        stack.enter_context(patch.object(server, "healthy", side_effect=[False, True]))
        self.addCleanup(server.cleanup)

    def test_reject_unexpected_vision(self):
        with patch.object(server, "active_configuration", return_value=(True, 8192)):
            with self.assertRaisesRegex(RuntimeError, "unexpected model"):
                server.start_selected_server(self.model, None)

        self.process.terminate.assert_called_once()

    def test_accept_verified_listener(self):
        with patch.object(server, "active_configuration", return_value=(False, 8192)), \
                patch.object(server, "check_listener", return_value=True):
            self.assertEqual(server.start_selected_server(self.model, None), 8192)

    def test_no_retry_on_corrupt_model(self):
        self.process.poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError, "Model load failed"):
            server.start_selected_server(self.model, None)
        server.subprocess.Popen.assert_called_once()

    def test_failed_proxy_start_reaps_only_new_child(self):
        with patch.object(server.restore, "wait_http", side_effect=TimeoutError):
            with self.assertRaises(TimeoutError):
                server.ensure_proxy()
        self.process.terminate.assert_called_once()
