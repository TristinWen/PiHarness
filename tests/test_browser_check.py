import http.server
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import browser_check as browser


class BrowserCheckTests(unittest.TestCase):
    def test_reject_profiles_and_local_files(self):
        with patch.object(browser, "CLI") as cli, patch.object(subprocess, "run") as run:
            cli.is_file.return_value = True
            for url in ("file:///local", "http://user:key@example.org/", "javascript:void(0)"):
                with self.assertRaises(ValueError):
                    browser.inspect("node", url)
            with self.assertRaises(ValueError):
                browser.inspect("node", "https://example.org", click=["--profile=test"])
            run.assert_not_called()

    def test_worker_lock_retries_cleanup_only(self):
        with patch.object(browser.tempfile, "TemporaryDirectory") as temp, patch.object(browser.time, "sleep"):
            cleanup = temp.return_value.cleanup
            cleanup.side_effect = [PermissionError(), None]
            with browser.browser_folder() as folder:
                self.assertEqual(folder, temp.return_value.name)
            self.assertEqual(cleanup.call_count, 2)
            cleanup.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                with browser.browser_folder():
                    pass

    def test_closes_its_own_session_on_failure(self):
        with patch.object(browser, "CLI") as cli, patch.object(browser, "ROOT", None), \
                patch.dict(os.environ, PLAYWRIGHT_MCP_CDP_ENDPOINT="profile", OPENAI_API_KEY="mock"), \
                patch.object(subprocess, "run") as run:
            cli.is_file.return_value = True
            ok = subprocess.CompletedProcess([], 0, "{}")
            run.side_effect = [ok, subprocess.CompletedProcess([], 1, "target missing"), ok]
            with self.assertRaisesRegex(RuntimeError, "target missing"):
                browser.inspect("node", "http://localhost:5000", click=["button"])
            start, click, close = run.call_args_list
            self.assertEqual([item.args[0][4] for item in (start, click, close)], ["open", "click", "close"])
            self.assertEqual(start.args[0][2], close.args[0][2])
            self.assertNotIn("PLAYWRIGHT_MCP_CDP_ENDPOINT", start.kwargs["env"])
            self.assertNotIn("OPENAI_API_KEY", start.kwargs["env"])
            self.assertFalse(Path(start.kwargs["cwd"]).exists())

    @unittest.skipUnless(os.getenv("PIHARNESS_TEST_BROWSER") == "1", "Opt-in local Edge test")
    def test_local_edge_interaction(self):
        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b'<input id="name"><button onclick="this.innerText = '
                                 b'document.querySelector(\'#name\').value">Check</button>')

            def log_message(self, *args):
                pass

        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                content = browser.inspect(browser.runtime.find_node_runtime()[0],
                                          f"http://127.0.0.1:{server.server_port}/",
                                          fill=[("#name", "Accepted")], click=["button"], target="button")
                self.assertIn("Accepted", content)
            finally:
                server.shutdown()
                worker.join()
