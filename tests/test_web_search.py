from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import runtime
import web_search


class SearchDependencyTests(unittest.TestCase):
    def test_help_needs_no_search_dependency(self):
        with patch.object(sys, "argv", ["search", "--help"]), redirect_stdout(io.StringIO()), \
                patch.object(web_search, "ensure_python_dependencies") as ensure, self.assertRaises(SystemExit):
            web_search.main()
        ensure.assert_not_called()

    def test_first_search_keeps_installer_output_out_of_json(self):
        module = MagicMock()
        client = module.DDGS.return_value.__enter__.return_value
        client.text.return_value = [{"title": "one", "href": "url"}]
        with patch.object(sys, "argv", ["search", "test"]), patch.dict(sys.modules, ddgs=module), \
                patch.object(runtime.importlib.util, "find_spec", side_effect=[None, object()]), \
                patch.object(runtime.subprocess, "run") as install:
            for _ in range(2):
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(web_search.main(), 0)
                self.assertEqual(json.loads(output.getvalue())["results"][0]["title"], "one")
            install.assert_called_once()
            self.assertIs(install.call_args.kwargs["stdout"], sys.stderr)
            self.assertTrue(install.call_args.kwargs["check"])
