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
    TuiEditor, next_mode, parse_tui_input, render_tui,
    display_width, render_tui_prompt, status_label,
    tui_completions, tui_left_width)
import version as version_module  # noqa: E402


def _run(argv, stdin=""):
    env = dict(os.environ)
    env.pop("SUBQ_API_KEY", None)
    env.pop("NO_COLOR", None)
    # Antrean TUI persisten di home bersama: tiap subprocess
    # tes dapat home segar, kecuali tes menetapkan sendiri.
    # Tanpa ini state bocor antar-tes (dan ke home asli).
    import tempfile
    env["NEUGI_MOTHERSHIP_HOME"] = tempfile.mkdtemp(
        prefix="tui-contract-home-")
    return subprocess.run(
        [sys.executable, str(ROOT / "neugi_cli.py"), *argv],
        input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=ROOT, env=env, timeout=120)


class ModeLabelHonesty(unittest.TestCase):
    def test_build_mode_tui_never_says_read_only(self):
        proc = _run(["tui", "--mode", "build"], "fix the parser\nq\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("○ build · queued, not running", proc.stdout)
        self.assertIn("Approval needed", proc.stdout)
        self.assertIn("Enter queues build for approval", proc.stdout)
        self.assertNotIn("read-only", proc.stdout)
        self.assertNotIn("discuss>", proc.stdout)
        self.assertNotIn("[antre]", proc.stdout)

    def test_hybrid_discuss_and_build_labels_differ(self):
        proc = _run(["tui", "--mode", "hybrid"],
                    "what do you think\n/build apply it\nq\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("○ discuss · queued, not running", proc.stdout)
        self.assertIn("○ build · queued, not running", proc.stdout)
        self.assertIn("/build queues approval", proc.stdout)

    def test_plan_mode_build_command_rejected_honestly(self):
        proc = _run(["tui", "--mode", "plan"], "/build apply it\nq\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Not queued:", proc.stdout)
        self.assertIn("Enter discusses, read-only", proc.stdout)
        self.assertNotIn("build · queued", proc.stdout)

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
            self.assertIn("/help · q quit", proc.stdout, mode)

    def test_q_quits_and_eof_exits_cleanly(self):
        for stdin in ("q\n", "quit\n", ""):
            proc = _run(["tui"], stdin)
            self.assertEqual(proc.returncode, 0,
                             stdin + proc.stderr)

    def test_single_prompt_no_duplicate(self):
        proc = _run(["tui", "--once"])
        self.assertEqual(proc.stdout.count("❯"), 1, proc.stdout)
        self.assertIn("╭", proc.stdout)

    def test_queued_items_labelled_not_running(self):
        session = CoreSession(mode="hybrid")
        session.begin_turn("scope")
        session.submit("hello")
        session.submit("apply", direct=True)
        out = render_tui(session.state(), ansi=False)
        self.assertIn("○ discuss · queued, not running", out)
        self.assertIn("○ build · queued, not running", out)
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
        self.assertNotIn("seq=", out)
        self.assertNotIn("scope=", out)
        self.assertIn("effort default", out)
        self.assertNotIn("hybrid", out)  # mode: prompt border only
        for line in out.splitlines():
            self.assertLessEqual(len(line), 40, line)

    def test_footer_survives_many_items(self):
        items = [{"chip": "ANTRE", "lane": "discuss",
                  "text": f"item {i}"} for i in range(50)]
        out = render_tui({"model": "m", "mode": "hybrid",
                          "items": items},
                         width=80, height=24, ansi=False)
        self.assertIn("/help · q quit", out)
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
            self.assertTrue("queued, not running" in out or "antre, belum berjalan" in out, out)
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


class EditorAndComfort(unittest.TestCase):
    def test_editor_history_completion_multiline(self):
        ed = TuiEditor()
        for ev in parse_tui_input("hello world"):
            ed.handle(ev)
        self.assertEqual(ed.handle(parse_tui_input("\r")[0]),
                         "submit")
        self.assertEqual(ed.take(), "hello world")
        ed.handle(parse_tui_input("\x1b[A")[0])
        self.assertEqual(ed.buffer, "hello world")
        ed.clear()
        for ev in parse_tui_input("/bu"):
            ed.handle(ev)
        self.assertEqual([n for n, _ in tui_completions(ed.buffer)],
                         ["/build"])
        ed.handle(parse_tui_input("\t")[0])
        self.assertEqual(ed.buffer, "/build ")
        ed.clear()
        for ev in parse_tui_input("line one\\"):
            ed.handle(ev)
        self.assertIsNone(ed.handle(parse_tui_input("\r")[0]))
        self.assertEqual(ed.buffer, "line one\n")

    def test_editor_word_kill_and_paste(self):
        ed = TuiEditor()
        for ev in parse_tui_input("\x1b[200~pasted text\x1b[201~"):
            ed.handle(ev)
        self.assertEqual(ed.buffer, "pasted text")
        ed.handle(parse_tui_input("\x17")[0])  # ctrl+w
        self.assertEqual(ed.buffer, "pasted ")
        self.assertEqual(next_mode("hybrid"), "plan")
        self.assertEqual(next_mode("build"), "hybrid")

    def test_prompt_box_fits_narrow_and_wide(self):
        for width in (24, 40, 80, 120):
            lines, row, col = render_tui_prompt(
                "a long prompt that wraps inside the box nicely",
                10, width, ansi=False)
            for line in lines:
                self.assertLessEqual(len(line), width, line)
            self.assertGreaterEqual(row, 1)
            self.assertLess(col, width)

    def test_no_kitchen_jargon_on_the_face(self):
        session = CoreSession(mode="hybrid")
        session.begin_turn("scope")
        session.submit("apply", direct=True)
        out = render_tui(session.state(), ansi=False)
        for jargon in ("scope=", "seq=", "fleet:", "browser:",
                       "ap_", "build_cmd"):
            self.assertNotIn(jargon, out)
        self.assertIn("Approval needed", out)
        self.assertIn("y approve", out)

    def test_help_is_grouped_not_a_wall(self):
        proc = _run(["--help"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("Start here:", proc.stdout)
        self.assertLess(len(proc.stdout), 1200)
        proc = _run(["tui", "--help"])
        self.assertIn("model name shown", proc.stdout)
        self.assertIn("frozen scope label", proc.stdout)

    def test_narrow_40col_approval_footer_menu_intact(self):
        state = {"model": "savant", "mode": "hybrid",
                 "version": version_module.__version__,
                 "scope_hash": "abcdef", "seq": 42,
                 "items": [{"chip": "QUEUED", "lane": "build",
                            "text": "fix the parser"}],
                 "approval_pending": [
                     {"summary": "fix the parser"}]}
        out = render_tui(state, width=40, height=24, ansi=False,
                         interactive=True)
        for line in out.splitlines():
            self.assertLessEqual(len(line), 40, line)
        self.assertNotIn("…", out)
        self.assertIn("/approve /reject", out)
        self.assertIn("ctrl+c quit", out)  # cara keluar terlihat
        for jargon in ("scope", "seq", "fleet"):
            self.assertNotIn(jargon, out)
        lines, _row, col = render_tui_prompt("/e", 2, 40,
                                             ansi=False)
        for line in lines:
            self.assertLessEqual(len(line), 40, line)
        self.assertNotIn("…", "\n".join(lines))
        self.assertIn("/effort", "\n".join(lines))
        self.assertLess(col, 40)

    def test_help_grouped_in_tui(self):
        proc = _run(["tui"], "/help\nq\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        for label in ("Session:", "Work:", "Panel:", "View:"):
            self.assertIn(label, proc.stdout)
        for name in ("/mode", "/build", "/approve", "/quit"):
            self.assertIn(name, proc.stdout)

    def test_slash_commands_and_inline_approval_line_mode(self):
        proc = _run(["tui"], "/build fix it\n/approve\n"
                             "/mode plan\n/status\nq\n")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # Kartu GUI frigate diputus lewat jalur resolve yang
        # sama; home tes tanpa kunci = tidak ada model dipanggil.
        self.assertIn("Approved. The GUI card path ran",
                      proc.stdout)
        self.assertIn("No model called", proc.stdout)
        self.assertIn("mode plan", proc.stdout)
        self.assertIn("0 approval pending", proc.stdout)

    def test_wide_terminal_splits_chat_two_thirds_rail_one_third(self):
        session = CoreSession(model="savant", mode="hybrid")
        session.begin_turn("layout")
        session.submit("what do you think?")
        session.submit("fix it", direct=True)
        state = session.state()
        state["version"] = "0.10.23"
        for width in (100, 120, 160):
            out = render_tui(state, width=width, height=24,
                             ansi=False, interactive=True)
            lines = out.splitlines()
            for line in lines:
                self.assertLessEqual(len(line), width, line)
            # Rail occupies the right third, chat the left 2/3.
            self.assertEqual(tui_left_width(width),
                             width - width // 3 - 2)
            rail_at = tui_left_width(width) + 2
            self.assertTrue(any(
                len(line) > rail_at and line[rail_at] in "╭│├╰"
                for line in lines), out)
            for label in ("◆ savant", "effort", "queue",
                          "recent"):
                self.assertIn(label, out)
            # Dedupe: approval once (transcript card), keys once
            # (footer), mode not in rail, no browser-off noise.
            self.assertEqual(out.count("Approval needed"), 1)
            self.assertEqual(out.count("ctrl+c quit"), 1)
            self.assertNotIn("browser", out)
            self.assertNotIn("hybrid", out)
            self.assertIn("❯ what do you think?", out)
            prompt, _row, _col = render_tui_prompt(
                "", 0, tui_left_width(width), ansi=False)
            self.assertTrue(all(
                len(line) == tui_left_width(width)
                for line in prompt[:3]))
        # Narrow terminals stay one column, no rail box.
        for width in (40, 56, 80, 96, 99):
            out = render_tui(state, width=width, height=24,
                             ansi=False, interactive=True)
            self.assertNotIn("├─ queue", out)
            self.assertEqual(tui_left_width(width), width)
            for line in out.splitlines():
                self.assertLessEqual(len(line), width, line)


class OverhaulMatrixAndParity(unittest.TestCase):
    def _state(self):
        session = CoreSession(model="savant", mode="hybrid")
        session.begin_turn("layout")
        session.submit("what do you think?")
        session.submit("fix it", direct=True)
        state = session.state()
        state["version"] = version_module.__version__
        return state

    def test_width_height_matrix_no_overflow_no_jargon(self):
        state = self._state()
        for width in (160, 120, 100, 96, 80, 56, 40):
            for height in (36, 32, 24, 12, 8, 6):
                out = render_tui(state, width=width,
                                 height=height, ansi=False,
                                 interactive=True)
                lines = out.splitlines()
                self.assertLessEqual(len(lines), height,
                                     (width, height, out))
                for line in lines:
                    self.assertLessEqual(display_width(line),
                                         width, line)
                for jargon in ("scope", "seq", "fleet",
                               "browser off", "browser mati"):
                    self.assertNotIn(jargon, out)
                self.assertIn("ctrl+c quit", out)  # exit visible
                if width >= 100 and height >= 12:
                    self.assertIn("├─ queue", out)
                elif width >= 100:
                    self.assertIn("╭─", out)  # rail survives trim
                else:
                    self.assertNotIn("├─ queue", out)

    def test_rail_facts_only_when_real(self):
        state = self._state()
        out = render_tui(state, width=120, height=32, ansi=False)
        # Dock lists command names; facts must not appear.
        for absent in ("● alive", "memories", "checkpoints",
                       "browser"):
            self.assertNotIn(absent, out)
        state["organism"] = {"engaged": True, "memory": 7,
                             "sessions": 3}
        state["checkpoint"] = {"label": "2 checkpoints"}
        state["browser"] = {"available": True}
        out = render_tui(state, width=120, height=32, ansi=False)
        for present in ("organism", "kill switch", "7 memories",
                        "3 stored sessions", "2 checkpoints",
                        "browser provider ready"):
            self.assertIn(present, out)

    def test_unicode_width_clipping_and_cursor(self):
        state = {"model": "模型-🚀", "mode": "hybrid",
                 "items": [{"chip": "QUEUED", "lane": "discuss",
                            "text": "日本語の長いテキストです" * 6
                            + " e\u0301lan 🚀🚀🚀"}],
                 "approval_pending": [
                     {"summary": "承認が必要です" * 8}]}
        for width in (120, 100, 40):
            out = render_tui(state, width=width, height=24,
                             ansi=False, interactive=True)
            for line in out.splitlines():
                self.assertLessEqual(display_width(line), width,
                                     line)
        lines, _row, col = render_tui_prompt(
            "日本語🚀x", 4, 40, ansi=False)
        for line in lines:
            self.assertLessEqual(display_width(line), 40, line)
        self.assertEqual(col, 4 + 8)  # 3 CJK*2 + emoji*2 cells
        lines, _row, _col = render_tui_prompt(
            "日" * 30, 30, 40, ansi=False)
        for line in lines:
            self.assertLessEqual(display_width(line), 40, line)

    def test_panel_commands_real_and_honest(self):
        import sqlite3
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            (home / "sessions" / "ses_20261222_abcd1234").mkdir(
                parents=True)
            ck = home / "evolution" / "checkpoints" / "cycle1"
            ck.mkdir(parents=True)
            con = sqlite3.connect(home / "memory.db")
            con.execute("CREATE TABLE memories "
                        "(status TEXT)")
            con.executemany("INSERT INTO memories VALUES (?)",
                            [("active",), ("active",),
                             ("revoked",)])
            con.commit()
            con.close()
            env = dict(os.environ)
            env["NEUGI_MOTHERSHIP_HOME"] = tmp
            env.pop("NO_COLOR", None)
            env.pop("NEUGI_BROWSER_CDP_URL", None)
            env["NEUGI_BROWSER_BIN"] = "/nonexistent/chrome"
            proc = subprocess.run(
                [sys.executable, str(ROOT / "neugi_cli.py"),
                 "tui", "--once"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
                env={**env, "COLUMNS": "120", "LINES": "32"},
                timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("2 memories", proc.stdout)
            self.assertIn("1 stored sessions", proc.stdout)
            self.assertIn("1 evolution checkpoint", proc.stdout)
            self.assertNotIn("\x1b[", proc.stdout)
            proc = subprocess.run(
                [sys.executable, str(ROOT / "neugi_cli.py"),
                 "tui"],
                input="/queue\n/organism\n/memory\n"
                      "/checkpoint\n/browser\nq\n",
                capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
                env={**env, "COLUMNS": "80"}, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("queue empty", proc.stdout)
            self.assertIn("organism alive", proc.stdout)
            self.assertIn("2 active memories", proc.stdout)
            self.assertIn("1 evolution checkpoint",
                          proc.stdout)
            self.assertIn("no project checkpoints",
                          proc.stdout)
            self.assertIn("session resume", proc.stdout)
            self.assertIn("browser off", proc.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ)
            env["NEUGI_MOTHERSHIP_HOME"] = str(
                pathlib.Path(tmp) / "missing")
            proc = subprocess.run(
                [sys.executable, str(ROOT / "neugi_cli.py"),
                 "tui"],
                input="/organism\n/memory\n/checkpoint\nq\n",
                capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
                env=env, timeout=120)
            self.assertIn("no organism home yet", proc.stdout)
            self.assertIn("no project checkpoints on",
                          proc.stdout)
            self.assertIn("no evolution checkpoints",
                          proc.stdout)
            self.assertIn("session resume", proc.stdout)

    def test_pipe_wide_plain_no_rail_no_ansi_and_no_color(self):
        import tempfile
        env = dict(os.environ)
        env["NEUGI_MOTHERSHIP_HOME"] = tempfile.mkdtemp()
        env["COLUMNS"] = "120"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "neugi_cli.py"), "tui"],
            input="/help\nq\n", capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=ROOT, env=env, timeout=120)
        self.assertNotIn("\x1b[", proc.stdout)
        self.assertNotIn("├─ queue", proc.stdout)  # pipe = plain
        env["NO_COLOR"] = "1"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "neugi_cli.py"),
             "tui", "--once"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT, env=env,
            timeout=120)
        self.assertNotIn("\x1b[", proc.stdout)

    def test_help_40col_does_not_repeat_footer(self):
        import tempfile
        env = dict(os.environ)
        env["NEUGI_MOTHERSHIP_HOME"] = tempfile.mkdtemp()
        env["COLUMNS"] = "40"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "neugi_cli.py"), "tui"],
            input="/help\nq\n", capture_output=True, text=True, encoding="utf-8", errors="replace",
            cwd=ROOT, env=env, timeout=120)
        self.assertNotIn("Keys:", proc.stdout)
        self.assertEqual(proc.stdout.count("q quit"), 1)
        for line in proc.stdout.splitlines():
            self.assertLessEqual(display_width(line), 40, line)

    def test_slash_palette_includes_panel_commands(self):
        names = [n for n, _ in tui_completions("/")]
        for name in ("/queue", "/history", "/browser",
                     "/organism", "/memory", "/checkpoint"):
            self.assertIn(name, names)
        lines, _row, _col = render_tui_prompt(
            "/o", 2, 40, ansi=False)
        self.assertIn("/organism", "\n".join(lines))

    def test_rail_panel_full_height_dock_beside_prompt(self):
        state = self._state()
        state["organism"] = {"engaged": False, "memory": 12,
                             "sessions": 2}
        prompt, _r, _c = render_tui_prompt(
            "", 0, tui_left_width(120), ansi=False,
            placeholder="Type a message, or / for commands")
        out = render_tui(state, width=120, height=36,
                         ansi=False, interactive=True,
                         prompt_lines=prompt)
        lines = out.splitlines()
        self.assertEqual(len(lines), 36)
        rail_at = tui_left_width(120) + 2
        # Panel frame runs top to bottom, dock beside prompt.
        self.assertEqual(lines[0][rail_at], "╭")
        self.assertEqual(lines[-1][rail_at], "╰")
        self.assertTrue(lines[-1].startswith("╰─ hybrid"))
        self.assertIn("├─ keys", out)
        self.assertIn("/organism · /memory", out)
        dock = [l for l in lines if "ctrl+c quit" in l]
        self.assertEqual(len(dock), 1)  # keys one place: dock
        self.assertGreater(dock[0].index("ctrl+c quit"), rail_at)
        self.assertNotIn("enter send · ctrl+enter", out)
        for line in lines:
            self.assertLessEqual(display_width(line), 120, line)

    def test_border_one_language_dim_frame_accent_content(self):
        state = self._state()
        out = render_tui(state, width=120, height=24, ansi=True,
                         interactive=True)
        model_row = next(l for l in out.splitlines()
                         if "savant" in l)
        # Rail frame starts dim, accent only around the content.
        self.assertIn("\x1b[2m│ \x1b[0m", model_row)
        self.assertNotIn("\x1b[38;2;255;122;26m│", model_row)
        prompt, _r, _c = render_tui_prompt("", 0, 78, ansi=True)
        self.assertIn("\x1b[2m│ \x1b[0m", prompt[1])
        self.assertNotIn("\x1b[38;2;255;122;26m│", prompt[1])


if __name__ == "__main__":
    unittest.main()
