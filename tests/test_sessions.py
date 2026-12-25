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


class ManagerTests(unittest.TestCase):
    def test_clear_only_confirmed_unchanged_sessions(self):
        from piharness import sessions
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            root = base / "pi-data-bonsai"
            with patch.multiple(sessions.config, LOCAL=base, PI_DATA=root):
                def create(name):
                    path = base / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text('{"type":"session"}\n')
                    return path

                pinned = create("pi-data-bonsai/sessions/a.jsonl")
                sessions.pin(root, pinned)
                changing = create("pi-data-bonsai/session-archive/b.jsonl")
                cloud = create("pi-data-bonsai/openai/sessions/c.jsonl")
                legacy = create("pi-data/sessions/d.jsonl")
                other = create("other/sessions/e.jsonl")
                unrelated = create("pi-data-bonsai/sessions/log.jsonl")
                unrelated.write_text('{"type":"log"}')
                plan = sessions.history_plan(root, True)
                self.assertEqual(len(plan), 3)
                changing.write_text('{"type":"session","id":"new"}')
                self.assertEqual(sessions.clear_history(plan), 2)
                self.assertFalse(cloud.exists() or legacy.exists())
                self.assertTrue(all(p.exists() for p in (pinned, changing, other, unrelated)))
                self.assertEqual(sessions.clear_history(sessions.history_plan(root, False)), 2)
                self.assertFalse(pinned.with_suffix(".pin").exists())

    def test_pin_search_export_and_archive(self):
        from piharness import sessions
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            path = root / "sessions" / "example.jsonl"
            path.parent.mkdir()
            path.write_text('{"message":{"role":"user","content":"needle"}}')
            self.assertEqual(len(list(sessions.find(root, "needle"))), 1)
            self.assertIn("needle", sessions.render(path, True))
            sessions.pin(root, path)
            with self.assertRaises(ValueError):
                sessions.move(root, path)
            sessions.pin(root, path)
            sessions.move(root, path)
            sessions.move(root, root / "session-archive" / path.name)
            self.assertTrue(path.is_file())

    def test_optional_launcher_calls_archiver_without_extra_interpreter(self):
        from unittest.mock import patch
        import launch_with_cleanup as launcher
        with patch.object(launcher, "manage") as archive, patch.object(launcher.subprocess, "call", return_value=7) as run:
            self.assertEqual(launcher.main(), 7)
            archive.assert_called_once_with(launcher.SESSION_DIR, 30, "archive")
            run.assert_called_once()
