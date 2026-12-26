from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import config, unity_index


GUID = "8d1d" * 8
SCRIPT = f"  m_Script: {{fileID: 11500000, guid: {GUID.upper()}, type: 3}}\n"


class UnityIndexTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(config, "LOCAL", self.base / "state"))
        self.root = self.base / "game"
        self.assets = self.root / "Assets"
        self.assets.mkdir(parents=True)
        self.hero = self.assets / "角色.cs"
        self.hero.write_text(
            '// class Fake {}\npublic sealed class Hero : MonoBehaviour {\n'
            '  /* void FakeMethod() {}\n */ public bool TryDash() => true;\n'
            '  string s = "class FakeString {}";\n'
            '  private async Task<bool> AttackAsync() { return TryDash(); }\n'
            '  void Awake() {}\n}\n', "utf-8-sig")
        self.meta = self.hero.with_suffix(".cs.meta")
        self.meta.write_text(f"fileFormatVersion: 2\nguid: {GUID}\n")

    def test_case_insensitive_symbol_lookup_lines_and_scope(self):
        (self.root / "Library").mkdir()
        (self.root / "Library/Generated.cs").write_text("class Generated {}")
        output = unity_index.search(self.root, "trydash")
        self.assertIn("Assets/角色.cs", output)
        self.assertIn("Hero:2", output)
        self.assertIn("TryDash():4", output)
        self.assertIn("AttackAsync():6", output)
        self.assertIn("Awake():7", output)
        self.assertEqual(output.count("TryDash"), 1)
        self.assertNotIn("Fake", output)
        self.assertNotIn("Generated", unity_index.search(self.root))
        with self.assertRaisesRegex(ValueError, "Assets"):
            unity_index.search(self.base)

    def test_guid_lookup_in_both_directions_and_meta_changes(self):
        prefabs = self.assets / "Prefabs"
        prefabs.mkdir()
        (prefabs / "Player.prefab").write_text(SCRIPT * 2)
        (self.assets / "World.unity").write_text(SCRIPT)
        (self.assets / "Miss.unity").write_text(SCRIPT.replace("m_Script", "m_Material"))
        for query in (GUID, "hero", "prefabs\\player", "World.unity", "Player TryDash"):
            result = unity_index.search(self.root, query)
            self.assertIn("Assets/角色.cs", result)
            self.assertEqual(result.count("Player.prefab"), 1)
            self.assertIn("World.unity", result)
            self.assertNotIn("Miss.unity", result)
        self.meta.write_text(f"guid: {'f' * 32}\n")
        self.assertNotIn("used by", unity_index.search(self.root))
        self.meta.unlink()
        self.assertNotIn("角色", unity_index.search(self.root, "Player"))

    def test_cache_is_incremental_isolated_and_recovers_from_corruption(self):
        unity_index.search(self.root)
        with patch.object(unity_index, "_extract", wraps=unity_index._extract) as parse:
            unity_index.search(self.root, "awake")
            parse.assert_not_called()
            self.hero.write_text("public class Mage {}")
            result = unity_index.search(self.root)
            self.assertIn("Mage", result)
            self.assertNotIn("Hero", result)
            self.assertEqual(parse.call_count, 1)
        cache = next((config.LOCAL / "unity-index").glob("*.json"))
        self.assertNotIn("FakeString", cache.read_text("utf8"))
        cache.write_text("bad JSON")
        self.assertIn("Mage", unity_index.search(self.root))
        self.hero.unlink()
        self.assertNotIn("Mage", unity_index.search(self.root))
        other = self.base / "other"
        (other / "Assets").mkdir(parents=True)
        (other / "Assets/角色.cs").write_text("public class Other {}", "utf8")
        self.assertIn("Other", unity_index.search(other))
        self.assertEqual(len(list(cache.parent.glob("*.json"))), 2)

    def test_limits_and_inaccessible_files(self):
        (self.assets / "Huge.cs").write_bytes(b"x" * (unity_index._SIZES[".cs"] + 1))
        (self.assets / "Binary.cs").write_bytes(b"\x00")
        (self.assets / "Player.cs").write_text("public class Player {}")
        with patch.object(config, "atomic_write", side_effect=OSError):
            result = unity_index.search(self.root, limit=1)
        self.assertIn("partial", result)
        self.assertNotIn("Huge", result)
        self.assertNotIn("Binary", result)
        self.assertEqual(len(result.splitlines()), 2)
        with patch.object(unity_index, "_READ_LIMIT", 1):
            self.assertNotIn("Hero", unity_index.search(self.root))

    def test_links_are_not_indexed(self):
        outside = self.base / "outside"
        outside.mkdir()
        script = outside / "Outside.cs"
        script.write_text("public class Outside {}")
        if sys.platform == "win32":
            import _winapi
            # A directory junction needs no symlink privilege on Windows.
            _winapi.CreateJunction(str(outside), str(self.assets / "Shortcut"))
            config.LOCAL.mkdir()
            _winapi.CreateJunction(str(outside), str(config.LOCAL / "unity-index"))
        else:
            (self.assets / "Shortcut").symlink_to(outside, target_is_directory=True)
            (self.assets / "Alias.cs").symlink_to(script)
            config.LOCAL.mkdir()
            (config.LOCAL / "unity-index").symlink_to(outside, target_is_directory=True)
        self.assertNotIn("Outside", unity_index.search(self.root))
        self.assertEqual(list(outside.iterdir()), [script])

    def test_over_budget_assets_are_retried_not_cached_as_complete(self):
        with patch.object(unity_index, "_ITEM_LIMIT", 1):
            self.assertIn("partial", unity_index.search(self.root))
        result = unity_index.search(self.root)
        self.assertIn("AttackAsync", result)
        self.assertNotIn("partial", result)

    def test_foreground_budget_resumes_after_a_slow_failed_read(self):
        slow = self.assets / "A.cs"
        slow.write_text("class A {}")
        clock = [0]
        extract = unity_index._extract

        def read(path, kind, size):
            if path == slow:
                clock[0] += 7
                raise OSError("locked")
            return extract(path, kind, size)

        with patch.object(unity_index.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(unity_index, "_extract", side_effect=read) as loader:
            first = unity_index.search(self.root)
            self.assertIn("2 pending, repeat search to continue", first)
            second = unity_index.search(self.root)
            self.assertIn("Hero", second)
            self.assertIn("some assets skipped", second)
            self.assertNotIn("pending", second)
            self.assertEqual(loader.call_count, 3)
        with patch.object(unity_index.time, "time", return_value=unity_index.time.time() + 65):
            self.assertNotIn("partial", unity_index.search(self.root))

    def test_binary_files_not_reopened_until_changed(self):
        scene = self.assets / "Scene.unity"
        scene.write_bytes(b"\x00\x00\x01\x02")
        self.assertIn("partial", unity_index.search(self.root))
        with patch.object(unity_index, "_extract", side_effect=AssertionError):
            self.assertIn("partial", unity_index.search(self.root))
        scene.write_text(SCRIPT, "utf-16")
        self.assertIn("Scene.unity", unity_index.search(self.root))
