"""P1 auditor fixes (21 Dec 2026): checkpoint junction
escape + unsaved buffer on project switch, plus P2
retention boundary, project tab strip, IDE focus deep-link.

Junction creation needs privilege on Windows (WinError
1314); the POSIX symlink case exercises the same
_through_reparse ancestor walk, and the Windows reparse
attribute check rides the same helper.
"""
import os
import pathlib
import subprocess
import tempfile
import unittest

from mothership_coding import ShadowCheckpoints
from mothership_coding._common import CodingError

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")
APP_HTML = (ROOT / "ui" / "app.html").read_text(
    encoding="utf-8")
APP_CSS = (ROOT / "ui" / "app-shell.css").read_text(
    encoding="utf-8")
EDITOR = (ROOT / "ui" / "editor.html").read_text(
    encoding="utf-8")


class JunctionCheckpointTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.ws = self.root / "ws"
        self.outside = self.root / "outside"
        self.ws.mkdir()
        self.outside.mkdir()
        (self.ws / "note.txt").write_text(
            "inside\n", encoding="utf-8", newline="\n")
        (self.outside / "plain.txt").write_text(
            "PLAIN OUTSIDE\n", encoding="utf-8", newline="\n")
        self.shadow = self.root / "shadow"
        self.store = ShadowCheckpoints(self.ws, self.shadow)

    def link_out(self):
        link = self.ws / "junction-out"
        try:
            os.symlink(self.outside, link,
                       target_is_directory=True)
        except OSError as exc:
            self.skipTest(
                f"link creation unavailable: {exc}")
        return link

    def tree(self, cid):
        out = subprocess.run(
            ["git", f"--git-dir={self.shadow}", "ls-tree",
             "-r", "--name-only", cid],
            capture_output=True, text=True, encoding="utf-8", errors="replace", check=True)
        return set(out.stdout.splitlines())

    def test_snapshot_never_captures_through_link(self):
        self.link_out()
        cid = self.store.snapshot("probe")
        files = self.tree(cid)
        self.assertIn("note.txt", files)
        self.assertNotIn("junction-out/plain.txt", files)
        self.assertFalse(any(
            f.startswith("junction-out/") for f in files))

    def test_restore_refuses_through_link_outside_intact(self):
        # Snapshot a real in-workspace path first, then
        # replace its parent with a link to outside:
        # restore must refuse, outside file unchanged.
        sub = self.ws / "sub"
        sub.mkdir()
        (sub / "plain.txt").write_text(
            "inside v1\n", encoding="utf-8", newline="\n")
        cid = self.store.snapshot("v1")
        (sub / "plain.txt").unlink()
        sub.rmdir()
        try:
            os.symlink(self.outside, sub,
                       target_is_directory=True)
        except OSError as exc:
            self.skipTest(
                f"link creation unavailable: {exc}")
        with self.assertRaises(CodingError):
            self.store.restore(cid, None)
        with self.assertRaises(CodingError):
            self.store.restore(
                cid, None, files=["sub/plain.txt"])
        self.assertEqual(
            (self.outside / "plain.txt").read_text(
                encoding="utf-8"), "PLAIN OUTSIDE\n")

    def test_retention_51_prunes_to_50(self):
        for i in range(51):
            (self.ws / "note.txt").write_text(
                f"v{i}\n", encoding="utf-8", newline="\n")
            cid = self.store.snapshot(f"cp {i}")
        rows = self.store.list(limit=100)
        self.assertEqual(len(rows), 50)
        # Newest id handed back still resolves.
        self.assertEqual(rows[0]["id"], cid)
        self.assertIn("note.txt", self.tree(cid))


class BufferSwitchContractTest(unittest.TestCase):
    def test_editor_exposes_dirty_buffers_restore(self):
        self.assertIn("window.msEditorDirty", EDITOR)
        self.assertIn("window.msEditorBuffers", EDITOR)
        self.assertIn("window.msRestoreBuffers", EDITOR)
        self.assertIn("t.dirty", EDITOR)

    def test_switch_guards_and_stores_per_project(self):
        self.assertIn("guardProjectLeave(previousId)",
                      APP_JS)
        self.assertIn('sessionStorage.setItem(\n'
                      '      "ms-buffer:"+previousId',
                      APP_JS)
        self.assertIn("offerBufferRestore(view.active_id)",
                      APP_JS)
        self.assertIn("projectDirtyConfirm", APP_JS)
        self.assertIn("projectBufferRestore", APP_JS)
        # Cancel restores the select to the old project.
        self.assertIn('sel.value=previousId||""', APP_JS)

    def test_tab_strip_and_keyboard_and_fallback(self):
        self.assertIn('id="project-tabs"', APP_HTML)
        self.assertIn("renderProjectTabs", APP_JS)
        self.assertIn("project-tab-dot", APP_JS)
        self.assertIn("removeProjectById(proj.id)", APP_JS)
        self.assertIn('e.ctrlKey&&e.key==="Tab"', APP_JS)
        self.assertIn('"PageDown"', APP_JS)
        self.assertIn("projects.length<2", APP_JS)
        self.assertIn(
            "@media(max-width:759px){.project-tabs"
            "{display:none}}", APP_CSS)

    def test_ide_focus_deep_link(self):
        self.assertIn('"ms-focus-panel"', APP_JS)
        self.assertIn('"ms-focus-panel"', EDITOR)
        self.assertIn('$("term-in")', EDITOR)
        self.assertIn('panel==="explorer"', EDITOR)


if __name__ == "__main__":
    unittest.main()
