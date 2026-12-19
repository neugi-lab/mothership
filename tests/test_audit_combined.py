"""Combined reaudit regressions (ed44d18 P1/P2/P3 + app shell).

P1-1 Windows backslash --test-cmd, P1-2 one home contract,
P1-3 measured-claim provenance, P2-4 exclusive port bind,
P2-5 aborted-connection silence, P2-6 mic click feedback,
P3 signing docs. Physical mic/ear/Mac/signing stay residuals.
"""
import os
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import neugi_cli
from mothership_app.app_server import ExclusiveThreadingHTTPServer


class TestCmdSplitTest(unittest.TestCase):
    def test_windows_backslash_path_survives(self):
        argv = neugi_cli.split_command(
            r"C:\Tools\Python\python.exe -m unittest", _nt=True)
        self.assertEqual(
            argv, [r"C:\Tools\Python\python.exe", "-m", "unittest"])

    def test_windows_quoted_path_with_spaces(self):
        argv = neugi_cli.split_command(
            r'"C:\Program Files\Python\python.exe" -m unittest',
            _nt=True)
        self.assertEqual(
            argv[0], r"C:\Program Files\Python\python.exe")

    def test_posix_split_unchanged(self):
        self.assertEqual(
            neugi_cli.split_command("python3 -m unittest", _nt=False),
            ["python3", "-m", "unittest"])

    def test_unparseable_is_human_error(self):
        with self.assertRaises(SystemExit):
            neugi_cli.split_command('python3 "unterminated',
                                   _nt=False)


class HomeContractTest(unittest.TestCase):
    def _args(self):
        return types.SimpleNamespace(home=None, organism_home=None)

    def test_canonical_env_wins_everywhere(self):
        env = {"NEUGI_MOTHERSHIP_HOME": "/tmp/canon-home",
               "NEUGI_HOME": "/tmp/legacy-home"}
        with mock.patch.dict(os.environ, env, clear=False):
            canon = pathlib.Path("/tmp/canon-home")
            self.assertEqual(neugi_cli._app_home(self._args()), canon)
            self.assertEqual(
                neugi_cli._settings_home(self._args()), canon)
            self.assertEqual(
                neugi_cli.organism_home(self._args()), canon)

    def test_legacy_alias_still_honoured(self):
        env = {"NEUGI_HOME": "/tmp/legacy-home"}
        with mock.patch.dict(os.environ, env, clear=False):
            os.environ.pop("NEUGI_MOTHERSHIP_HOME", None)
            self.assertEqual(
                neugi_cli._app_home(self._args()),
                pathlib.Path("/tmp/legacy-home"))


class ExclusiveBindTest(unittest.TestCase):
    def test_second_bind_same_port_refused(self):
        from http.server import BaseHTTPRequestHandler

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

        first = ExclusiveThreadingHTTPServer(
            ("127.0.0.1", 0), Handler)
        try:
            port = first.server_address[1]
            with self.assertRaises(OSError):
                ExclusiveThreadingHTTPServer(
                    ("127.0.0.1", port), Handler)
        finally:
            first.server_close()

    def test_handle_error_swallows_abort(self):
        from http.server import BaseHTTPRequestHandler

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

        server = ExclusiveThreadingHTTPServer(
            ("127.0.0.1", 0), Handler)
        try:
            try:
                raise ConnectionAbortedError(10053, "aborted")
            except ConnectionAbortedError:
                # Must return quietly, no traceback re-raise.
                server.handle_error(None, ("127.0.0.1", 1))
        finally:
            server.server_close()


class DocsAndMicTest(unittest.TestCase):
    def test_measured_provenance_linked(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("docs/MEASURED.md", readme)
        measured = (ROOT / "docs" / "MEASURED.md").read_text(
            encoding="utf-8")
        self.assertIn("not from", measured)
        self.assertIn("1,071,526", measured)
        self.assertIn("analogous", measured)

    def test_mic_click_feedback(self):
        js = (ROOT / "ui" / "mothership-app.js").read_text(
            encoding="utf-8")
        self.assertIn("Opening microphone", js)
        self.assertIn("setVoiceBtn(true)", js)
        self.assertIn("aria-pressed", js)
        css = (ROOT / "ui" / "app-shell.css").read_text(
            encoding="utf-8")
        self.assertIn("#voice-btn.recording", css)

    def test_windows_scripts_ship_crlf(self):
        # .gitattributes eol=crlf + SHA256SUMS CRLF hashes: a
        # LF-only .ps1/.bat breaks package_check in a fresh
        # git checkout (v0.9.4 CI install-smoke failure).
        for pattern in ("*.ps1", "*.bat"):
            for path in ROOT.glob(pattern):
                data = path.read_bytes()
                self.assertEqual(
                    data.count(b"\n"), data.count(b"\r\n"),
                    f"{path.name} must ship CRLF")

    def test_version_consistent(self):
        from version import __version__
        get_sh = (ROOT / "get.sh").read_text(encoding="utf-8")
        self.assertIn(f"v{__version__}", get_sh)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"pinned v{__version__}", readme)

    def test_signing_bypass_documented(self):
        install = (ROOT / "docs" / "INSTALL.md").read_text(
            encoding="utf-8")
        self.assertIn("More info", install)
        self.assertIn("Run anyway", install)
        self.assertIn("Privacy & Security", install)


if __name__ == "__main__":
    unittest.main()
