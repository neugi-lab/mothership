"""Installer A-Z residuals (Predator2 fresh test, 20 Dec 2026).

1. PATH: a fresh Linux HOME got a launcher in ~/.local/bin
   that no shell could find; the installer only printed an
   export line. It now writes one marked line into existing
   shell rc files (else ~/.profile), idempotently, with
   --no-path / NEUGI_NO_PATH=1 opt-out, and uninstall removes
   only that marked line.
2. Uninstall left the desktop shortcut (+ icon) behind. It
   now removes exactly the shortcut files the install
   recorded, dry-run lists them, data stays unless purge.
3. Doctor inconsistency: installer health said required
   checks passed while standalone doctor exited 1 over
   missing bubblewrap. One semantics now: optional but
   recommended = warning rc0; explicitly required via
   NEUGI_WORKSPACE_ISOLATION=bwrap = failure rc1, in both
   doctors.
"""
import contextlib
import hashlib
import io
import json
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import installer  # noqa: E402
import neugi_cli  # noqa: E402

LINUX = sys.platform.startswith("linux")
MARKER = installer._PATH_MARKER


def _args(**kw):
    base = {"prefix": None, "bin_dir": None,
            "skip_package_check": True, "dry_run": False,
            "add_to_path": True, "no_shortcut": False,
            "open": False, "no_open": True, "quick": True,
            "purge_data": False, "force": False}
    base.update(kw)
    return types.SimpleNamespace(**base)


class PosixPathLine(unittest.TestCase):
    def test_fresh_home_creates_profile_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            files, created, skipped = installer.ensure_posix_path(
                home / ".local" / "bin", home=home)
            self.assertEqual(files, [str(home / ".profile")])
            self.assertEqual(created, files)
            self.assertEqual(skipped, [])
            text = (home / ".profile").read_text(encoding="utf-8")
            self.assertIn(MARKER, text)
            self.assertIn(str(home / ".local" / "bin"), text)
            self.assertFalse((home / ".bashrc").exists())

    def test_idempotent_and_replaces_stale_bin(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            (home / ".bashrc").write_text(
                "# mine\nexport PATH=\"/opt/mine:$PATH\"\n")
            installer.ensure_posix_path(
                home / ".local" / "bin", home=home)
            first = (home / ".bashrc").read_text(encoding="utf-8")
            installer.ensure_posix_path(
                home / ".local" / "bin", home=home)
            self.assertEqual((home / ".bashrc").read_text(encoding="utf-8"),
                             first)
            self.assertEqual(first.count(MARKER), 1)
            self.assertIn("/opt/mine", first)
            # Bin folder changed: stale marked line replaced,
            # still exactly one, user line untouched.
            installer.ensure_posix_path(
                home / "other-bin", home=home)
            text = (home / ".bashrc").read_text(encoding="utf-8")
            self.assertEqual(text.count(MARKER), 1)
            self.assertIn("other-bin", text)
            self.assertNotIn(".local", text)
            self.assertIn("/opt/mine", text)

    def test_all_existing_rc_files_get_the_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            (home / ".bashrc").write_text("# bash\n")
            (home / ".zshrc").write_text("# zsh\n")
            fish = home / ".config" / "fish" / "config.fish"
            fish.parent.mkdir(parents=True)
            fish.write_text("# fish\n")
            files, created, _skipped = \
                installer.ensure_posix_path(
                    home / ".local" / "bin", home=home)
            self.assertEqual(len(files), 3)
            self.assertEqual(created, [])
            self.assertIn("fish_add_path", fish.read_text(encoding="utf-8"))
            self.assertIn("export PATH=",
                          (home / ".bashrc").read_text(encoding="utf-8"))
            self.assertFalse((home / ".profile").exists())

    def test_symlinked_rc_is_skipped_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            outside = home / "elsewhere"
            outside.write_text("# not an rc file\n")
            try:
                (home / ".bashrc").symlink_to(outside)
            except OSError as exc:
                # Windows without symlink privilege
                # (WinError 1314, reaudit v0.10.7): the
                # fixture cannot be built here; the
                # installer behaviour is proven wherever
                # symlinks can be created.
                self.skipTest(
                    f"cannot create symlink here: {exc}")
            files, _created, skipped = \
                installer.ensure_posix_path(
                    home / ".local" / "bin", home=home)
            self.assertEqual(skipped, [str(home / ".bashrc")])
            self.assertEqual(outside.read_text(encoding="utf-8"),
                             "# not an rc file\n")
            self.assertNotIn(str(home / ".bashrc"), files)

    def test_remove_only_marked_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            (home / ".bashrc").write_text(
                "export PATH=\"/opt/mine:$PATH\"\n")
            files, created, _ = installer.ensure_posix_path(
                home / ".local" / "bin", home=home)
            changed = installer.remove_posix_path(files, created)
            self.assertEqual(changed, files)
            self.assertEqual(
                (home / ".bashrc").read_text(encoding="utf-8"),
                "export PATH=\"/opt/mine:$PATH\"\n")

    def test_remove_deletes_created_profile_when_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            files, created, _ = installer.ensure_posix_path(
                home / ".local" / "bin", home=home)
            installer.remove_posix_path(files, created)
            self.assertFalse((home / ".profile").exists())

    def test_created_profile_with_user_lines_survives(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            files, created, _ = installer.ensure_posix_path(
                home / ".local" / "bin", home=home)
            with open(home / ".profile", "a") as fh:
                fh.write("export EDITOR=vi\n")
            installer.remove_posix_path(files, created)
            text = (home / ".profile").read_text(encoding="utf-8")
            self.assertIn("EDITOR=vi", text)
            self.assertNotIn(MARKER, text)

    def test_opt_out_env_and_flag(self):
        self.assertTrue(installer.posix_path_opted_out(
            _args(), environ={"NEUGI_NO_PATH": "1"}))
        self.assertTrue(installer.posix_path_opted_out(
            _args(add_to_path=False), environ={}))
        self.assertFalse(installer.posix_path_opted_out(
            _args(), environ={"NEUGI_NO_PATH": "0"}))
        self.assertFalse(installer.posix_path_opted_out(
            _args(), environ={}))


def _fake_install(tmp, manifest_extra=None, shortcut=True):
    """Install root + launcher + shortcut/icon + rc + data."""
    base = pathlib.Path(tmp)
    root = base / "share" / "neugi-mothership"
    app = root / "app" / "0.0.0"
    app.mkdir(parents=True)
    bin_dir = base / ".local" / "bin"
    bin_dir.mkdir(parents=True)
    launcher = bin_dir / "neugi-mothership"
    launcher.write_text("#!/bin/sh\n")
    launcher.chmod(0o755)
    digest = hashlib.sha256(launcher.read_bytes()).hexdigest()
    manifest = {
        "version": "0.0.0", "app_dir": str(app),
        "bin_dir": str(bin_dir), "launcher": str(launcher),
        "launcher_sha256": digest,
    }
    entry = icon = None
    if shortcut:
        apps = base / ".local" / "share" / "applications"
        apps.mkdir(parents=True)
        entry = apps / "neugi-mothership.desktop"
        entry.write_text("[Desktop Entry]\n")
        icon_dir = (base / ".local" / "share" / "icons"
                    / "hicolor" / "512x512" / "apps")
        icon_dir.mkdir(parents=True)
        icon = icon_dir / "neugi-mothership.png"
        icon.write_bytes(b"png")
        manifest["desktop_shortcut"] = str(entry)
        manifest["desktop_shortcut_kind"] = "xdg-desktop-entry"
    rc = base / ".bashrc"
    rc.write_text("export PATH=\"/opt/mine:$PATH\"\n")
    files, created, _ = installer.ensure_posix_path(
        bin_dir, home=base)
    manifest["posix_path_rc_files"] = files
    manifest["posix_path_rc_created"] = created
    if manifest_extra:
        manifest.update(manifest_extra)
    (root / "manifest.json").write_text(json.dumps(manifest))
    data = base / ".neugi-mothership"
    data.mkdir()
    (data / "memory.db").write_bytes(b"data")
    return root, launcher, entry, icon, rc, data


class UninstallShortcut(unittest.TestCase):
    def _uninstall(self, root, data, **kw):
        out = io.StringIO()
        with mock.patch.dict(
                os.environ,
                {"NEUGI_MOTHERSHIP_HOME": str(data)}):
            with contextlib.redirect_stdout(out):
                rc = installer.cmd_uninstall(
                    _args(prefix=str(root), **kw))
        return rc, out.getvalue()

    def test_dry_run_lists_and_keeps_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, launcher, entry, icon, rc_file, data = \
                _fake_install(tmp)
            rc, out = self._uninstall(root, data, dry_run=True)
            self.assertEqual(rc, 0)
            for path in (entry, icon, rc_file):
                self.assertIn(str(path), out)
            for path in (launcher, entry, icon, data):
                self.assertTrue(path.exists(), path)
            self.assertIn(MARKER, rc_file.read_text(encoding="utf-8"))

    def test_uninstall_removes_shortcut_icon_rc_keeps_data(self):
        # Old-style manifest: no desktop_shortcut_files, the
        # icon must be derived from the entry path.
        with tempfile.TemporaryDirectory() as tmp:
            root, launcher, entry, icon, rc_file, data = \
                _fake_install(tmp)
            rc, _out = self._uninstall(root, data)
            self.assertEqual(rc, 0)
            self.assertFalse(launcher.exists())
            self.assertFalse(entry.exists())
            self.assertFalse(icon.exists())
            self.assertFalse(root.exists())
            self.assertTrue((data / "memory.db").exists())
            text = rc_file.read_text(encoding="utf-8")
            self.assertNotIn(MARKER, text)
            self.assertIn("/opt/mine", text)

    def test_uninstall_purge_removes_data_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _l, entry, icon, _rc, data = \
                _fake_install(tmp)
            rc, _out = self._uninstall(
                root, data, purge_data=True)
            self.assertEqual(rc, 0)
            self.assertFalse(data.exists())
            self.assertFalse(entry.exists())
            self.assertFalse(icon.exists())

    def test_recorded_files_and_tamper_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            precious = base / "important.txt"
            precious.write_text("keep me")
            root, _l, entry, icon, _rc, data = _fake_install(
                tmp, manifest_extra={
                    "desktop_shortcut_files": [
                        str(base / ".local" / "share"
                            / "applications"
                            / "neugi-mothership.desktop"),
                        str(base / ".local" / "share" / "icons"
                            / "hicolor" / "512x512" / "apps"
                            / "neugi-mothership.png"),
                        str(precious),
                    ]})
            rc, _out = self._uninstall(root, data)
            self.assertEqual(rc, 0)
            self.assertFalse(entry.exists())
            self.assertFalse(icon.exists())
            self.assertEqual(precious.read_text(encoding="utf-8"), "keep me")

    def test_mac_bundle_removed_as_whole(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            bundle = base / "Applications" \
                / "NeuGI MotherShip.app"
            (bundle / "Contents" / "MacOS").mkdir(parents=True)
            (bundle / "Contents" / "Info.plist").write_text(
                "<plist/>")
            (bundle / "Contents" / "MacOS"
             / "launcher").write_text("#!/bin/sh\n")
            root, _l, _e, _i, _rc, data = _fake_install(
                tmp, shortcut=False, manifest_extra={
                    "desktop_shortcut": str(bundle),
                    "desktop_shortcut_files": [
                        str(bundle / "Contents" / "Info.plist"),
                        str(bundle / "Contents" / "MacOS"
                            / "launcher"),
                    ]})
            rc, out = self._uninstall(root, data, dry_run=True)
            self.assertIn(str(bundle), out)
            rc, _out = self._uninstall(root, data)
            self.assertEqual(rc, 0)
            self.assertFalse(bundle.exists())


class DoctorIsolationSemantics(unittest.TestCase):
    WARN = {"effective": "policy-only (same-uid residual)",
            "warning": "WARNING same-uid: bubblewrap missing; "
                       "install bubblewrap or set "
                       "NEUGI_WORKSPACE_ISOLATION=bwrap"}

    def test_cli_auto_warns_required_fails(self):
        _label, ok = neugi_cli._isolation_doctor_check(
            dict(self.WARN, requested="auto"))
        self.assertIsNone(ok)
        label, ok = neugi_cli._isolation_doctor_check(
            dict(self.WARN, requested="bwrap"))
        self.assertFalse(ok)
        self.assertIn("refused", label)
        _label, ok = neugi_cli._isolation_doctor_check(
            {"effective": "bwrap", "warning": None,
             "requested": "auto"})
        self.assertTrue(ok)

    def test_installer_doctor_same_semantics(self):
        from mothership_workspace import sandbox
        for requested, state in (("auto", "warn"),
                                 ("none", "warn"),
                                 ("bwrap", "fail")):
            fake = dict(self.WARN, requested=requested)
            with mock.patch.object(
                    sandbox, "isolation_status",
                    return_value=fake):
                label, got = installer._isolation_doctor_line(
                    ROOT)
            self.assertEqual(got, state, requested)
            self.assertIn("bubblewrap", label)
        with mock.patch.object(
                sandbox, "isolation_status",
                return_value={"effective": "bwrap (uid nobody)",
                              "warning": None,
                              "requested": "auto"}):
            _label, got = installer._isolation_doctor_line(ROOT)
        self.assertEqual(got, "ok")


@unittest.skipUnless(LINUX, "Linux rc PATH integration")
class FreshHomeInstallAz(unittest.TestCase):
    def test_install_reinstall_uninstall_fresh_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            env = {"HOME": str(home), "NEUGI_NO_OPEN": "1"}
            with mock.patch.dict(os.environ, env):
                os.environ.pop("XDG_DATA_HOME", None)
                os.environ.pop("NEUGI_INSTALL_DIR", None)
                os.environ.pop("NEUGI_BIN_DIR", None)
                os.environ.pop("NEUGI_NO_PATH", None)
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = installer.cmd_install(_args())
                self.assertEqual(rc, 0, out.getvalue())
                # Fresh HOME: .profile created with one line.
                profile = home / ".profile"
                self.assertEqual(
                    profile.read_text(encoding="utf-8").count(MARKER), 1)
                launcher = home / ".local" / "bin" \
                    / "neugi-mothership"
                self.assertTrue(launcher.is_file())
                entry = (home / ".local" / "share"
                         / "applications"
                         / "neugi-mothership.desktop")
                icon = (home / ".local" / "share" / "icons"
                        / "hicolor" / "512x512" / "apps"
                        / "neugi-mothership.png")
                self.assertTrue(entry.is_file())
                self.assertTrue(icon.is_file())
                root = (home / ".local" / "share"
                        / "neugi-mothership")
                manifest = json.loads(
                    (root / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(
                    manifest["posix_path_rc_files"],
                    [str(profile)])
                self.assertIn(str(icon),
                              manifest["desktop_shortcut_files"])
                # Reinstall: still exactly one marked line.
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = installer.cmd_install(_args())
                self.assertEqual(rc, 0, out.getvalue())
                self.assertEqual(
                    profile.read_text(encoding="utf-8").count(MARKER), 1)
                # Data survives uninstall; shortcut, icon,
                # launcher and our profile line do not.
                data = home / ".neugi-mothership"
                data.mkdir(exist_ok=True)
                (data / "keep.txt").write_text("keep")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    rc = installer.cmd_uninstall(_args())
                self.assertEqual(rc, 0, out.getvalue())
                self.assertFalse(launcher.exists())
                self.assertFalse(entry.exists())
                self.assertFalse(icon.exists())
                self.assertFalse(profile.exists())
                self.assertTrue((data / "keep.txt").exists())


if __name__ == "__main__":
    unittest.main()
