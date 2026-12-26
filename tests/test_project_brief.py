import os
import shutil
import subprocess
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from piharness import project_brief


class ProjectBriefTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.home / "演示项目"
        self.root.mkdir()

    def put(self, name, text):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf8")
        return file

    def report(self, name, text):
        file = self.root / "Report" / name
        file.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml",
                             f'<document xmlns="urn:test"><p><t>{text}</t></p></document>')

    @unittest.skipUnless(shutil.which("git"), "Git integration")
    def test_native_git_ignore_handles_nested_exceptions_and_unicode(self):
        # Never inherit a parent repository, index or inline Git config in the fixture.
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        subprocess.run(["git", "init", "-q"], cwd=self.root, env=env, check=True)
        self.put(".gitignore", "*.txt\n")
        self.put("docs/.gitignore", "!公开 文档.txt\n")
        self.put("docs/不展示.txt", "HIDDEN_SAMPLE")
        self.put("docs/公开 文档.txt", "VISIBLE_SAMPLE")
        self.put("docs/tracked.txt", "TRACKED_SAMPLE")
        subprocess.run(["git", "add", "--force", "docs/tracked.txt"], cwd=self.root, env=env, check=True)
        for directory in (self.root, self.root / "docs"):
            text = project_brief.brief(directory)
            self.assertIn("VISIBLE_SAMPLE", text)
            self.assertIn("TRACKED_SAMPLE", text)
            self.assertNotIn("HIDDEN_SAMPLE", text)
            self.assertNotIn("不展示", text)
        with patch("piharness.project_brief.shutil.which", return_value=None):
            with self.assertRaisesRegex(ValueError, "Git is required"):
                project_brief.brief(self.root)

    def test_cached_document_reader_can_resume_office_text(self):
        import extract_content
        self.report("test.docx", "Distinct report " * 5000)
        source = self.root / "Report/test.docx"
        with patch.object(extract_content, "CACHE", self.home / "cache"):
            key = extract_content.cache_key(source)
            result, hit = extract_content.load_or_extract(source, key)
            self.assertFalse(hit)
            self.assertEqual(result["text"], "Distinct report " * 5000)
            self.assertTrue(extract_content.load_or_extract(source, key)[1])

    def test_reports_and_implemented_features_before_supporting_material(self):
        self.put("README.md", "Course summary")
        self.put("docs/assignment-brief.md", "Pick an exercise")
        for i in range(25):
            self.put(f"docs/credits-{i}.txt", "supporting material " * 300)
        for index, feature in enumerate(["Rolling ball race", "Hidden sword puzzle"]):
            self.report(f"Part{index}.docx", feature + "。" * 2000)
            self.put(f"Assets/Part{index}/Scripts/LevelManager.cs", f"class Level{index} {{}}")
            self.put(f"Assets/Part{index}/Scene{index}.unity", "serialized scene")
        self.put("ProjectSettings/ProjectVersion.txt", "EditorVersion 2022.3")
        with patch("subprocess.run", side_effect=AssertionError) as child:
            text = project_brief.brief(self.root)
            child.assert_not_called()
        for expected in ("Rolling ball race", "Hidden sword puzzle", "Course summary", "class Level0",
                         "class Level1", "Scene0.unity", "Scene1.unity", "EditorVersion 2022.3", "omitted files:"):
            self.assertIn(expected, text)
        self.assertLess(len(text.encode()), 12001)
        self.assertNotIn("serialized scene", text)
        self.assertLess(text.index("Rolling ball race"), text.index("supporting material"))

    def test_normal_directory_and_unicode_byte_limit(self):
        self.put("摘要.txt", "前文。" * 5000 + "ProjectBeacon 研发记录。")
        self.put("照片.png", "not an image")
        self.put("书目.csv", "A,引用文献")
        for limit in (0, 1, 2, 100, 2000, 4096):
            result = project_brief.brief(self.root, "ProjectBeacon", limit)
            self.assertLessEqual(len(result.encode()), limit)
            if limit >= 2000:
                self.assertIn("ProjectBeacon", result)
                self.assertIn("照片.png", result)
                self.assertIn("引用文献", result)
                self.assertNotIn("not an image", result)

    def test_workspace_isolation_secrets_and_generated_directories(self):
        for filename in [".env", "config/secrets.json", "API_KEY.md", "node_modules/foo/index.js",
                         "Library/foo.cs", "dist/README.md", ".git/info.txt", "secrets/example.py"]:
            self.put(filename, "blocked content")
        self.put("readme.md", 'Authorization: Bearer privateExample')
        self.put("notes.md", "password=privateExample")
        self.put("index.py", "public information")
        other = self.put("../sibling/Report.txt", "blocked content")
        os.link(other, self.root / "external-copy.txt")
        before = set(self.home.rglob("*"))
        result = project_brief.brief(self.root)
        self.assertIn("public information", result)
        self.assertNotIn("privateExample", result)
        self.assertNotIn("blocked content", result)
        self.assertNotIn("sibling", result)
        self.assertEqual(before, set(self.home.rglob("*")))
        with self.assertRaises(ValueError):
            project_brief.brief(other)

    def test_links_are_not_followed(self):
        target = self.put("../other/readme.txt", "external contents")
        link = self.root / "link"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target.resolve().parent), str(link))
        else:
            link.symlink_to(target.parent, target_is_directory=True)
            (self.root / "source.md").symlink_to(target)
        self.assertNotIn("external contents", project_brief.brief(self.root))
        with self.assertRaises(ValueError):
            project_brief.brief(link)

    def test_untrusted_archives_and_unreadable_files_do_not_prevent_summary(self):
        self.report("too-big.docx", "x" * (3 << 20))
        self.report("entities.docx", "<!DOCTYPE foo>")
        self.put("empty.pdf", "")
        self.put("binary.txt", "not\0text")
        self.put("broken.docx", "no zip")
        self.put("safe.txt", "still works")
        with patch("piharness.documents.ElementTree.fromstring") as parse:
            text = project_brief.brief(self.root)
            parse.assert_not_called()
        self.assertIn("still works", text)
        self.assertIn("unread samples: 5", text)

    def test_shared_string_expansion_is_bounded_even_for_small_sheets(self):
        file = self.root / "report.xlsx"
        with zipfile.ZipFile(file, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("xl/sharedStrings.xml", "<sst><si><t>" + "x" * 32767 + "</t></si></sst>")
            cells = '<c t="s"><v>0</v></c>' * 257
            archive.writestr("xl/worksheets/sheet1.xml", f"<sheet><row>{cells}</row></sheet>")
        with self.assertRaisesRegex(ValueError, "expansion limit"):
            project_brief._extract(file, file.read_bytes())

    def test_inventory_stops_at_budget_and_does_not_invoke_ocr(self):
        for i in range(9):
            self.put(f"{i}.jpg", "hidden")
        with patch.object(project_brief, "_ENTRIES", 5):
            text = project_brief.brief(self.root)
        self.assertIn("files: 5", text)
        self.assertIn("partial scan: yes", text)
        self.assertNotIn("hidden", text)

    def test_pdf_extraction_is_bounded_and_offline(self):
        try:
            from pypdf import PdfWriter
            from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
        except ImportError:
            self.skipTest("pypdf optional")
        writer = PdfWriter()
        for n in range(4):
            page = writer.add_blank_page(width=400, height=400)
            font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                     NameObject("/Subtype"): NameObject("/Type1"),
                                     NameObject("/BaseFont"): NameObject("/Helvetica")})
            page[NameObject("/Resources")][NameObject("/Font")] = DictionaryObject({NameObject("/F1"): font})
            content = DecodedStreamObject()
            content.set_data(f"BT /F1 12 Tf 10 300 Td (sample{n}) Tj ET".encode())
            page[NameObject("/Contents")] = content
        writer.write(self.root / "report.pdf")
        with patch.dict(os.environ, PIHARNESS_OCR="1"), patch("subprocess.run") as child:
            text = project_brief.brief(self.root)
            child.assert_not_called()
        self.assertIn("sample0", text)
        self.assertIn("sample2", text)
        self.assertNotIn("sample3", text)

class FolderSelectionTests(unittest.TestCase):
    def test_unambiguous_child_only(self):
        from project_brief import select_folder
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        child = root / "UOL_3DNA_Midterm"
        child.mkdir()
        self.assertEqual(select_folder(root, "3dna midterm"), child)
        self.assertEqual(select_folder(root / "3dna midterm"), child)
        self.assertEqual(select_folder(child), child)
        (root / "3dna_midterm_other").mkdir()
        for term in ("3dna midterm", "not here", " " + "/" * 5):
            with self.assertRaises(ValueError):
                select_folder(root, term)
        with self.assertRaises(ValueError):
            select_folder(Path(root.anchor))
