import sys
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from runtime_swap import activate


class RuntimeTests(unittest.TestCase):
    def test_swap_rollback_and_failed_activation(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in ("pi", "pi.stage-new"):
            entry = root / name / "node_modules/.bin/pi.cmd"
            entry.parent.mkdir(parents=True)
            entry.write_text(name)
        stage = root / "pi.stage-new"
        original = Path.rename

        def fail(source, target):
            if source == stage:
                raise PermissionError("busy")
            return original(source, target)

        with patch.object(Path, "rename", fail), self.assertRaises(PermissionError):
            activate(root, "pi", stage)
        self.assertTrue((root / "pi").is_dir())
        activate(root, "pi", stage)
        activate(root, "pi", next(root.glob("pi.backup-*")))
        self.assertEqual((root / "pi/node_modules/.bin/pi.cmd").read_text(), "pi")
