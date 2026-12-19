"""CLI/TUI/inline honesty contract (lane C fix-all).

One mode list, one status vocabulary, one version source; the TUI
never labels a build item read-only, never promises Ctrl+Enter it
cannot receive, never emits ANSI into a pipe, and never calls a
queued item running.
"""
import json
import os
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_core_session import (  # noqa: E402
    MODE_VALUES, STATUS_LABELS, CoreSession, ItemStatus, Mode,
    render_tui, status_label)
import version as version_module  # noqa: E402


def _run(argv, stdin=""):
    env = dict(os.environ)
    env.pop("SUBQ_API_KEY", None)
    env.pop("NO_COLOR", None)
    return subprocess.run(
        [sys.executable, str(ROOT / "neugi_cli.py"), *argv],
        input=stdin, capture_output=True, text=True,
        cwd=ROOT, env=env, timeout=120)


class ModeLabelHonesty(unittest.TestCase):
    def test_build_mode_tui_never_says_read_only(self):
        proc = _run(["tui", "--mode", "build"], "fix the parser\nq\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("[QUEUED] build item queued for approval",
                      proc.stdout)
        self.assertIn("not running, nothing executed", proc.stdout)
        self.assertIn("Enter: Direct to Build (approval)",
                      proc.stdout)
        self.assertIn("build> ", proc.stdout)
        self.assertNotIn("read-only", proc.stdout)
        self.assertNotIn("discuss>", proc.stdout)
        self.assertNotIn("[antre]", proc.stdout)

    def test_hybrid_discuss_and_build_labels_differ(self):
        proc = _run(["tui", "--mode", "hybrid"],
                    "what do you think\n/build apply it\nq\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("[QUEUED] discuss item queued (read-only",
                      proc.stdout)
        self.assertIn("[QUEUED] build item queued for approval",
                      proc.stdout)
        self.assertIn("/build <text>: Direct to Build", proc.stdout)

    def test_plan_mode_build_command_rejected_honestly(self):
        proc = _run(["tui", "--mode", "plan"], "/build apply it\nq\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Not queued:", proc.stdout)
        self.assertIn("Enter: Discuss (read-only)", proc.stdout)
        self.assertNotIn("build item queued", proc.stdout)

    def test_hybrid_json_reports_actual_lane(self):
        proc = _run(["hybrid", "--mode", "build",
                     "--discuss", "apply it"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["lane"], "build")
        self.assertEqual(payload["status"], "QUEUED")
        self.assertFalse(payload["running"])
        self.assertTrue(payload["approval_required"])
        self.assertTrue(payload["write_tools"])

    def test_mode_list_single_source(self):
        self.assertEqual(MODE_VALUES,
                         tuple(m.value for m in Mode))
        cli = (ROOT / "neugi_cli.py").read_text(encoding="utf-8")
        self.assertIn("choices=MODE_VALUES", cli)
        self.assertNotIn('choices=("plan", "build"', cli)


class KeyboardAndQueueHonesty(unittest.TestCase):
    def test_no_false_ctrl_enter_claim_in_tui_output(self):
        for mode in MODE_VALUES:
            proc = _run(["tui", "--mode", mode, "--once"])
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertNotIn("Ctrl+Enter", proc.stdout, mode)
            self.assertIn("q+Enter: Quit", proc.stdout, mode)

    def test_q_quits_and_eof_exits_cleanly(self):
        for stdin in ("q\n", "quit\n", ""):
            proc = _run(["tui"], stdin)
            self.assertEqual(proc.returncode, 0,
                             stdin + proc.stderr)

    def test_single_prompt_no_duplicate(self):
        proc = _run(["tui", "--once"])
        self.assertEqual(proc.stdout.count("> "), 1, proc.stdout)
        self.assertNotIn("\n> ", proc.stdout)

    def test_queued_items_labelled_not_running(self):
        session = CoreSession(mode="hybrid")
        session.begin_turn("scope")
        session.submit("hello")
        session.submit("apply", direct=True)
        out = render_tui(session.state(), ansi=False)
        self.assertIn("[QUEUED] (Discuss) hello", out)
        self.assertIn("[QUEUED] (Build) apply", out)
        self.assertIn("not running", out)
        self.assertNotIn("RUNNING", out)


class AnsiAndHeader(unittest.TestCase):
    def test_no_ansi_when_piped(self):
        proc = _run(["tui", "--mode", "build"], "hello\nq\n")
        self.assertNotIn("\x1b[", proc.stdout)

    def test_ansi_only_when_requested(self):
        state = {"model": "m", "mode": "hybrid", "items": []}
        self.assertNotIn("\x1b[", render_tui(state, ansi=False))
        self.assertIn("\x1b[", render_tui(state, ansi=True))

    def test_header_wraps_instead_of_truncating_values(self):
        state = {"model": "a-very-long-model-name-for-the-header",
                 "effort": "default", "mode": "hybrid",
                 "scope_hash": "abcdef0123456789", "seq": 42,
                 "version": version_module.__version__,
                 "items": []}
        out = render_tui(state, width=40, ansi=False)
        self.assertIn("seq=42", out)
        self.assertIn("mode=hybrid", out)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 40, line)

    def test_footer_survives_many_items(self):
        items = [{"chip": "ANTRE", "lane": "discuss",
                  "text": f"item {i}"} for i in range(50)]
        out = render_tui({"model": "m", "mode": "hybrid",
                          "items": items},
                         width=80, height=24, ansi=False)
        self.assertIn("q+Enter: Quit", out)
        self.assertLessEqual(len(out.rstrip("\n").splitlines()), 24)


class StatusVocabularyAndVersion(unittest.TestCase):
    def test_one_status_vocabulary(self):
        self.assertEqual(
            set(STATUS_LABELS.values()),
            {"DISCUSS", "QUEUED", "APPROVED", "RUNNING", "DONE",
             "REJECTED", "CANCELLED"})
        for status in ItemStatus:
            self.assertEqual(status.chip, STATUS_LABELS[status])
            self.assertEqual(status_label(status.value),
                             STATUS_LABELS[status])
            self.assertEqual(status_label(status.name),
                             STATUS_LABELS[status])
        # Legacy chips from stored snapshots map to the same set.
        self.assertEqual(status_label("ANTRE"), "QUEUED")
        self.assertEqual(status_label("DISKUSI"), "DISCUSS")

    def test_tui_output_has_no_legacy_status_drift(self):
        session = CoreSession(mode="hybrid")
        session.begin_turn("scope")
        session.submit("hello")
        for lang in (None, "id"):
            state = session.state()
            if lang:
                state["language"] = lang
            out = render_tui(state, ansi=False)
            self.assertIn("[QUEUED]", out)
            self.assertNotIn("ANTRE", out)
            self.assertNotIn("DISKUSI", out)
            self.assertNotIn("[antre]", out)

    def test_version_single_source(self):
        proc = _run(["tui", "--once"])
        self.assertIn(f"MotherShip v{version_module.__version__}",
                      proc.stdout)
        proc = _run(["--version"])
        self.assertIn(version_module.__version__, proc.stdout)
        cli = (ROOT / "neugi_cli.py").read_text(encoding="utf-8")
        self.assertIn("from version import __version__", cli)
        self.assertNotIn("v1.0.0 candidate", cli)

    def test_help_references_only_existing_docs(self):
        import re
        cli = (ROOT / "neugi_cli.py").read_text(encoding="utf-8")
        for doc in set(re.findall(r"docs/[A-Z-]+\.md", cli)):
            self.assertTrue((ROOT / doc).exists(), doc)
        proc = _run(["tui", "--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("MotherShip", _run(["--help"]).stdout)


if __name__ == "__main__":
    unittest.main()
