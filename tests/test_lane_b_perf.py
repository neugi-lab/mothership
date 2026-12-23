"""Lane B performa (21 Dec 2026): CLI fast path + static
gzip/ETag/cache.

Before: `neugi_cli.py --version` paid ~0.5 s of top-level
heavy imports (injection_defense -> security_core alone
~49% of import time), and static shell assets were served
raw with Cache-Control: no-store, no ETag, no gzip -- which
also made ui/sw.js cacheable() refuse runtime shell
refreshes. These tests pin the new contract without
timing assertions (wall-clock budgets belong to
perf_guard-style relative checks, not unit tests): the
fast path is proven by heavy modules staying unloaded,
not by a stopwatch.
"""
import gzip
import http.client
import pathlib
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _run_cli(argv, cwd):
    return subprocess.run(
        [sys.executable, str(ROOT / "neugi_cli.py"), *argv],
        cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


class CliFastPath(unittest.TestCase):
    def test_version_exact_output(self):
        import version
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_cli(["--version"], cwd=tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            proc.stdout,
            f"neugi-mothership {version.__version__}\n")

    def test_help_and_subcommand_help(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_cli(["--help"], cwd=tmp)
            sub = _run_cli(["fix", "--help"], cwd=tmp)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage: neugi-mothership", proc.stdout)
        self.assertIn("Start here:", proc.stdout)
        self.assertIn("tui        terminal UI", proc.stdout)
        self.assertEqual(sub.returncode, 0, sub.stderr)
        self.assertIn("--repo", sub.stdout)

    def test_import_does_not_load_heavy_modules(self):
        # The fast-path proof: importing the CLI (what
        # --version/--help effectively do) must not pull in
        # injection_defense/security_core. Attribute access
        # and direct helper calls load them on demand, with
        # the same names the old top-level imports bound.
        code = (
            "import sys\n"
            "import neugi_cli\n"
            "assert 'injection_defense' not in sys.modules\n"
            "assert 'mothership_security_core' "
            "not in sys.modules\n"
            "assert neugi_cli.defense.__name__ == "
            "'injection_defense'\n"
            "assert 'injection_defense' in sys.modules\n"
            "meter = neugi_cli.make_meter({})\n"
            "assert meter is not None\n"
            "try:\n"
            "    neugi_cli.no_such_name_xyz\n"
            "except AttributeError:\n"
            "    pass\n"
            "else:\n"
            "    raise AssertionError('missing attr')\n"
            "print('LAZY-OK')\n")
        proc = subprocess.run(
            [sys.executable, "-c", code], cwd=str(ROOT),
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)
        self.assertIn("LAZY-OK", proc.stdout)


class StaticHelpers(unittest.TestCase):
    def test_accepts_gzip(self):
        from mothership_app.app_server import _accepts_gzip
        self.assertTrue(_accepts_gzip("gzip"))
        self.assertTrue(_accepts_gzip("br, gzip;q=0.5"))
        self.assertTrue(_accepts_gzip("*"))
        self.assertFalse(_accepts_gzip("gzip;q=0"))
        self.assertFalse(_accepts_gzip("gzip;q=0, *;q=1"))
        self.assertFalse(_accepts_gzip("br"))
        self.assertFalse(_accepts_gzip(""))
        self.assertFalse(_accepts_gzip(None))

    def test_etag_matches(self):
        from mothership_app.app_server import _etag_matches
        self.assertTrue(_etag_matches('"abc"', '"abc"'))
        self.assertTrue(_etag_matches('W/"abc"', '"abc"'))
        self.assertTrue(_etag_matches('"x", "abc"', '"abc"'))
        self.assertTrue(_etag_matches("*", '"abc"'))
        self.assertFalse(_etag_matches('"xyz"', '"abc"'))
        self.assertFalse(_etag_matches("", '"abc"'))
        self.assertFalse(_etag_matches(None, '"abc"'))

    def test_cache_control_split(self):
        from mothership_app.app_server import (
            _static_cache_control)
        self.assertEqual(
            _static_cache_control("app.html"), "no-cache")
        self.assertEqual(
            _static_cache_control("sw.js"), "no-cache")
        self.assertIn(
            "max-age=3600",
            _static_cache_control("mothership-app.js"))
        self.assertIn(
            "must-revalidate",
            _static_cache_control("theme.css"))


class StaticServing(unittest.TestCase):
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

    def request(self, method, path, headers=None):
        conn = http.client.HTTPConnection(
            "127.0.0.1", self.port, timeout=15)
        try:
            conn.request(method, path, headers=headers or {})
            resp = conn.getresponse()
            return (resp.status, dict(resp.getheaders()),
                    resp.read())
        finally:
            conn.close()

    def test_gzip_text_asset(self):
        status, headers, body = self.request(
            "GET", "/mothership-app.js",
            {"Accept-Encoding": "gzip"})
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Content-Encoding"),
                         "gzip")
        self.assertEqual(headers.get("Vary"),
                         "Accept-Encoding")
        self.assertIn("max-age=3600",
                      headers.get("Cache-Control", ""))
        self.assertNotIn("no-store",
                         headers.get("Cache-Control", ""))
        etag = headers.get("ETag", "")
        self.assertTrue(etag.endswith('-gz"'), etag)
        raw = (ROOT / "ui" / "mothership-app.js").read_bytes()
        self.assertEqual(gzip.decompress(body), raw)
        self.assertLess(len(body), len(raw) // 2)
        self.assertEqual(int(headers["Content-Length"]),
                         len(body))

    def test_identity_and_etag_revalidation(self):
        status, headers, body = self.request(
            "GET", "/mothership-app.js")
        self.assertEqual(status, 200)
        self.assertNotIn("Content-Encoding", headers)
        etag = headers["ETag"]
        self.assertFalse(etag.endswith('-gz"'), etag)
        self.assertEqual(
            body,
            (ROOT / "ui" / "mothership-app.js").read_bytes())
        # Matching validator: 304, empty body, same ETag.
        status, headers, body = self.request(
            "GET", "/mothership-app.js",
            {"If-None-Match": etag})
        self.assertEqual(status, 304)
        self.assertEqual(body, b"")
        self.assertEqual(headers.get("ETag"), etag)
        self.assertIn("max-age=3600",
                      headers.get("Cache-Control", ""))
        # Weak form and stale validator.
        status, _, _ = self.request(
            "GET", "/mothership-app.js",
            {"If-None-Match": "W/" + etag})
        self.assertEqual(status, 304)
        status, _, body = self.request(
            "GET", "/mothership-app.js",
            {"If-None-Match": '"stale"'})
        self.assertEqual(status, 200)
        self.assertTrue(body)

    def test_gzip_refused_by_q0(self):
        status, headers, _ = self.request(
            "GET", "/mothership-app.js",
            {"Accept-Encoding": "gzip;q=0"})
        self.assertEqual(status, 200)
        self.assertNotIn("Content-Encoding", headers)

    def test_html_and_sw_no_cache_but_revalidatable(self):
        for path in ("/app.html", "/sw.js"):
            status, headers, body = self.request(
                "GET", path, {"Accept-Encoding": "gzip"})
            self.assertEqual(status, 200, path)
            self.assertEqual(headers.get("Cache-Control"),
                             "no-cache", path)
            self.assertTrue(headers.get("ETag"), path)
            status, _, body = self.request(
                "GET", path,
                {"Accept-Encoding": "gzip",
                 "If-None-Match": headers["ETag"]})
            self.assertEqual(status, 304, path)
            self.assertEqual(body, b"", path)

    def test_binary_asset_not_gzipped_but_cacheable(self):
        status, headers, body = self.request(
            "GET", "/neugi-mothership-icon-192.png",
            {"Accept-Encoding": "gzip"})
        self.assertEqual(status, 200)
        self.assertNotIn("Content-Encoding", headers)
        self.assertIn("max-age=3600",
                      headers.get("Cache-Control", ""))
        self.assertTrue(headers.get("ETag"))

    def test_head_matches_get_headers(self):
        _, get_headers, get_body = self.request(
            "GET", "/theme.css",
            {"Accept-Encoding": "gzip"})
        status, headers, body = self.request(
            "HEAD", "/theme.css",
            {"Accept-Encoding": "gzip"})
        self.assertEqual(status, 200)
        self.assertEqual(body, b"")
        self.assertEqual(headers.get("ETag"),
                         get_headers.get("ETag"))
        self.assertEqual(int(headers["Content-Length"]),
                         len(get_body))
        status, _, body = self.request(
            "HEAD", "/theme.css",
            {"Accept-Encoding": "gzip",
             "If-None-Match": headers["ETag"]})
        self.assertEqual(status, 304)
        self.assertEqual(body, b"")

    def test_api_stays_no_store(self):
        status, headers, _ = self.request(
            "GET", "/api/health",
            {"X-Neugi-Token": self.app.token,
             "Accept-Encoding": "gzip"})
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("Cache-Control"),
                         "no-store")
        self.assertNotIn("ETag", headers)
        self.assertNotIn("Content-Encoding", headers)

    def test_sw_cacheable_contract_aligned(self):
        # sw.js cacheable() rejects no-store/private; the
        # server now serves shell assets cacheable, so the
        # runtime refresh path can actually store them.
        sw = (ROOT / "ui" / "sw.js").read_text(
            encoding="utf-8")
        self.assertIn('control.includes("no-store")', sw)
        self.assertIn("no-cache", sw)
        self.assertIn("max-age=3600", sw)


if __name__ == "__main__":
    unittest.main()
