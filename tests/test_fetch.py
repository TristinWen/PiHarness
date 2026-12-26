from contextlib import redirect_stdout
import io
import json
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import web_fetch


class FetchTests(unittest.TestCase):
    def page(self, source, *options, content_type="text/html"):
        url = "https://example.org/docs/redirected/page"
        output = io.StringIO()
        with patch.object(web_fetch, "fetch", return_value=(content_type, "utf-8", source.encode(), url)) as fetch, \
                patch("socket.socket.connect", side_effect=AssertionError), \
                patch("socket.getaddrinfo", side_effect=AssertionError), \
                patch.object(sys, "argv", ["web_fetch", "https://example.org/original", *options]), \
                redirect_stdout(output):
            self.assertEqual(web_fetch.main(), 0)
        fetch.assert_called_once_with("https://example.org/original")
        result = json.loads(output.getvalue())
        self.assertEqual(result["url"], url)
        return result

    def test_markup_and_links_from_the_checked_response(self):
        with patch.object(sys, "path", [str(web_fetch.LOCAL / "markitdown"), *sys.path]):
            try:
                from lxml import html
                from markitdown.converters import HtmlConverter
            except ImportError:
                self.skipTest("MarkItDown is optional")
        page = """<html><head><base href="https://wrong.example/"></head><body>
          <h2>版本 A &amp; B</h2>
          <table><tr><th>Name</th><th>Version</th></tr><tr><td>Pi</td><td>1.11</td></tr></table>
          <pre><code>if x &lt; 1:
    print('&amp;lt;')</code></pre>
          <a href="../start%20here?q=1&amp;b=2">Guide</a>
          <img src="https://wrong.example/tracker"><script>hidden</script>
          <noscript>hidden</noscript><style>hidden</style><svg><text>hidden</text></svg>
          <a href="file:///hidden">File</a><a href="javascript:hidden">Script</a>
          <a href="https://user:hidden@example.org/">Credentials</a>
          <a href="https://[hidden">Malformed</a></body></html>"""
        text = self.page(page, content_type="application/xhtml+xml")["text"]
        self.assertIn("## 版本 A & B", text)
        self.assertIn("| Name | Version |", text)
        self.assertIn("| Pi | 1.11 |", text)
        self.assertIn("```\nif x < 1:\n    print('&lt;')\n```", text)
        self.assertIn("[Guide](https://example.org/docs/start%20here?q=1&b=2)", text)
        self.assertNotIn("wrong.example", text)
        self.assertNotIn("hidden", text)

    def test_optional_converter_fallback_keeps_text_and_safe_links(self):
        with patch.object(sys, "path", [str(web_fetch.LOCAL / "markitdown"), *sys.path]):
            try:
                from lxml import html
            except ImportError:
                self.skipTest("lxml is optional")
        page = """<p>保留 &amp;lt;</p><svg>hidden</svg><script>hidden</script>
                  <a href="getting-started">next</a>"""
        with patch.dict(sys.modules, {"markitdown.converters": None}):
            text = self.page(page)["text"]
        self.assertIn("保留 &lt;", text)
        self.assertIn("https://example.org/docs/redirected/getting-started", text)
        self.assertNotIn("hidden", text)

    def test_portable_install_without_either_package(self):
        with patch.dict(sys.modules, {"lxml": None, "markitdown.converters": None}):
            page = "<p>可见 &amp;lt;</p><svg>hidden</svg><script>hidden</script>"
            self.assertEqual(self.page(page)["text"], "可见 &lt;")

    def test_text_and_json_verbatim_and_utf8_pagination(self):
        for content_type in ("text/plain", "application/json"):
            source = '    {"key": "原文  &amp;lt;"}\n\n\n'
            self.assertEqual(self.page(source, content_type=content_type)["text"], source)
        page = "<p>测试一下 😊 &amp;lt; end</p>"
        first = self.page(page, "--max-bytes", "7")
        self.assertEqual(first["text"], "测试")
        self.assertTrue(first["truncated"])
        self.assertEqual(first["nextOffset"], 2)
        rest = self.page(page, "--offset", str(first["nextOffset"]))
        self.assertEqual(first["text"] + rest["text"], "测试一下 😊 &lt; end")
        self.assertIsNone(rest["nextOffset"])

    def test_only_public_web(self):
        for url in ("file:///test", "http://127.0.0.1", "http://[::1]", "https://user@example.org"):
            with self.assertRaises(ValueError):
                web_fetch.fetch(url)

    def test_validate_redirects(self):
        with patch.object(web_fetch.http.client.HTTPConnection, "request"), \
                patch.object(web_fetch.http.client.HTTPConnection, "getresponse") as response:
            redirect = response.return_value.__enter__.return_value
            redirect.status = 302
            redirect.getheader.return_value = "http://127.0.0.1"
            with self.assertRaises(ValueError):
                web_fetch.fetch("http://1.1.1.1")
