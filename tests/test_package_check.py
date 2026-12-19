"""package_check: exact SHA256SUMS coverage, incl. nt-sim mode."""
import hashlib
import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import package_check


def _write_tree(root, files):
    lines = []
    for rel, content in sorted(files.items()):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        lines.append(f"{digest}  {rel}")
    # write_bytes: write_text would emit CRLF on
    # Windows and package_check rejects CRLF sums.
    (root / "SHA256SUMS").write_bytes(
        ("\n".join(lines) + "\n").encode())


class PackageCheck(unittest.TestCase):
    def test_clean_tree_verifies(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _write_tree(root, {"a.txt": b"hello",
                               "sub/b.py": b"print(1)\n"})
            self.assertEqual(package_check.verify(root), [])

    def test_tampered_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _write_tree(root, {"a.txt": b"hello"})
            (root / "a.txt").write_bytes(b"tampered")
            failures = package_check.verify(root)
            self.assertTrue(failures)
            self.assertTrue(any("a.txt" in f for f in failures))

    def test_unlisted_extra_file_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _write_tree(root, {"a.txt": b"hello"})
            (root / "extra.txt").write_bytes(b"sneaky")
            self.assertTrue(package_check.verify(root))

    def test_missing_sums_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            failures = package_check.verify(pathlib.Path(tmp))
            self.assertTrue(
                any("SHA256SUMS" in f for f in failures))

    def test_mode_check_nt_sim(self):
        # Windows synthesises st_mode 0o666 for writable files;
        # that must not read as world-writable there, while the
        # same mode on POSIX is a hazard. os_name is injectable
        # precisely so the nt branch is testable anywhere.
        self.assertFalse(
            package_check._mode_is_unsafe(0o666, os_name="nt"))
        self.assertFalse(
            package_check._mode_is_unsafe(0o777, os_name="nt"))
        self.assertTrue(
            package_check._mode_is_unsafe(0o666, os_name="posix"))
        self.assertTrue(
            package_check._mode_is_unsafe(0o777, os_name="posix"))
        self.assertTrue(
            package_check._mode_is_unsafe(0o4755, os_name="posix"))
        self.assertFalse(
            package_check._mode_is_unsafe(0o644, os_name="posix"))
        self.assertFalse(
            package_check._mode_is_unsafe(0o600, os_name="posix"))

    def test_reserved_and_trailing_names_fail(self):
        for rel in ("con.txt", "aux", "name.", "dir /file.txt"):
            with self.subTest(rel=rel):
                self.assertTrue(package_check._name_failures(rel))
        self.assertEqual(package_check._name_failures("src/app.py"),
                         [])


if __name__ == "__main__":
    unittest.main()
