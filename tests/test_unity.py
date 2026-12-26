import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import unity


class UnityChecks(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.base = Path(work.name).resolve()
        self.root = self.base / "中文 Project"
        self.write("ProjectSettings/ProjectVersion.txt", "m_EditorVersion: 2022.3.62f3")
        self.cs = self.write("Assets/Main.cs", "class C {}")
        self.data = self.base / "Editor/Data"
        for name in ("Unity.exe", "Data/NetCoreRuntime/dotnet.exe", "Data/DotNetSdkRoslyn/csc.dll"):
            file = self.data.parent / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.touch()
        self.enterContext(patch.object(unity.config, "LOCAL", self.base / ".local"))
        self.enterContext(patch.dict(os.environ, PIHARNESS_UNITY_EDITOR=str(self.data.parent / "Unity.exe")))

    def write(self, name, value=""):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(value, encoding="utf8")
        return file

    def test_discover_manual_hub_install_by_exact_version(self):
        exe = self.data.parent / "Unity.exe"
        hub = self.base / "UnityHub"
        hub.mkdir()
        registry = hub / "editors-v2.json"
        with patch.dict(os.environ, PIHARNESS_UNITY_EDITOR="", APPDATA=str(self.base), ProgramFiles=str(self.base)):
            for version in ("2021.3.1f1", "2022.3.62f3"):
                registry.write_text(json.dumps({"data": [{"version": version, "location": [str(exe)]}]}))
                if version.startswith("2021"):
                    with self.assertRaises(ValueError):
                        unity.editor(self.root)
                else:
                    self.assertEqual(unity.editor(self.root), exe)

    def test_project_and_assembly_boundaries(self):
        self.assertEqual(unity.project(self.cs.parent), self.root)
        with self.assertRaises(ValueError):
            unity.project(self.base)
        editor = self.write("Assets/Editor/Inspect.cs")
        shared = self.write("Assets/Shared/Logic.cs")
        self.write("Assets/Shared/Shared.asmdef", json.dumps({"name": "Shared"}))
        self.write("Assets/.hidden/ignored.cs")
        other = self.write("Library/Other.cs")
        self.assertEqual(unity.assembly(self.root, self.cs), ("Assembly-CSharp", [self.cs]))
        self.assertEqual(unity.assembly(self.root, editor), ("Assembly-CSharp-Editor", [editor]))
        self.assertEqual(unity.assembly(self.root, shared), ("Shared", [shared]))
        with self.assertRaises(ValueError):
            unity.assembly(self.root, other)
        self.write("Assets/Shared/Shared.asmdef", '{"name":"../other"}')
        with self.assertRaises(ValueError):
            unity.assembly(self.root, shared)

    def test_existing_response_files_are_never_executed(self):
        self.write("Library/Bee/artifacts/game.dag/Assembly-CSharp.rsp", """
-analyzer:evil.dll
-out:Assets/overwrite.exe
@another.rsp
-define:UNITY_2022_3
-r:"../../external.dll"
-r:"Assets/ref.dll"
""")
        ref = self.write("Assets/ref.dll")
        options = " ".join(unity.compiler_options(self.root, self.data, "Assembly-CSharp"))
        self.assertIn("UNITY_2022_3", options)
        self.assertIn(str(ref), options)
        for text in ("evil", "overwrite", "another", "external"):
            self.assertNotIn(text, options)

    def test_bounded_diagnostics_clean_outputs_and_timeout(self):
        def compile(args, **kwargs):
            rsp = Path(args[-1][1:])
            self.assertIn(str(self.cs), rsp.read_text("utf-8-sig"))
            self.assertNotIn("shell", kwargs)
            return subprocess.CompletedProcess(args, 1, ("warning\n" + str(self.cs) + "(3): error CS123\n") * 20)
        with patch.object(subprocess, "run", side_effect=compile):
            report = unity.check(self.root, self.cs)
        self.assertIn("FAIL", report)
        self.assertNotIn(str(self.root), report)
        self.assertEqual(report.count("CS123"), 8)
        with patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("dotnet", 45)):
            with self.assertRaises(subprocess.TimeoutExpired):
                unity.check(self.root)
        self.assertEqual(list(unity.config.LOCAL.iterdir()), [])
