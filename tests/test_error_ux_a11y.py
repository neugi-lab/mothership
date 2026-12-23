"""Error-UX + a11y contract (BRUTAL-REPORT v0.10.11 sections
5/17/20/11d): oversize body gets a readable 413 JSON instead
of a connection abort, a tampered sealed store refuses with a
human message (fail-closed, exit 2, no traceback), and the app
shell keeps one nav landmark, a labelled attach input,
aria-current on the active view, and rail labels that really
follow the language switch."""
import http.client
import json
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


class OversizeBody413(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mothership_app.app_server import (
            MotherShipApp, make_server)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.app = MotherShipApp(
            pathlib.Path(cls.tmp.name) / "home")
        cls.server = make_server(cls.app, port=0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.app.close()
        cls.tmp.cleanup()

    def post(self, path, body, token=None):
        conn = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=15)
        try:
            conn.request("POST", path, body=body, headers={
                "Content-Type": "application/json",
                "X-Neugi-Token": token or self.app.token})
            resp = conn.getresponse()
            return resp.status, resp.read()
        finally:
            conn.close()

    def test_2mb_to_browser_gets_readable_413_json(self):
        # Audit shape: 2 MiB to /api/browser (cap 256 KiB).
        # Before the drain fix the client died with
        # BrokenPipe/WinError 10053 and never saw the 413.
        body = b'{"x":"' + b"A" * (2 * 1024 * 1024) + b'"}'
        status, raw = self.post("/api/browser", body)
        self.assertEqual(status, 413)
        payload = json.loads(raw)
        self.assertEqual(payload["limit_bytes"], 256 * 1024)
        self.assertEqual(payload["received_bytes"], len(body))
        self.assertIn("too large", payload["error"])

    def test_slow_drip_oversize_still_gets_413(self):
        body = b'{"x":"' + b"A" * (2 * 1024 * 1024) + b'"}'
        sock = socket.create_connection(
            ("127.0.0.1", self.port), timeout=15)
        try:
            head = (
                f"POST /api/browser HTTP/1.1\r\n"
                f"Host: 127.0.0.1:{self.port}\r\n"
                "Content-Type: application/json\r\n"
                f"X-Neugi-Token: {self.app.token}\r\n"
                f"Content-Length: {len(body)}\r\n\r\n").encode()
            sock.sendall(head + body[:65536])
            time.sleep(0.3)
            sock.sendall(body[65536:])
            chunks = []
            while True:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                chunks.append(chunk)
        finally:
            sock.close()
        received = b"".join(chunks)
        self.assertIn(b" 413 ", received.split(b"\r\n", 1)[0])
        self.assertIn(b'"limit_bytes": 262144', received)

    def test_unauthenticated_oversize_gets_readable_401(self):
        body = b'{"x":"' + b"A" * (1024 * 1024) + b'"}'
        status, raw = self.post(
            "/api/browser", body, token="wrong-token")
        self.assertEqual(status, 401)
        self.assertIn("token required",
                      json.loads(raw)["error"])

    def test_empty_body_is_400_not_413(self):
        status, raw = self.post("/api/browser", b"")
        self.assertEqual(status, 400)
        self.assertIn("json required", json.loads(raw)["error"])

    def test_caps_unchanged(self):
        from mothership_app import app_server
        self.assertEqual(app_server.MAX_BODY, 64 * 1024)
        self.assertEqual(app_server.MAX_BODY_WORKSPACE,
                         768 * 1024)


class TamperHumanMessage(unittest.TestCase):
    def make_tampered_home(self):
        from mothership_app.app_server import MotherShipApp
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = pathlib.Path(tmp.name) / "home"
        MotherShipApp(home).close()
        settings = home / "settings.json"
        raw = bytearray(settings.read_bytes())
        idx = raw.find(b'"content_hmac"')
        pos = raw.find(b'"', raw.find(b":", idx) + 1) + 1
        raw[pos] = ord("0") if raw[pos] != ord("0") else ord("1")
        settings.write_bytes(bytes(raw))
        return home, settings, bytes(raw)

    def run_cli(self, argv):
        return subprocess.run(
            [sys.executable, *argv], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=120, cwd=str(ROOT))

    def assert_human_refusal(self, proc, settings):
        self.assertEqual(proc.returncode, 2, proc.stderr)
        combined = proc.stdout + proc.stderr
        self.assertNotIn("Traceback", combined)
        self.assertIn("refused to start", combined)
        self.assertIn("integrity check", combined)
        self.assertIn(str(settings), combined)
        self.assertIn("tampered settings store", combined)

    def test_cli_app_and_settings(self):
        home, settings, tampered = self.make_tampered_home()
        for argv in (
                [str(ROOT / "neugi_cli.py"), "app",
                 "--home", str(home), "--port", "0",
                 "--seconds", "1"],
                [str(ROOT / "neugi_cli.py"), "settings",
                 "--home", str(home), "list"]):
            self.assert_human_refusal(
                self.run_cli(argv), settings)
        # Fail-closed: the tampered file was not trusted,
        # repaired, or overwritten.
        self.assertEqual(settings.read_bytes(), tampered)

    def test_desktop_shell(self):
        home, settings, _ = self.make_tampered_home()
        proc = self.run_cli(
            [str(ROOT / "mothership_desktop.py"),
             "--home", str(home), "--seconds", "1"])
        self.assert_human_refusal(proc, settings)

    def test_typed_error_stays_pattern_error(self):
        from mothership_trust._patterns import (
            JsonStore, PatternError, SealedStoreError,
            describe_sealed_store_failure)
        self.assertTrue(issubclass(
            SealedStoreError, PatternError))
        home, settings, _ = self.make_tampered_home()
        with self.assertRaises(SealedStoreError) as caught:
            JsonStore(settings, "settings")
        message = describe_sealed_store_failure(caught.exception)
        self.assertIn(str(settings), message)
        self.assertIn("move", message)


class AppShellA11y(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = read("ui/app.html")
        cls.js = read("ui/mothership-app.js")

    def test_one_nav_landmark(self):
        navs = re.findall(r"<nav\b[^>]*>", self.html)
        self.assertEqual(len(navs), 1, navs)
        self.assertIn('aria-label="App sections"', navs[0])
        # Proof links: labelled group inside the one landmark.
        self.assertRegex(
            self.html,
            r'<div class="surfaces" role="group" '
            r'aria-label="MotherShip surfaces">')

    def test_composer_attach_labelled(self):
        tag = re.search(
            r'<input id="composer-attach"[^>]*>', self.html)
        self.assertIsNotNone(tag)
        self.assertIn('aria-label="Attach text files"',
                      tag.group(0))

    def test_aria_current_static_and_dynamic(self):
        # Static shell: exactly one current item (the App
        # proof link) before JS runs.
        self.assertEqual(len(re.findall(
            r'<a href="app\.html" aria-current="page">',
            self.html)), 1)
        # show() moves aria-current to the active rail button
        # and clears the proof group (Chromium-proven).
        self.assertIn(
            'if(on)b.setAttribute("aria-current","page");',
            self.js)
        self.assertIn(
            'else b.removeAttribute("aria-current");', self.js)

    def test_language_switch_reaches_rail_labels(self):
        # Regression pin: labels live in span.nav-text; the
        # old direct-text-node search never matched, so the
        # rail stayed English after switching to Bahasa
        # Indonesia (Chromium-proven before/after).
        self.assertIn('b.querySelector(".nav-text")', self.js)
        self.assertIn("setLabel(b,label,label)", self.js)
        for label in ("Obrolan", "Berkas", "Pengaturan",
                      "Bukti", "Kerja"):
            self.assertIn(label, self.js)

    def test_language_switch_covers_settings_headings_labels(self):
        # Reaudit v0.10.12 lane B: Bahasa Indonesia used to
        # change only the nav; Settings headings/labels stayed
        # English. Every SETTINGS key now has an Indonesian
        # label, badge and help line in the one I18N dict, every
        # data-i18n heading exists in both languages (switching
        # back restores English), and applyLanguage re-renders
        # the settings list itself so the switch needs no reload
        # from any caller.
        id_block = self.js.split('"Bahasa Indonesia":{', 1)[1]
        id_block, en_block = id_block.split("\n English:{", 1)
        settings = self.js.split("const SETTINGS=[", 1)[1]
        settings = settings.split("function renderSettings()", 1)[0]
        keys = re.findall(r'\{key:"(\w+)"', settings)
        self.assertGreaterEqual(len(keys), 17)
        for key in keys:
            self.assertGreaterEqual(
                len(re.findall(rf"\b{key}:\"", id_block)), 3,
                f"{key} lacks id label/badge/help")
        i18n_keys = set(re.findall(
            r'data-i18n(?:-aria)?="(\w+)"', self.html))
        self.assertGreaterEqual(len(i18n_keys), 10)
        for key in i18n_keys:
            self.assertIn(f'{key}:"', id_block)
            self.assertIn(f'{key}:"', en_block)
        apply_body = self.js.split(
            "function applyLanguage(){", 1)[1].split(
            "const SETTINGS=[", 1)[0]
        self.assertIn("[data-i18n]", apply_body)
        self.assertIn("renderSettings();", apply_body)
        self.assertIn("tanpa muat ulang", id_block)


if __name__ == "__main__":
    unittest.main()
