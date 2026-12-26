import json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from mcp_catalog import catalog,endpoint


class CatalogTests(unittest.TestCase):
    def test_only_plain_loopback(self):
        self.assertEqual(endpoint({"url":"http://localhost:8080/mcp"}),"http://127.0.0.1:8080/mcp")
        for extra in [{"command":"run"},{"disabled":True},{"enabled":False},{"headers":{"key":"s"}},
                      {"url":"http://127.0.0.1:9000/mcp?key=s"},{"url":"https://example.org/mcp"}]:
            self.assertIsNone(endpoint({"url":"http://localhost:8080/mcp",**extra}))

    def test_catalog_omits_auth(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            (root/".codex").mkdir()
            (root/".codex/config.toml").write_text('[mcp_servers.demo]\ncommand="never-run"\nargs=["secret"]')
            rows=catalog(root,root,root)
            self.assertEqual(rows,[{"name":"demo","source":"Codex","url":None}])
