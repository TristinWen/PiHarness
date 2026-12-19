import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import web_fetch


class FetchTests(unittest.TestCase):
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
