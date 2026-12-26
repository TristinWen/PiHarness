from pathlib import Path
import os, sys, subprocess, tempfile, unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from host_probe import inspect_path
from windows_status import scan, status


class HostTests(unittest.TestCase):
    def test_missing_path_only_suggests(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d)/"tmp").mkdir()
            r=inspect_path(Path(d)/"temp")
            self.assertFalse(r["exists"])
            self.assertEqual(r["alternatives"],[str(Path(d)/"tmp")])

    @unittest.skipUnless(os.name=="nt","Windows handles")
    def test_real_file_owner(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"中文.txt"
            p.write_text("test")
            with subprocess.Popen([sys.executable,"-c","import sys;f=open(sys.argv[1]);print(1,flush=True);input()",str(p)],
                                  stdin=subprocess.PIPE,stdout=subprocess.PIPE) as child:
                try:
                    self.assertTrue(child.stdout.readline())
                    self.assertEqual(scan(d)["handles"][0]["processes"][0][0],child.pid)
                    self.assertEqual(scan(d,True)["handles"],[])
                finally:
                    child.communicate(b"\n",timeout=5)
            self.assertEqual(scan(d)["handles"],[])

    def test_invalid_argument(self):
        for kind,value in [("port","8080; echo hi"),("process","x' ; exec")]:
            with self.assertRaises(ValueError):
                status(kind,value)
