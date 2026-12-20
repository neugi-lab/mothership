"""macOS install/doctor/desktop regressions.

Bubblewrap is Linux-only: on macOS doctor must warn, never
fail, and must not tell the user to install it. The .app
shortcut icon must be the .icns Finder actually reads.
"""
import pathlib
import shutil
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mothership_desktop
import neugi_cli
from mothership_workspace.sandbox import isolation_status


class MacDoctor(unittest.TestCase):
    def test_isolation_status_darwin_policy_only(self):
        status = isolation_status(_os_name="posix",
                                  _platform="darwin")
        self.assertFalse(status["bwrap_available"])
        self.assertIn("macOS", status["warning"])
        self.assertNotIn("Install bubblewrap",
                         status["warning"])

    def test_doctor_check_darwin_warns_not_fails(self):
        iso = {"effective": "policy-only",
               "warning": "WARNING same-user: macOS"}
        _label, ok = neugi_cli._isolation_doctor_check(
            iso, os_name="posix", platform_name="darwin")
        self.assertIsNone(ok)

    def test_doctor_check_linux_warns_not_fails(self):
        # One semantics everywhere: bubblewrap is optional
        # but recommended, so missing it warns (doctor rc0)
        # unless explicitly required. See
        # tests/test_installer_az.py for the required case.
        iso = {"effective": "policy-only", "requested": "auto",
               "warning": "WARNING same-uid: linux"}
        _label, ok = neugi_cli._isolation_doctor_check(
            iso, os_name="posix", platform_name="linux")
        self.assertIsNone(ok)


class MacBundleIcon(unittest.TestCase):
    def test_bundle_uses_icns(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = mothership_desktop.install_shortcut(
                package_dir=ROOT, python="/usr/bin/python3",
                system="Darwin", home=tmp, environ={})
            app = (pathlib.Path(tmp) / "Applications"
                   / "NeuGI MotherShip.app")
            plist = (app / "Contents" / "Info.plist") \
                .read_text(encoding="utf-8")
            self.assertIn("icon.icns", plist)
            self.assertTrue(
                (app / "Contents" / "Resources"
                 / "icon.icns").is_file())
            self.assertEqual(written["system"], "Darwin")


@unittest.skipUnless(shutil.which("bwrap"),
                     "bubblewrap is Linux-only")
class BwrapArgv0Bind(unittest.TestCase):
    def test_toolcache_interpreter_prefix_bound(self):
        from mothership_executor.isolation import \
            build_bwrap_argv
        with tempfile.TemporaryDirectory() as tmp:
            prefix = pathlib.Path(tmp) / "Python" / "3.12" \
                / "x64"
            (prefix / "bin").mkdir(parents=True)
            exe = prefix / "bin" / "python"
            exe.write_text("#!/bin/sh\n")
            repo = pathlib.Path(tmp) / "repo"
            repo.mkdir()
            wrapped = build_bwrap_argv(
                [str(exe), "-m", "unittest"], repo,
                pathlib.Path(tmp) / "home",
                pathlib.Path(tmp) / "tmp", {})
            self.assertIn(str(prefix), wrapped)


if __name__ == "__main__":
    unittest.main()
