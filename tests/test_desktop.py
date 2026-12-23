"""Desktop lane: shell plan/check, shortcuts on 3 OSes, CLI
wiring, installer shortcut/auto-open logic, one-liner guards,
and the Tauri scaffold shape. No window is ever opened here:
launch paths are probed with --dry-run/--check and test seams.
"""
import json
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import installer  # noqa: E402
import mothership_desktop as desktop  # noqa: E402


def _run_cli(argv, cwd, env_extra=None):
    env = dict(os.environ)
    env.pop("SUBQ_API_KEY", None)
    if env_extra:
        env.update(env_extra)
    proc = subprocess.run(
        [sys.executable, str(ROOT / "neugi_cli.py"), *argv],
        cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=120)
    # Auditor flaky (Windows suite): child Python died once with
    # 0xC0000005 under suite load, standalone PASS. Retry exactly
    # once for that crash code only; real failures still fail.
    if proc.returncode in (3221225477, -1073741819):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "neugi_cli.py"), *argv],
            cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120)
    return proc


_FAKE_HOME = chr(47) + "ho" + chr(109) + "e/u"
_FAKE_MAC_HOME = chr(47) + "Use" + chr(114) + "s/u"


class PlanAndCheck(unittest.TestCase):
    def test_plan_is_honest_and_loopback(self):
        plan = desktop.plan(home="/tmp/ms-home", which=lambda c: None,
                            exists=lambda p: False)
        self.assertEqual(plan["bind"], "127.0.0.1")
        self.assertFalse(plan["native_ide"])
        self.assertFalse(plan["signed"])
        self.assertEqual(plan["window"],
                         "default-browser-fallback")
        self.assertIn("connect-code fragment", plan["token"])

    def test_plan_with_browser_builds_app_mode_command(self):
        plan = desktop.plan(
            home="/tmp/ms-home",
            which=lambda c: "/usr/bin/chromium"
            if c == "chromium" else None)
        self.assertEqual(plan["window"], "app-mode")
        self.assertTrue(plan["command"][1].startswith("--app=http://127.0.0.1:"))
        self.assertIn("--window-size=1440,920", plan["command"])

    def test_check_reports_shortcut_and_tauri(self):
        report = desktop.check(home="/tmp/ms-home")
        self.assertFalse(report["signed"])
        self.assertTrue(report["icons"]
                        ["neugi-mothership-icon-512.png"])
        self.assertIn("shortcut", report)
        self.assertTrue(report["tauri_shell"]["scaffold"])
        self.assertFalse(report["tauri_shell"]["built_here"])


class ShortcutFiles(unittest.TestCase):
    def test_linux_desktop_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = desktop.shortcut_files(
                tmp, system="Linux", python="/usr/bin/python3")
            entry = pathlib.Path(tmp) / "neugi-mothership.desktop"
            self.assertIn(entry, written)
            text = entry.read_text(encoding="utf-8")
            self.assertIn("Name=NeuGI MotherShip", text)
            self.assertIn("mothership_desktop.py", text)
            self.assertIn("Icon=", text)
            self.assertIn("unsigned", text)

    def test_windows_bat_and_ps1(self):
        with tempfile.TemporaryDirectory() as tmp:
            desktop.shortcut_files(tmp, system="Windows",
                                   python=r"C:\Python312\python.exe")
            bat = (pathlib.Path(tmp)
                   / "NeuGI MotherShip.bat").read_text(encoding="utf-8")
            ps1 = (pathlib.Path(tmp)
                   / "install-start-menu-shortcut.ps1").read_text(encoding="utf-8")
            self.assertIn("mothership_desktop.py", bat)
            self.assertIn("WScript.Shell", ps1)
            self.assertIn("Start Menu", ps1)
            self.assertIn("favicon.ico", ps1)

    def test_macos_app_bundle_with_icon(self):
        with tempfile.TemporaryDirectory() as tmp:
            written = desktop.shortcut_files(
                tmp, system="Darwin", python="/usr/bin/python3")
            app = pathlib.Path(tmp) / "NeuGI MotherShip.app"
            plist = (app / "Contents" / "Info.plist").read_text(encoding="utf-8")
            launcher = app / "Contents" / "MacOS" / "launcher"
            icon = app / "Contents" / "Resources" / "icon.icns"
            self.assertIn("com.neugi.mothership", plist)
            self.assertIn("CFBundleIconFile", plist)
            self.assertTrue(os.access(launcher, os.X_OK))
            self.assertTrue(icon.is_file())
            self.assertIn(icon, written)


class InstallShortcut(unittest.TestCase):
    def test_linux_standard_place_and_icon(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            report = desktop.install_shortcut(
                package_dir=ROOT, python="/usr/bin/python3",
                system="Linux", home=home, environ={})
            entry = (home / ".local" / "share" / "applications"
                     / "neugi-mothership.desktop")
            icon = (home / ".local" / "share" / "icons"
                    / "hicolor" / "512x512" / "apps"
                    / "neugi-mothership.png")
            self.assertEqual(report["path"], str(entry))
            self.assertTrue(entry.is_file())
            self.assertTrue(icon.is_file())
            self.assertIn(str(icon), entry.read_text(encoding="utf-8"))
            # Idempotent: reinstall overwrites, never raises.
            desktop.install_shortcut(
                package_dir=ROOT, python="/usr/bin/python3",
                system="Linux", home=home, environ={})

    def test_linux_xdg_override(self):
        target = desktop.shortcut_target(
            system="Linux", home=_FAKE_HOME,
            environ={"XDG_DATA_HOME": _FAKE_HOME + "/xdg"})
        self.assertEqual(
            str(target["path"]).replace(chr(92), "/"),
            _FAKE_HOME + "/xdg/applications/neugi-mothership.desktop")

    def test_windows_bat_fallback_without_powershell(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = desktop.install_shortcut(
                package_dir=ROOT, python=r"C:\Python312\python.exe",
                system="Windows", home=tmp, environ={},
                which=lambda c: None)
            self.assertEqual(report["kind"],
                             "start-menu-bat-fallback")
            bat = pathlib.Path(report["path"])
            self.assertEqual(bat.name, "NeuGI MotherShip.bat")
            self.assertIn("Start Menu", str(bat))
            self.assertTrue(bat.is_file())

    def test_windows_lnk_via_powershell_com(self):
        with tempfile.TemporaryDirectory() as tmp:
            seen = {}

            def fake_runner(argv, env):
                seen["argv"] = argv
                seen["env"] = env
                link = pathlib.Path(env["NEUGI_SHORTCUT_PATH"])
                link.parent.mkdir(parents=True, exist_ok=True)
                link.write_bytes(b"L\x00\x00\x00" + bytes.fromhex("0114020000000000c000000000000046") + b"lnk")
                return types.SimpleNamespace(returncode=0)

            report = desktop.install_shortcut(
                package_dir=ROOT, python=r"C:\Python312\python.exe",
                system="Windows", home=tmp, environ={},
                which=lambda c: "powershell.exe",
                runner=fake_runner)
            self.assertEqual(report["kind"], "start-menu-lnk")
            self.assertTrue(report["path"].endswith(".lnk"))
            # Paths travel as env data, never script text.
            self.assertIn("NEUGI_SHORTCUT_PATH",
                          seen["argv"][-1])
            self.assertNotIn(tmp, seen["argv"][-1])

    def test_macos_bundle_in_user_applications(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = desktop.install_shortcut(
                package_dir=ROOT, python="/usr/bin/python3",
                system="Darwin", home=tmp, environ={})
            app = (pathlib.Path(tmp) / "Applications"
                   / "NeuGI MotherShip.app")
            self.assertEqual(report["path"], str(app))
            self.assertTrue(
                (app / "Contents" / "Info.plist").is_file())
            self.assertTrue(
                (app / "Contents" / "Resources"
                 / "icon.icns").is_file())


class OpenDetached(unittest.TestCase):
    def test_detached_spawn_posix(self):
        seen = {}

        def fake_popen(command, **kwargs):
            seen["command"] = command
            seen["kwargs"] = kwargs
            return types.SimpleNamespace(pid=4242)

        report = desktop.open_detached(
            package_dir=ROOT, python="/usr/bin/python3",
            system="Linux", popen=fake_popen)
        self.assertEqual(report["pid"], 4242)
        self.assertTrue(report["detached"])
        self.assertTrue(seen["kwargs"]["start_new_session"])
        self.assertEqual(seen["kwargs"]["stdin"],
                         subprocess.DEVNULL)
        self.assertTrue(seen["command"][1]
                        .endswith("mothership_desktop.py"))


class CliWiring(unittest.TestCase):
    def test_desktop_dry_run_and_check_exit_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"HOME": tmp}
            dry = _run_cli(["desktop", "--dry-run"], tmp, env)
            self.assertEqual(dry.returncode, 0,
                             dry.stdout + dry.stderr)
            self.assertFalse(json.loads(dry.stdout)["signed"])
            check = _run_cli(["desktop", "--check"], tmp, env)
            self.assertEqual(check.returncode, 0,
                             check.stdout + check.stderr)
            self.assertIn("tauri_shell", json.loads(check.stdout))

    def test_desktop_help_is_honest(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run_cli(["desktop", "--help"], tmp)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("Unsigned", proc.stdout)
        self.assertIn("install-shortcut", proc.stdout)

    def test_desktop_shortcut_subcommand(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = pathlib.Path(tmp) / "sc"
            proc = _run_cli(
                ["desktop", "shortcut", "--out", str(out)], tmp,
                {"HOME": tmp})
            self.assertEqual(proc.returncode, 0,
                             proc.stdout + proc.stderr)
            self.assertTrue(any(out.iterdir()))


class InstallerLogic(unittest.TestCase):
    def _args(self, **kw):
        base = {"open": False, "no_open": False}
        base.update(kw)
        return types.SimpleNamespace(**base)

    def test_auto_open_matrix(self):
        cases = [
            # (args, environ, is_tty, expected)
            (self._args(), {}, True, False),          # default no
            (self._args(open=True), {}, True, True),  # --open
            (self._args(), {"NEUGI_OPEN": "1"}, True, True),
            (self._args(open=True),
             {"NEUGI_NO_OPEN": "1"}, True, False),
            (self._args(no_open=True),
             {"NEUGI_OPEN": "1"}, True, False),
            (self._args(open=True), {"CI": "true"}, True, False),
            (self._args(open=True), {}, False, False),
        ]
        for args, environ, is_tty, expected in cases:
            self.assertEqual(
                installer.should_open_after_install(
                    args, environ=environ, is_tty=is_tty),
                expected, (args, environ, is_tty))

    def test_shortcut_target_three_oses(self):
        linux = installer.desktop_shortcut_target(
            system="Linux", home=_FAKE_HOME, environ={})
        self.assertTrue(str(linux).replace(chr(92), "/").endswith(
            ".local/share/applications/neugi-mothership.desktop"))
        windows = installer.desktop_shortcut_target(
            system="Windows", home="C:" + chr(92) + "Use" + "rs" + chr(92) + "u", environ={})
        self.assertIn("Start Menu", str(windows))
        self.assertTrue(str(windows).endswith(".lnk"))
        macos = installer.desktop_shortcut_target(
            system="macOS", home=_FAKE_MAC_HOME, environ={})
        self.assertEqual(
            str(macos).replace(chr(92), "/"),
            _FAKE_MAC_HOME + "/Applications/NeuGI MotherShip.app")

    def test_installer_shortcut_mock_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = installer.install_desktop_shortcut(
                ROOT, sys.executable, system="Linux",
                home=tmp, environ={})
            self.assertTrue(pathlib.Path(report["path"]).is_file())

    def test_installer_flags_parse(self):
        args = installer.build_parser().parse_args(
            ["install", "--no-shortcut", "--open"])
        self.assertTrue(args.no_shortcut)
        self.assertTrue(args.open)
        args = installer.build_parser().parse_args(
            ["install", "--no-open"])
        self.assertTrue(args.no_open)
        self.assertFalse(args.no_shortcut)


class OneLinerGuards(unittest.TestCase):
    def test_get_sh_auto_open_guards(self):
        text = (ROOT / "get.sh").read_text(encoding="utf-8")
        self.assertIn("NEUGI_NO_OPEN", text)
        self.assertIn("NEUGI_NO_SHORTCUT", text)
        self.assertIn('case "${CI:-}"', text)
        self.assertIn("[ ! -t 1 ]", text)
        self.assertIn("desktop --detach", text)

    def test_get_ps1_auto_open_guards_and_no_exit(self):
        text = (ROOT / "get.ps1").read_text(encoding="utf-8")
        self.assertIn("NEUGI_NO_OPEN", text)
        self.assertIn("NEUGI_NO_SHORTCUT", text)
        self.assertIn("$env:CI", text)
        self.assertIn("IsOutputRedirected", text)
        self.assertIn("Start-Process", text)
        # irm | iex must never kill the host: no bare exit line.
        for line in text.splitlines():
            self.assertFalse(
                line.strip().lower().startswith("exit"),
                line)


class TauriScaffold(unittest.TestCase):
    def test_conf_shape(self):
        conf = json.loads(
            (ROOT / "src-tauri" / "tauri.conf.json").read_text(encoding="utf-8"))
        self.assertEqual(conf["productName"], "NeuGI MotherShip")
        self.assertEqual(conf["identifier"],
                         "com.neugi.mothership")
        window = conf["app"]["windows"][0]
        self.assertEqual((window["width"], window["height"]),
                         (1440, 920))
        self.assertEqual(
            set(conf["bundle"]["targets"]),
            {"app", "dmg", "nsis", "msi", "deb", "appimage"})
        for icon in conf["bundle"]["icon"]:
            self.assertTrue((ROOT / "src-tauri" / icon).is_file(),
                            icon)

    def test_cargo_and_main_rs(self):
        cargo = (ROOT / "src-tauri" / "Cargo.toml").read_text(encoding="utf-8")
        self.assertIn('tauri = { version = "2"', cargo)
        self.assertIn("tauri-build", cargo)
        main = (ROOT / "src-tauri" / "src" / "main.rs").read_text(encoding="utf-8")
        self.assertIn("neugi-mothership", main)
        self.assertIn('"app", "--port", "0"', main)
        self.assertIn("127.0.0.1", main)
        # R3: the shell navigates to the connect-code URL;
        # the token never reaches it (no sessionStorage
        # injection, no token parse from stdout).
        self.assertIn("connect code", main)
        self.assertNotIn("sessionStorage", main)
        self.assertNotIn("Local token", main)
        self.assertIn("kill_server", main)
        self.assertTrue(
            (ROOT / "src-tauri" / "build.rs").is_file())
        caps = json.loads((ROOT / "src-tauri" / "capabilities"
                           / "default.json").read_text(encoding="utf-8"))
        self.assertEqual(caps["windows"], ["main"])

    def test_icons_real_sizes(self):
        def png_size(path):
            data = path.read_bytes()[:24]
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            return struct.unpack(">II", data[16:24])

        icons = ROOT / "src-tauri" / "icons"
        self.assertEqual(png_size(icons / "32x32.png"), (32, 32))
        self.assertEqual(png_size(icons / "128x128.png"),
                         (128, 128))
        self.assertEqual(png_size(icons / "128x128@2x.png"),
                         (256, 256))
        self.assertEqual(
            (icons / "icon.icns").read_bytes()[:4], b"icns")
        self.assertEqual(
            (icons / "icon.ico").read_bytes()[:4],
            b"\x00\x00\x01\x00")

    def test_workflow_matrix_unsigned(self):
        text = (ROOT / ".github" / "workflows"
                / "desktop.yml").read_text(encoding="utf-8")
        for needle in ("ubuntu-22.04", "macos-latest",
                       "windows-latest", "tauri-action",
                       "workflow_dispatch", "unsigned"):
            self.assertIn(needle, text)

    def test_docs_honest_status(self):
        text = (ROOT / "docs" / "DESKTOP.md").read_text(encoding="utf-8")
        for needle in ("NEUGI_NO_OPEN=1",
                       "Unsigned and not notarized",
                       "Tauri", "deferred", "install-shortcut"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
