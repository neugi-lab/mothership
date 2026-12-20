"""Encoding gate: no locale-dependent text I/O in product code.

Brutal re-audit v0.10.11 section 16/16b: on Windows with a
non-UTF-8 ANSI codepage (cp1252), ``ingest`` crashed with
UnicodeEncodeError writing context.md because the write used
the locale encoding, and an AST scan found the same class all
over product code. The fix is explicit ``encoding="utf-8"``
on every text I/O call (``errors="replace"`` only where the
input is foreign and the path must not crash: ingest/scan
reads and subprocess output), plus PYTHONUTF8=1 in the
launchers as defence in depth for stdio/argv/filesystem.

This gate fails if a new text I/O call without an explicit
encoding lands in shipped code (everything except tests/).
Binary mode is safe and not flagged. Archive/fd APIs whose
``encoding`` parameter does not exist or means something else
(os.open, tarfile/zipfile members, urllib opener, wave,
PIL Image, webbrowser) are not text file I/O and are not
flagged; a Path-style ``.open("r"/"w"/"a"/"x")`` is.
"""
import ast
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TEXT_MODE = re.compile(r"^[rwax]\+?t?$")
_ENC_POS = {"open": 3, "io.open": 3, "codecs.open": 2,
            "os.fdopen": 3, "read_text": 0, "write_text": 1,
            "path_open": 2, "TextIOWrapper": 1,
            "NamedTemporaryFile": None, "TemporaryFile": None}
_MODE_POS = {"open": 1, "io.open": 1, "codecs.open": 1,
             "os.fdopen": 1, "read_text": None,
             "write_text": None, "path_open": 0,
             "TextIOWrapper": None, "NamedTemporaryFile": 0,
             "TemporaryFile": 0}
_NONPATH = {"os", "tarfile", "zipfile", "gzip", "wave",
            "Image", "webbrowser", "opener", "zf"}

# (relative path, call kind) -> reason. Empty on purpose:
# every shipped text I/O site carries an explicit encoding.
# Add an entry only with a reason a reviewer can check, e.g.
# a call whose encoding arrives via **kwargs from a caller
# that the gate already covers.
ALLOWLIST = {}


def _kind(func):
    if isinstance(func, ast.Name):
        if func.id == "open":
            return "open"
        if func.id in ("NamedTemporaryFile", "TemporaryFile"):
            return func.id
        return None
    if isinstance(func, ast.Attribute):
        if func.attr in ("read_text", "write_text"):
            return func.attr
        if func.attr == "TextIOWrapper":
            return "TextIOWrapper"
        if func.attr in ("NamedTemporaryFile",
                         "TemporaryFile"):
            return func.attr
        if func.attr == "open" and isinstance(
                func.value, ast.Name):
            if func.value.id == "io":
                return "io.open"
            if func.value.id == "codecs":
                return "codecs.open"
            if func.value.id in _NONPATH:
                return None
        if func.attr == "fdopen" and isinstance(
                func.value, ast.Name) \
                and func.value.id == "os":
            return "os.fdopen"
        if func.attr == "open":
            return "path_open"
    return None


def _const_str(node):
    if isinstance(node, ast.Constant) and \
            isinstance(node.value, str):
        return node.value
    return None


def violations_in_source(source, rel="<synthetic>"):
    """[(rel, line, kind)] text I/O without explicit encoding."""
    found = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        kws = {k.arg: k.value for k in node.keywords if k.arg}
        text_kw = kws.get("text")
        uni_kw = kws.get("universal_newlines")
        if (isinstance(text_kw, ast.Constant)
                and text_kw.value is True) or \
                (isinstance(uni_kw, ast.Constant)
                 and uni_kw.value is True):
            if "encoding" not in kws:
                found.append((rel, node.lineno,
                              "subprocess-text"))
            continue
        kind = _kind(node.func)
        if not kind:
            continue
        mode_pos = _MODE_POS[kind]
        mode = None
        known = True
        if "mode" in kws:
            mode = _const_str(kws["mode"])
            known = mode is not None
        elif mode_pos is not None and \
                len(node.args) > mode_pos:
            mode = _const_str(node.args[mode_pos])
            known = mode is not None
        elif kind in ("NamedTemporaryFile", "TemporaryFile"):
            mode = "w+b"  # tempfile default is binary
        elif kind == "write_text":
            mode = "w"
        else:
            mode = "r"
        if kind == "path_open" and known and mode \
                and not _TEXT_MODE.match(mode) \
                and "b" not in mode:
            continue  # tarfile "r:*" and friends
        if known and mode and "b" in mode:
            continue  # binary: encoding would be an error
        enc_pos = _ENC_POS[kind]
        enc_present = False
        if "encoding" in kws:
            value = kws["encoding"]
            enc_present = not (
                isinstance(value, ast.Constant)
                and value.value is None)
        elif enc_pos is not None and \
                len(node.args) > enc_pos:
            value = node.args[enc_pos]
            enc_present = not (
                isinstance(value, ast.Constant)
                and value.value is None)
        if not enc_present:
            found.append((rel, node.lineno, kind))
    return found


def shipped_violations():
    found = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if rel.parts[0] == "tests" or \
                "__pycache__" in rel.parts:
            continue
        source = path.read_text(encoding="utf-8")
        found.extend(
            violations_in_source(source, str(rel)))
    return found


class EncodingGate(unittest.TestCase):
    def test_no_locale_dependent_text_io_in_shipped_code(self):
        found = shipped_violations()
        used = set()
        bad = []
        for rel, line, kind in found:
            if (rel, kind) in ALLOWLIST:
                used.add((rel, kind))
            else:
                bad.append(f"{rel}:{line} {kind}")
        self.assertEqual(
            bad, [],
            "text I/O without explicit encoding "
            "(add encoding=\"utf-8\"; errors=\"replace\" "
            "only for foreign input that must not crash):\n"
            + "\n".join(bad))
        stale = set(ALLOWLIST) - used
        self.assertEqual(
            stale, set(),
            f"stale encoding allowlist entries: {stale}")

    def test_scanner_flags_and_clears_the_right_calls(self):
        flagged = [
            "open(p, 'w')\n",
            "open(p)\n",
            "p.read_text()\n",
            "p.write_text(t)\n",
            "p.open('a')\n",
            "import os\nos.fdopen(fd, 'w')\n",
            "import io\nio.open(p, 'r')\n",
            "import codecs\ncodecs.open(p, 'r')\n",
            "open(p, 'r', encoding=None)\n",
            "p.read_text(errors='replace')\n",
            "subprocess.run(c, text=True)\n",
            "io.TextIOWrapper(buf)\n",
            "tempfile.NamedTemporaryFile(mode='w')\n",
        ]
        for src in flagged:
            self.assertTrue(
                violations_in_source(src), src)
        clean = [
            "open(p, 'w', encoding='utf-8')\n",
            "open(p, 'wb')\n",
            "p.read_text(encoding='utf-8')\n",
            "p.write_text(t, encoding='utf-8')\n",
            "p.open('rb')\n",
            "import os\nos.open(p, os.O_RDONLY)\n",
            "import tarfile\ntarfile.open(fileobj=f, "
            "mode='r:*')\n",
            "opener.open(req, timeout=5)\n",
            "subprocess.run(c, text=True, "
            "encoding='utf-8', errors='replace')\n",
            "subprocess.run(c, capture_output=True)\n",
            "tempfile.NamedTemporaryFile()\n",
        ]
        for src in clean:
            self.assertEqual(
                violations_in_source(src), [], src)


class IngestCyrillicNonUtf8Locale(unittest.TestCase):
    def test_ingest_survives_non_utf8_locale(self):
        # -X utf8=0 + C locale: POSIX gives ASCII, Windows
        # gives the ANSI codepage (cp1252 on the auditor's
        # machine). Either way the locale encoding cannot
        # represent Cyrillic, which is the crash class.
        cyrillic = "paypa\u0455 homoglyph \u041f\u0440" \
                   "\u0438\u0432\u0435\u0442\n"
        with tempfile.TemporaryDirectory() as tmp:
            corpus = pathlib.Path(tmp) / "corpus"
            corpus.mkdir()
            (corpus / "evil.md").write_text(
                cyrillic, encoding="utf-8")
            out = pathlib.Path(tmp) / "bundle"
            env = dict(os.environ)
            env.update({"PYTHONUTF8": "0",
                        "PYTHONCOERCECLOCALE": "0",
                        "LC_ALL": "C", "LANG": "C"})
            proc = subprocess.run(
                [sys.executable, "-X", "utf8=0",
                 str(ROOT / "neugi_cli.py"), "ingest",
                 str(corpus), "--out", str(out)],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                env=env, timeout=120)
            self.assertEqual(
                proc.returncode, 0,
                proc.stdout + proc.stderr)
            context = (out / "context.md").read_text(
                encoding="utf-8")
            self.assertIn("\u0455", context)
            self.assertIn("\u041f\u0440\u0438\u0432"
                          "\u0435\u0442", context)
            for name in ("manifest.json", "senses.json",
                         "scan.json", "report.md"):
                self.assertTrue((out / name).is_file(), name)


class LauncherUtf8(unittest.TestCase):
    def test_installer_launcher_sets_pythonutf8(self):
        import installer
        posix = installer.launcher_text(
            "/usr/bin/python3", ROOT)
        self.assertIn("PYTHONUTF8=1", posix)
        real = installer.is_windows
        installer.is_windows = lambda: True
        try:
            windows = installer.launcher_text(
                r"C:\Python312\python.exe", ROOT)
        finally:
            installer.is_windows = real
        self.assertIn("set PYTHONUTF8=1\r\n", windows)
        self.assertIn("chcp 65001", windows)

    def test_desktop_shortcut_launchers_set_utf8(self):
        import mothership_desktop as desktop
        bat = desktop._windows_bat(
            r"C:\Python312\python.exe",
            ROOT / "mothership_desktop.py")
        self.assertIn("set PYTHONUTF8=1\r\n", bat)
        entry = desktop._linux_entry(
            "/usr/bin/python3",
            ROOT / "mothership_desktop.py",
            ROOT / "icon.png")
        self.assertIn("env PYTHONUTF8=1", entry)
        with tempfile.TemporaryDirectory() as tmp:
            desktop.shortcut_files(
                tmp, system="Darwin",
                python="/usr/bin/python3")
            launcher = (pathlib.Path(tmp)
                        / "NeuGI MotherShip.app"
                        / "Contents" / "MacOS" / "launcher")
            self.assertIn(
                "PYTHONUTF8=1",
                launcher.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
