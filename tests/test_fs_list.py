"""Project folder picker: read-only directory listing only."""
import pathlib
import tempfile
import unittest

from mothership_app.app_server import MotherShipApp, SettingsError


class FsListTest(unittest.TestCase):
    def setUp(self):
        self.app = object.__new__(MotherShipApp)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)

    def test_lists_directories_sorted_without_files(self):
        (self.root / "zeta").mkdir()
        (self.root / "Alpha").mkdir()
        (self.root / "note.txt").write_text("x", encoding="utf-8")
        view = self.app.fs_list(str(self.root))
        self.assertEqual(view["path"], str(self.root.resolve()))
        self.assertEqual(
            [entry["name"] for entry in view["entries"]],
            ["Alpha", "zeta"])
        self.assertTrue(all(
            entry["kind"] == "dir" for entry in view["entries"]))

    def test_parent_is_reported(self):
        child = self.root / "child"
        child.mkdir()
        view = self.app.fs_list(str(child))
        self.assertEqual(view["parent"], str(self.root.resolve()))

    def test_file_path_is_refused(self):
        target = self.root / "note.txt"
        target.write_text("x", encoding="utf-8")
        with self.assertRaises(SettingsError):
            self.app.fs_list(str(target))

    def test_missing_path_is_refused(self):
        with self.assertRaises(SettingsError):
            self.app.fs_list(str(self.root / "missing"))


if __name__ == "__main__":
    unittest.main()
