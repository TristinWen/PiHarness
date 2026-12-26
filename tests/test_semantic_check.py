import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import semantic_check
from piharness import config, runtime


class SerenaTests(unittest.TestCase):
    def test_select_sdk_without_capturing_or_modifying_path(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        sdk = root / "portable dotnet"
        sdk.mkdir()
        (sdk / "dotnet.exe").touch()
        with self.assertRaisesRegex(ValueError, "SDK"):
            semantic_check.sdk_environment(sdk)
        binaries = sdk / "sdk/10.0.405"
        binaries.mkdir(parents=True)
        (binaries / "MSBuild.dll").touch()
        with patch.dict(os.environ, PATH="private search path"):
            env = semantic_check.sdk_environment(sdk)
            self.assertEqual(env["PATH"], str(sdk) + ";${PATH}")
            self.assertEqual(env["DOTNET_HOST_PATH"], str(sdk / "dotnet.exe"))
            self.assertEqual(env["DOTNET_ROOT"], str(sdk))
            self.assertEqual(os.environ["PATH"], "private search path")

    def test_runtime_only_path_does_not_hide_an_installed_sdk(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        runtime_only, portable = root / "runtime", root / "portable"
        for folder in (runtime_only, portable):
            folder.mkdir()
            (folder / "dotnet.exe").touch()
        (portable / "sdk/10").mkdir(parents=True)
        (portable / "sdk/10/MSBuild.dll").touch()
        with patch.dict(os.environ, DOTNET_ROOT=str(runtime_only), PATH=os.pathsep.join(map(str, (runtime_only, portable)))):
            self.assertEqual(semantic_check.find_sdk(), portable)

    def test_transient_server_is_discoverable_and_requires_an_sdk_for_csharp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(config, "LOCAL", root))
        self.enterContext(patch.object(semantic_check, "ROOT", root / "serena"))
        fake = root / "serena/env/Scripts/serena.exe"
        fake.parent.mkdir(parents=True)
        fake.touch()
        project = root / "src"
        project.mkdir()
        server = semantic_check.automatic(project)
        self.assertTrue(server["enabled"])
        self.assertEqual(server["exposure"], "hidden")
        self.assertEqual(server["toolExposure"], dict.fromkeys(semantic_check.QUERIES, "deferred"))
        (project / "Unity.csproj").touch()
        with patch.object(semantic_check, "find_sdk", return_value=None), self.assertRaisesRegex(ValueError, "SDK"):
            semantic_check.automatic(project)
        self.assertFalse((project / ".pi").exists())

    def test_disabled_project_scoped_server_with_query_tools_only(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(config, "LOCAL", root))
        self.enterContext(patch.object(semantic_check, "ROOT", root / "serena"))
        fake = root / "serena/env/Scripts/serena.exe"
        fake.parent.mkdir(parents=True)
        fake.touch()
        homes = set()
        for where in ("a/项目", "b/项目"):
            project = root / where
            project.mkdir(parents=True)
            server = semantic_check.snippet(project)["mcpServers"]["serena"]
            self.assertFalse(server["enabled"])
            self.assertEqual(server["exposure"], "hidden")
            self.assertEqual(server["toolExposure"], {key: "direct" for key in
                ["find_symbol", "find_referencing_symbols", "get_diagnostics_for_file"]})
            self.assertIn(str(project), server["args"])
            self.assertIn("tools", server["args"])
            self.assertNotIn("repl", server["args"])
            homes.add(server["env"]["SERENA_HOME"])
            self.assertFalse(list(project.iterdir()))
        self.assertEqual(len(homes), 2)

    @unittest.skipUnless(os.getenv("PIHARNESS_TEST_SERENA") == "1", "Opt-in local Pi + Serena test")
    def test_real_pi_queries(self):
        portable = runtime.find_node_runtime()
        bridge = config.PI_DIR / "node_modules/@earendil-works/pi-coding-agent/dist/extensions/mcp/runtime.js"
        if not portable or not bridge.is_file() or not (semantic_check.ROOT / "env/Scripts/serena.exe").is_file():
            self.skipTest("Install portable Pi and Serena to run this integration test")
        with tempfile.TemporaryDirectory(dir=semantic_check.ROOT) as folder:
            agent = Path(folder)
            project = agent / "sample"
            project.mkdir()
            (project / "billing.py").write_text(
                "def subtotal():\n    return 12\n\ndef final_cost():\n    return subtotal() + missing_value\n",
                encoding="utf8")
            (project / ".pi").mkdir()
            (project / ".pi/mcp.json").write_text(json.dumps(semantic_check.snippet(project)), encoding="utf8")
            node = portable[0]
            env = {k: os.environ[k] for k in ("SYSTEMROOT", "COMSPEC", "ProgramFiles", "ProgramFiles(x86)",
                                               "WINDIR", "PATHEXT", "PATH", "USERPROFILE") if k in os.environ}
            env.update(HOME=folder, LOCALAPPDATA=folder, APPDATA=folder, PATH=str(node.parent) + os.pathsep + env["PATH"],
                       PI_OFFLINE="1", PI_CODING_AGENT_DIR=folder, PIHARNESS_TEST_SERENA="1")
            subprocess.run([node, Path(__file__).with_name("semantic-check.mjs"), agent, project],
                           env=env, cwd=folder, check=True, timeout=180)
            self.assertFalse((project / ".serena").exists())
