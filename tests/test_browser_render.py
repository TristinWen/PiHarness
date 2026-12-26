import http.server
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import browser_check as browser
import web_fetch


class DynamicPages(unittest.TestCase):
    def test_static_pages_and_authentication_do_not_launch_a_browser(self):
        content = '<script>document.body.innerText="test"</script>'
        with patch.object(browser, "render_offline", return_value="test") as render:
            for html, text in [(content, "Article body"), ("<input type=password>" + content, ""),
                               (content, "Sign in"), (content, "x" * 181)]:
                self.assertEqual(web_fetch.dynamic_text(html, text), (text, "static"))
            render.assert_not_called()
            self.assertEqual(web_fetch.dynamic_text(content, "Loading..."), ("test", "offline Playwright"))
            render.assert_called_once_with(content)
            render.return_value = ""
            self.assertEqual(web_fetch.dynamic_text(content, "Loading...")[0], "Loading...")

    def test_non_loopback_private_ip_and_redirects_fail_closed(self):
        for url in ("http://192.168.1.1", "http://[fe80::1]", "http://user@localhost/"):
            with self.assertRaises(ValueError):
                web_fetch.fetch(url, resource=True)
        with patch.object(web_fetch.http.client.HTTPConnection, "request"), \
                patch.object(web_fetch.http.client.HTTPConnection, "getresponse") as response:
            response.return_value.__enter__.return_value.status = 302
            with self.assertRaisesRegex(ValueError, "redirects"):
                web_fetch.fetch("http://localhost/index", resource=True)

    @unittest.skipUnless(os.getenv("PIHARNESS_TEST_BROWSER") == "1", "Opt-in Edge integration")
    def test_edge_offline_and_explicit_same_origin_actions(self):
        requests = []

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                mime, content = {
                    "/": ("text/html", '<input id="name"><button>Check</button><script src="/app.js"></script>'),
                    "/app.js": ("application/javascript", """
                        fetch('/post', {method:'POST'});
                        fetch('http://localhost:' + location.port + '/other');
                        fetch('/info').then(r=>r.text()).then(x=>{
                            const btn = document.querySelector('button');
                            btn.onclick = ()=> btn.innerText=x+document.querySelector('input').value;
                        });
                    """),
                    "/info": ("text/plain", "Accepted: "),
                }.get(self.path, ("text/plain", "unexpected"))
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.end_headers()
                self.wfile.write(content.encode())

            do_POST = do_GET

            def log_message(self, *args):
                pass

        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/"
                html = f'<body><script>fetch("{url}private");document.body.innerText="Offline OK"</script></body>'
                self.assertEqual(browser.render_offline(html), "Offline OK")
                self.assertEqual(requests, [])
                run = subprocess.run([sys.executable, browser.__file__, "--json", "--fill", "#name", "Test",
                                      "--click", "button", "--target", "button", "--", url],
                                     timeout=30, capture_output=True, text=True)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn("Accepted: Test", json.loads(run.stdout)["text"])
                self.assertCountEqual(requests, ["/", "/app.js", "/info"])
            finally:
                server.shutdown()
                worker.join()
