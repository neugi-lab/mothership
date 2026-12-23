"""Lane B P2 fix-all regression (21 Dec 2026, Reto bundle).

1. Absolute/traversal/symlink paths: consistent 403 on the
   confined file/IDE surface, containment unchanged.
2. Over-redaction precision: word+version tokens survive
   standalone and beside a secret label that does not bind
   them as its value; label-bound and shaped secrets still die.
3. Voice effective only when a real provider is ready.
4. Desktop launch never claims a verified connection.
5. SIGTERM graceful shutdown, state intact.
6. Empty-reply copy honest per mode (mock is not Savant).
"""
import contextlib
import io
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent))

import injection_defense
from mothership_workspace.confined_fs import (
    ConfinedWorkspace, WorkspaceError)


def _j(*parts):
    return "".join(parts)


class AbsolutePath403(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name) / "ws"
        self.root.mkdir()
        (self.root / "notes.md").write_text(
            "hello\n", newline="\n")
        self.ws = ConfinedWorkspace(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def _status(self, fn, *args, **kwargs):
        with self.assertRaises(WorkspaceError) as ctx:
            fn(*args, **kwargs)
        return ctx.exception.status

    def test_absolute_read_is_403_not_stripped_404(self):
        self.assertEqual(
            self._status(self.ws.read_file, "/etc/passwd"), 403)
        self.assertEqual(
            self._status(self.ws.read_file, "//etc/passwd"), 403)
        self.assertEqual(
            self._status(self.ws.read_file, "/notes.md"), 403)

    def test_absolute_write_is_403_and_creates_nothing(self):
        self.assertEqual(self._status(
            self.ws.write_file, "/tmp/evil.txt", "x",
            create_parents=True), 403)
        self.assertFalse((self.root / "tmp").exists())
        self.assertEqual(self._status(
            self.ws.write_file, "/notes.md", "x"), 403)
        self.assertEqual(
            (self.root / "notes.md").read_text(encoding="utf-8"), "hello\n")

    def test_traversal_and_validate_and_tree_403(self):
        self.assertEqual(self._status(
            self.ws.read_file, "../outside.txt"), 403)
        self.assertEqual(self._status(
            self.ws.read_file, "a/../../outside.txt"), 403)
        self.assertEqual(self._status(
            self.ws.validate_path, "/abs/path.txt"), 403)
        self.assertEqual(self._status(
            self.ws.tree, "/etc"), 403)
        self.assertEqual(self._status(self.ws.tree, "/"), 403)
        self.assertEqual(self._status(
            self.ws.read_file, "C:\\Windows\\win.ini"), 403)

    def test_symlink_escape_still_403(self):
        outside = pathlib.Path(self.tmp.name) / "outside.txt"
        outside.write_text("secret-ish\n", newline="\n")
        try:
            os.symlink(outside, self.root / "link.txt")
            os.symlink(pathlib.Path(self.tmp.name),
                       self.root / "linkdir")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks unavailable")
        self.assertEqual(self._status(
            self.ws.read_file, "link.txt"), 403)
        self.assertEqual(self._status(
            self.ws.read_file, "linkdir/outside.txt"), 403)
        self.assertEqual(self._status(
            self.ws.write_file, "linkdir/new.txt", "x"), 403)

    def test_relative_paths_still_work(self):
        self.assertEqual(
            self.ws.read_file("notes.md")["text"], "hello\n")
        self.assertEqual(
            self.ws.read_file("./notes.md")["path"], "notes.md")
        out = self.ws.write_file("sub/new.md", "hi\n",
                                 create_parents=True)
        self.assertTrue(out["created"])
        self.assertEqual(self.ws.tree("")["root_name"], "ws")
        self.assertEqual(self.ws.tree(".")["root_name"], "ws")


class OverRedactionPrecision(unittest.TestCase):
    BENIGN = [
        "kubernetes128 is our cluster version",
        "production16 rollout finished",
        "deploy kubernetes128 and production16 today",
        "postgres16 password rotation done",
        "the password for postgres16 was rotated",
        "Kubernetes128 cluster upgraded",
        "upgrade to postgres16 before friday",
        "sandi untuk postgres16 sudah dirotasi",
        "password rotation for postgres16 is done",
    ]
    # (text, secret that must not survive)
    SECRET = [
        (_j("pass", "word: sunshine2024"), "sunshine2024"),
        (_j("pass", "word sunshine2024"), "sunshine2024"),
        (_j("pass", "word is sunshine2024"), "sunshine2024"),
        (_j("sunshine2024 is the pass", "word"), "sunshine2024"),
        (_j("tok", "en kubernetes128"), "kubernetes128"),
        (_j("sandi postgres16"), "postgres16"),
        ("standalone Xk9mQ2wZ8pL4nR7t here", "Xk9mQ2wZ8pL4nR7t"),
        ("standalone MotherShip123456 here", "MotherShip123456"),
        (_j("api", " key Xk9mQ2wZ8pL4nR7t end"),
         "Xk9mQ2wZ8pL4nR7t"),
    ]

    def test_word_version_tokens_survive(self):
        for text in self.BENIGN:
            with self.subTest(text=text):
                self.assertEqual(
                    injection_defense.redact_secrets(text), text)

    def test_label_bound_and_shaped_secrets_still_die(self):
        for text, secret in self.SECRET:
            with self.subTest(text=text):
                self.assertNotIn(
                    secret,
                    injection_defense.redact_secrets(text))


class VoiceEffectiveHonest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        from mothership_app.app_server import MotherShipApp
        self.app = MotherShipApp(
            pathlib.Path(self.tmp.name) / "home")
        self.app.set_setting("experimental_voice_control", True)

    def tearDown(self):
        self.app.close()
        self.tmp.cleanup()

    def test_effective_false_when_provider_unavailable(self):
        with mock.patch.object(
                self.app, "_voice_provider",
                return_value={
                    "available": False, "provider": None,
                    "reason": "no local voice provider"}):
            feature = self.app.experimental_status()[
                "features"]["voice_control"]
        self.assertTrue(feature["opt_in"])
        self.assertFalse(feature["provider_available"])
        self.assertFalse(feature["effective"])
        self.assertIn("no local voice provider",
                      feature["reason"])

    def test_effective_true_only_when_provider_ready(self):
        with mock.patch.object(
                self.app, "_voice_provider",
                return_value={
                    "available": True,
                    "provider": "keyless-local",
                    "reason": "keyless local voice ready"}):
            feature = self.app.experimental_status()[
                "features"]["voice_control"]
        self.assertTrue(feature["effective"])


class DesktopHonestCopy(unittest.TestCase):
    def _launch(self, browser):
        import mothership_desktop
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        opened = []
        out = io.StringIO()
        with mock.patch.object(
                mothership_desktop, "find_browser",
                return_value=browser):
            with contextlib.redirect_stdout(out):
                report = mothership_desktop.launch(
                    home=pathlib.Path(tmp.name) / "home",
                    seconds=0.05,
                    opener=lambda target, kind: opened.append(
                        (target, kind)))
        return report, out.getvalue(), opened

    def test_no_browser_never_claims_connected(self):
        report, text, opened = self._launch((None, None))
        self.assertNotIn("Connected automatically", text)
        self.assertIn("no Chromium-family browser", text)
        self.assertFalse(report["connected"])
        self.assertEqual(report["window"],
                         "default-browser-fallback")
        self.assertEqual(opened[0][1],
                         "default-browser-fallback")

    def test_browser_handoff_is_not_verified_connection(self):
        report, text, opened = self._launch(
            ("/usr/bin/chromium", "app-mode"))
        self.assertNotIn("Connected automatically", text)
        self.assertIn("not verified", text)
        self.assertFalse(report["connected"])
        self.assertTrue(report["connect_code_handed_off"])
        self.assertEqual(report["window"], "app-mode")


class SigtermGraceful(unittest.TestCase):
    def test_sigterm_exits_zero_and_state_intact(self):
        # Windows cannot deliver SIGTERM from another process
        # to a Python handler: Popen.send_signal(SIGTERM) is
        # TerminateProcess (exit 1, no handler). The graceful
        # console path there is CTRL_BREAK_EVENT -> SIGBREAK
        # in a new process group. POSIX keeps real SIGTERM.
        windows = sys.platform == "win32"
        repo = pathlib.Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp) / "home"
            setup = (
                "import pathlib,sys;"
                f"sys.path.insert(0,{str(repo)!r});"
                "from mothership_app.app_server import "
                "MotherShipApp;"
                f"app=MotherShipApp(pathlib.Path({str(home)!r}));"
                "app.set_setting('voice_replies', True);"
                "app.close()")
            subprocess.run([sys.executable, "-c", setup],
                           check=True, timeout=60,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
            code = (
                "import pathlib,sys;"
                f"sys.path.insert(0,{str(repo)!r});"
                "from mothership_app.app_server import serve;"
                f"raise SystemExit(serve(pathlib.Path({str(home)!r}),"
                " port=0))")
            popen_kw = {}
            if windows:
                popen_kw["creationflags"] = (
                    subprocess.CREATE_NEW_PROCESS_GROUP)
            proc = subprocess.Popen(
                [sys.executable, "-c", code],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                **popen_kw)
            try:
                deadline = time.monotonic() + 30
                banner = ""
                while time.monotonic() < deadline:
                    line = proc.stdout.readline()
                    if not line:
                        break
                    banner += line
                    if "app:" in line:
                        break
                self.assertIn("app:", banner)
                if windows:
                    proc.send_signal(
                        signal.CTRL_BREAK_EVENT)
                else:
                    proc.send_signal(signal.SIGTERM)
                out, _ = proc.communicate(timeout=20)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
            self.assertEqual(proc.returncode, 0, out)
            self.assertIn(
                "SIGBREAK" if windows else "SIGTERM", out)
            check = (
                "import pathlib,sys;"
                f"sys.path.insert(0,{str(repo)!r});"
                "from mothership_app.app_server import "
                "MotherShipApp;"
                f"app=MotherShipApp(pathlib.Path({str(home)!r}));"
                "print(app.settings.get('voice_replies'));"
                "app.close()")
            got = subprocess.run(
                [sys.executable, "-c", check], check=True,
                timeout=60, capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertIn("True", got.stdout)


class EmptyReplyCopyHonest(unittest.TestCase):
    def _events(self, mode, transport):
        from mothership_app import chat_transport
        return list(chat_transport.stream_chat_events(
            "hello", snap_client=chat_transport.DummySnapClient(),
            transport=transport, mode=mode))

    def test_mock_empty_reply_is_not_savant_twice(self):
        events = self._events("mock", lambda messages: iter([]))
        errors = [e for e in events if e["type"] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertNotIn("Savant", errors[0]["message"])
        self.assertNotIn("twice", errors[0]["message"])
        self.assertIn("mock", errors[0]["message"].lower())
        self.assertEqual(
            [e for e in events if e["type"] == "retry"], [])

    def test_mock_empty_reply_indonesian_honest(self):
        from mothership_app import chat_transport
        events = list(chat_transport.stream_chat_events(
            "halo", persona={"language": "id"},
            snap_client=chat_transport.DummySnapClient(),
            transport=lambda messages: iter([]), mode="mock"))
        errors = [e for e in events if e["type"] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertNotIn("Savant", errors[0]["message"])
        self.assertNotIn("dua kali", errors[0]["message"])


if __name__ == "__main__":
    unittest.main()
