import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from clean_sessions_auto import manage


class ArchiveTests(unittest.TestCase):
    def test_restore_and_pins(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sessions"
        work = folder / "project"
        work.mkdir(parents=True)
        for name in ("old", "pin", "new"):
            session = work / (name + ".jsonl")
            session.touch()
            if name != "new":
                os.utime(session, (1, 1))
        (work / "pin.pin").touch()
        manage(folder, 30, "preview")
        self.assertEqual(len(list(work.glob("*.jsonl"))), 3)
        manage(folder, 30, "archive")
        self.assertFalse((work / "old.jsonl").exists())
        self.assertEqual(len(list(work.glob("*.jsonl"))), 2)
        manage(folder, 30, "restore")
        self.assertTrue((work / "old.jsonl").exists())
