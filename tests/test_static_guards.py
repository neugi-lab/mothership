"""Static guards (auditor roadmap lane 1, 19 Dec 2026).

Cheap, dependency-free tripwires that run on every OS in the
unittest matrix, including Windows: CSP shape + inline-script
hashes, one honest <title> per surface, the shared 9-link nav,
no token material in shipped HTML/JS or server logs, and the
Windows path/CRLF/PATHEXT/port facts the install smoke relies
on. These complement tests/test_ui_csp_first_run.py and
test_app_shell.py; the real browser proof lives in
tests/e2e_browser_smoke.py (Playwright, CI job `browser`).

Honest scope: static text checks. They prove the shipped bytes
keep the invariants, not that a browser renders them; that is
the E2E smoke's job.
"""
import base64
import hashlib
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
SURFACES = ["index.html", "app.html", "feed.html", "editor.html",
            "workspace.html", "inspector.html", "memory.html",
            "meter.html", "v050.html"]
# Surfaces that talk to the loopback API; the rest are recorded
# data and must not be able to connect anywhere at all.
CONNECTED = {"app.html", "editor.html", "feed.html"}


def _pages():
    return {p.name: p.read_text(encoding="utf-8")
            for p in sorted(UI.glob("*.html"))}


def _csp(html):
    m = re.search(
        r'Content-Security-Policy" content="([^"]+)"', html)
    if not m:
        return {}
    out = {}
    for part in m.group(1).split(";"):
        bits = part.strip().split()
        if bits:
            out[bits[0]] = bits[1:]
    return out


class CspGuardTest(unittest.TestCase):
    def test_surface_set_is_exactly_the_nine(self):
        self.assertEqual(sorted(_pages()), sorted(SURFACES))

    def test_csp_shape_every_surface(self):
        for name, html in _pages().items():
            csp = _csp(html)
            self.assertTrue(csp, f"{name}: no CSP meta")
            self.assertEqual(csp.get("default-src"), ["'self'"],
                             name)
            self.assertEqual(csp.get("base-uri"), ["'none'"],
                             name)
            self.assertEqual(csp.get("form-action"), ["'none'"],
                             name)
            script = csp.get("script-src", [])
            self.assertIn("'self'", script, name)
            # No escape hatches: an inline script must earn its
            # place with an exact hash, never a blanket allow.
            self.assertNotIn("'unsafe-inline'", script, name)
            self.assertNotIn("'unsafe-eval'", script, name)
            for src in script:
                if src != "'self'":
                    self.assertRegex(
                        src, r"^'sha256-[A-Za-z0-9+/=]+'$",
                        f"{name}: unexpected script-src {src}")
            connect = csp.get("connect-src")
            if name in CONNECTED:
                self.assertEqual(connect, ["'self'"], name)
            else:
                self.assertEqual(connect, ["'none'"], name)

    def test_inline_script_hashes_exact_and_no_stale_hash(self):
        for name, html in _pages().items():
            scripts = re.findall(r"<script>(.*?)</script>",
                                 html, re.S)
            hashes = [s.strip("'").removeprefix("sha256-")
                      for s in _csp(html).get("script-src", [])
                      if s.startswith("'sha256-")]
            digests = [base64.b64encode(
                hashlib.sha256(s.encode()).digest()).decode()
                for s in scripts]
            # Exact both ways: a missing hash is a dead page, a
            # stale hash is a silent widening of script-src.
            self.assertEqual(sorted(digests), sorted(hashes),
                             f"{name}: inline scripts vs CSP "
                             "hashes differ")

    def test_no_inline_handlers_or_external_resources(self):
        # Inline on*= handlers and javascript: URLs are blocked
        # by the CSP above; shipping them means dead controls.
        for name, html in _pages().items():
            self.assertNotRegex(html, r"\son\w+=\"", name)
            self.assertNotIn("javascript:", html.lower(), name)
            ext = re.findall(
                r'(?:src|href)="(https?://[^"]+)"', html)
            self.assertEqual(ext, [],
                             f"{name}: external resource {ext}")


class TitleNavGuardTest(unittest.TestCase):
    def test_one_title_per_surface(self):
        for name, html in _pages().items():
            titles = re.findall(r"<title>([^<]*)</title>", html)
            self.assertEqual(len(titles), 1, name)
            self.assertIn("NeuGI MotherShip", titles[0], name)
            self.assertGreater(len(titles[0].strip()), 12, name)

    def test_nav_links_all_nine_surfaces(self):
        for name, html in _pages().items():
            for target in SURFACES:
                self.assertIn(f'href="{target}"', html,
                              f"{name} nav missing {target}")
            # Nav targets are files that actually ship.
            for target in SURFACES:
                self.assertTrue((UI / target).is_file(), target)


class TokenGuardTest(unittest.TestCase):
    def test_no_token_material_in_shipped_ui(self):
        # The per-run token is minted at runtime; shipped bytes
        # must carry no token value, only the fragment handoff
        # + scrub + sessionStorage (never localStorage).
        for path in sorted(UI.iterdir()):
            if path.suffix not in (".html", ".js"):
                continue
            text = path.read_text(encoding="utf-8")
            self.assertNotRegex(
                text, r"#token=[A-Za-z0-9_-]{8,}", path.name)
            self.assertNotIn(
                'localStorage.setItem("neugi-token"', text,
                path.name)
            self.assertNotIn(
                "localStorage.getItem(\"neugi-token\"", text,
                path.name)
        app = (UI / "mothership-app.js").read_text(
            encoding="utf-8")
        self.assertIn('sessionStorage.setItem("neugi-token"',
                      app)
        self.assertIn("history.replaceState", app)

    def test_server_never_logs_token(self):
        server = (ROOT / "mothership_app" / "app_server.py"
                  ).read_text(encoding="utf-8")
        # Request logging is opt-in debug only, so the token
        # (header / fragment) cannot land in a log by default.
        self.assertIn("def log_message", server)
        self.assertIn('os.environ.get("NEUGI_APP_DEBUG")',
                      server)
        self.assertNotRegex(server, r"logging\.\w+\([^)]*token")
        # The fragment-token URL is constructed only for the
        # serve() open-links printed to the starter's own
        # terminal (app + editor); nowhere else in the server.
        self.assertEqual(server.count("#token="), 2)

    def test_token_print_sites_are_allowlisted(self):
        # The token is printed only to the terminal of the
        # human who started the server: serve() open-links +
        # manual fallback, and the desktop launcher fallback.
        # Any new print site is a leak to review, so the exact
        # allowlist is pinned via AST (multi-line prints
        # included). logging.* with a token is never allowed.
        import ast
        hits = []
        for path in sorted(ROOT.rglob("*.py")):
            if "__pycache__" in path.parts or \
                    "tests" in path.parts:
                continue
            src = path.read_text(encoding="utf-8",
                                 errors="replace")
            self.assertNotRegex(
                src, r"logging\.\w+\([^)]*\.token\b",
                path.relative_to(ROOT).as_posix())
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and \
                        getattr(node.func, "id", None) == \
                        "print":
                    seg = ast.get_source_segment(src, node) \
                        or ""
                    if ".token" in seg:
                        hits.append(
                            path.relative_to(ROOT).as_posix())
        self.assertEqual(
            hits,
            ["mothership_app/app_server.py"] * 3 +
            ["mothership_desktop.py"], hits)


class WindowsGuardTest(unittest.TestCase):
    """Facts the windows-latest install smoke depends on.

    Static so they also guard on Linux/macOS checkouts; the
    live proof is the `windows-install` CI job.
    """

    def test_gitattributes_line_endings(self):
        attrs = (ROOT / ".gitattributes").read_text(
            encoding="utf-8")
        self.assertIn("* text=auto eol=lf", attrs)
        self.assertIn("*.bat text eol=crlf", attrs)
        self.assertIn("*.ps1 text eol=crlf", attrs)

    def test_windows_scripts_ship_crlf(self):
        scripts = sorted(ROOT.glob("*.bat")) + \
            sorted(ROOT.glob("*.ps1"))
        self.assertGreaterEqual(len(scripts), 8)
        for path in scripts:
            raw = path.read_bytes()
            self.assertEqual(
                raw.count(b"\n"), raw.count(b"\r\n"),
                f"{path.name}: LF-only line in a Windows "
                "script (cmd label/goto + SHA256SUMS break)")

    def test_launcher_cmd_and_pathext_shape(self):
        installer = (ROOT / "installer.py").read_text(
            encoding="utf-8")
        # Windows launcher is a .cmd (PATHEXT-resolvable from
        # cmd/PowerShell) with CRLF + UTF-8 codepage.
        self.assertIn('APP_NAME + ".cmd"', installer)
        self.assertIn('"@echo off\\r\\n"', installer)
        self.assertIn("chcp 65001", installer)

    def test_shlex_windows_backslash_branch(self):
        terminal = (ROOT / "mothership_workspace" /
                    "terminal.py").read_text(encoding="utf-8")
        # POSIX shlex eats backslashes (src\calc.py ->
        # srccalc.py); the nt branch must keep posix=False.
        self.assertIn('os.name == "nt"', terminal)
        self.assertIn("posix=False", terminal)

    def test_exclusive_port_bind_on_windows(self):
        server = (ROOT / "mothership_app" / "app_server.py"
                  ).read_text(encoding="utf-8")
        # SO_REUSEADDR on Windows lets a second instance steal
        # the port; the exclusive flag is the guard.
        self.assertIn("SO_EXCLUSIVEADDRUSE", server)
        self.assertIn("class ExclusiveThreadingHTTPServer",
                      server)


if __name__ == "__main__":
    unittest.main()
