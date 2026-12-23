"""Lane F: computer_use gate + Windows AppContainer logic.

The fake desktop backend and fake Win32 DLLs in this file
prove ONLY approval/kill/proof and call-sequence logic.
They are not evidence of real desktop control or real
AppContainer containment; both stay PARTIAL until named
physical runs on Windows/macOS/Linux-desktop hardware.
"""
import ctypes
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_app.computer_use import (
    ComputerUseError, ComputerUseService, UnavailableBackend,
    action_hash, detect_backend, validate_action)
from mothership_app.app_server import MotherShipApp
from mothership_executor import ExecPolicy, isolation


class FakeBackend:
    """TEST LOGIC ONLY: records actions, moves no mouse."""

    name = "fake-backend (test logic only)"
    capabilities = ("move", "click", "type", "key", "scroll")

    def __init__(self, fail=None):
        self.actions = []
        self.stopped = False
        self.fail = fail

    def execute(self, action):
        self.actions.append(dict(action))
        if self.fail:
            raise ComputerUseError(self.fail, ran=True)
        return {"backend": self.name, "exit_code": 0,
                "duration_ms": 1, "stdout_sha256": "0" * 64}

    def stop(self):
        self.stopped = True
        return True


def make_app(td, backend):
    app = MotherShipApp(pathlib.Path(td),
                        computer_backend=backend)
    app.set_setting("experimental_computer_use", True)
    return app


class ValidateAction(unittest.TestCase):
    def test_browser_actions_refused_not_duplicated(self):
        for action in ("navigate", "screenshot", "submit"):
            with self.assertRaises(ComputerUseError) as ctx:
                validate_action({"action": action})
            self.assertIn("browser control",
                          str(ctx.exception))

    def test_bad_shapes_refused(self):
        for body in (
                {"action": "click", "x": -1, "y": 0},
                {"action": "click", "x": True, "y": 0},
                {"action": "click", "x": 0, "y": 0,
                 "button": "side"},
                {"action": "type", "text": ""},
                {"action": "type", "text": "x" * 301},
                {"action": "type", "text": "a\x01b"},
                {"action": "key", "key": "ctrl+alt+DeleteMe"},
                {"action": "key", "key": "meta+c"},
                {"action": "scroll", "x": 0, "y": 0, "dy": 0},
                {"action": "scroll", "x": 0, "y": 0, "dy": 99},
                {"action": "explode"}):
            with self.assertRaises(ComputerUseError, msg=body):
                validate_action(body)

    def test_good_shapes_normalised(self):
        self.assertEqual(
            validate_action({"action": "key",
                             "key": "ctrl+c"}),
            {"action": "key", "key": "ctrl+c"})
        self.assertEqual(
            validate_action({"action": "click", "x": 3,
                             "y": 4})["button"], "left")


class DetectBackend(unittest.TestCase):
    def test_headless_linux_disabled_with_reason(self):
        backend = detect_backend(
            platform="linux", environ={},
            which=lambda name: "/usr/bin/" + name)
        self.assertIsInstance(backend, UnavailableBackend)
        self.assertIn("headless", backend.reason)

    def test_x11_without_xdotool_disabled(self):
        backend = detect_backend(
            platform="linux", environ={"DISPLAY": ":0"},
            which=lambda name: None)
        self.assertIn("xdotool is not installed",
                      backend.reason)

    def test_x11_xdotool_argv(self):
        backend = detect_backend(
            platform="linux", environ={"DISPLAY": ":0"},
            which=lambda name: "/usr/bin/xdotool")
        self.assertEqual(backend.name, "xdotool (Linux/X11)")
        self.assertEqual(
            backend.argv_for({"action": "click", "x": 1,
                              "y": 2, "button": "right",
                              "clicks": 2}),
            ["/usr/bin/xdotool", "mousemove", "--sync", "1",
             "2", "click", "--repeat", "2", "3"])
        self.assertEqual(
            backend.argv_for({"action": "type",
                              "text": "--help"})[-2:],
            ["--", "--help"])

    def test_wayland_ydotool_subset(self):
        backend = detect_backend(
            platform="linux",
            environ={"WAYLAND_DISPLAY": "wayland-1"},
            which=lambda name: "/usr/bin/ydotool")
        self.assertEqual(backend.capabilities,
                         ("move", "click", "type"))
        with self.assertRaises(ComputerUseError):
            backend.argv_for({"action": "key", "key": "Return"})

    def test_macos_and_windows_honest(self):
        mac = detect_backend(platform="darwin", environ={},
                             which=lambda name: None)
        self.assertIn("cliclick is not installed", mac.reason)
        win = detect_backend(
            platform="win32", environ={},
            which=lambda name: "/x/" + name)
        self.assertIsInstance(win, UnavailableBackend)
        self.assertIn("no Windows desktop backend",
                      win.reason)
        self.assertIn("unproven on physical Windows",
                      win.reason)

    @unittest.skipIf(
        sys.platform == "win32",
        "fake #!/bin/sh tool cannot exec on Windows "
        "(WinError 193); Windows desktop backend is "
        "unavailable by design")
    def test_real_subprocess_runner_with_fake_tool_binary(self):
        # A fake xdotool *binary* proves the real Popen argv
        # path end to end; it is not desktop evidence.
        with tempfile.TemporaryDirectory() as td:
            log = pathlib.Path(td) / "argv.log"
            tool = pathlib.Path(td) / "xdotool"
            tool.write_text(
                "#!/bin/sh\n"
                f"printf '%s\\n' \"$@\" > {log}\n")
            tool.chmod(0o755)
            backend = detect_backend(
                platform="linux", environ={"DISPLAY": ":99"},
                which=lambda name: str(tool))
            result = backend.execute(
                {"action": "move", "x": 7, "y": 8})
            self.assertEqual(result["exit_code"], 0)
            self.assertEqual(
                log.read_text(encoding="utf-8").splitlines(),
                ["mousemove", "--sync", "7", "8"])


class ServiceGate(unittest.TestCase):
    def test_off_and_no_backend_refuse(self):
        service = ComputerUseService(
            lambda: False, backend=FakeBackend())
        with self.assertRaises(ComputerUseError):
            service.check_proposable(
                {"action": "move", "x": 0, "y": 0})
        service = ComputerUseService(
            lambda: True,
            backend=UnavailableBackend("no tool here"))
        with self.assertRaises(ComputerUseError) as ctx:
            service.check_proposable(
                {"action": "move", "x": 0, "y": 0})
        self.assertIn("no tool here", str(ctx.exception))
        self.assertFalse(service.status()["effective"])

    def test_kill_generation_invalidates_approval(self):
        backend = FakeBackend()
        service = ComputerUseService(lambda: True,
                                     backend=backend)
        action = {"action": "move", "x": 1, "y": 1}
        generation = service.check_proposable(action)
        service.engage_kill()
        with self.assertRaises(ComputerUseError):
            service.execute_approved(action, generation)
        service.rearm()
        # Rearm never revives a pre-kill approval.
        with self.assertRaises(ComputerUseError):
            service.execute_approved(action, generation)
        self.assertEqual(backend.actions, [])
        fresh = service.check_proposable(action)
        receipt = service.execute_approved(action, fresh)
        self.assertEqual(receipt["action_sha256"],
                         action_hash(action))
        self.assertEqual(len(backend.actions), 1)


class AppExactCallFlow(unittest.TestCase):
    def test_mint_runs_nothing_approve_runs_once_proof(self):
        backend = FakeBackend()
        with tempfile.TemporaryDirectory() as td:
            app = make_app(td, backend)
            try:
                minted = app.computer_use_action(
                    {"action": "type", "text": "hello desktop"})
                self.assertTrue(minted["needs_approval"])
                self.assertEqual(backend.actions, [])
                card = minted["card"]
                self.assertEqual(card["scope"],
                                 "computer:desktop")
                self.assertFalse(card.get("always_allowable"))
                self.assertIn("hello desktop", card["detail"])
                view = app.resolve_decision(card["id"],
                                            "approve")
                self.assertEqual(len(backend.actions), 1)
                self.assertEqual(view["outcome_state"],
                                 "succeeded")
                receipt = view["agent_result"]
                self.assertEqual(
                    receipt["action_sha256"],
                    action_hash({"action": "type",
                                 "text": "hello desktop"}))
                # Typed text not copied into receipt/proof.
                self.assertNotIn("hello desktop",
                                 str(receipt))
                self.assertNotIn(
                    "hello desktop",
                    str(view["proof_ledger"]))
                satisfied = {r["id"] for r in
                             view["requirements"]
                             if r["satisfied"]}
                self.assertIn("computer_action_completed",
                              satisfied)
                self.assertIn("computer_receipt_recorded",
                              satisfied)
                # Single-use: replay refused.
                with self.assertRaises(Exception):
                    app.resolve_decision(card["id"], "approve")
                self.assertEqual(len(backend.actions), 1)
            finally:
                app.close()

    def test_reject_and_always_run_nothing(self):
        backend = FakeBackend()
        with tempfile.TemporaryDirectory() as td:
            app = make_app(td, backend)
            try:
                card = app.computer_use_action(
                    {"action": "click", "x": 1, "y": 2})["card"]
                with self.assertRaises(Exception):
                    app.resolve_decision(card["id"], "always")
                view = app.resolve_decision(card["id"],
                                            "reject")
                self.assertEqual(view["outcome_state"],
                                 "not_executed")
                self.assertEqual(backend.actions, [])
            finally:
                app.close()

    def test_kill_burns_pending_and_blocks_mint(self):
        backend = FakeBackend()
        with tempfile.TemporaryDirectory() as td:
            app = make_app(td, backend)
            try:
                card = app.computer_use_action(
                    {"action": "move", "x": 1, "y": 1})["card"]
                result = app.computer_use_kill(
                    {"action": "engage"})
                self.assertEqual(result["burned_cards"], 1)
                self.assertTrue(backend.stopped)
                with self.assertRaises(Exception):
                    app.resolve_decision(card["id"], "approve")
                with self.assertRaises(ComputerUseError):
                    app.computer_use_action(
                        {"action": "move", "x": 1, "y": 1})
                status = app.experimental_status()[
                    "features"]["computer_use"]
                self.assertFalse(status["effective"])
                self.assertIn("kill switch", status["reason"])
                app.computer_use_kill({"action": "rearm"})
                minted = app.computer_use_action(
                    {"action": "move", "x": 1, "y": 1})
                self.assertTrue(minted["needs_approval"])
                self.assertEqual(backend.actions, [])
            finally:
                app.close()

    def test_opt_out_burns_pending(self):
        backend = FakeBackend()
        with tempfile.TemporaryDirectory() as td:
            app = make_app(td, backend)
            try:
                card = app.computer_use_action(
                    {"action": "move", "x": 1, "y": 1})["card"]
                app.set_setting(
                    "experimental_computer_use", False)
                with self.assertRaises(Exception):
                    app.resolve_decision(card["id"], "approve")
                self.assertEqual(backend.actions, [])
            finally:
                app.close()

    def test_backend_failure_is_uncertain_not_success(self):
        backend = FakeBackend(fail="tool exploded mid-click")
        with tempfile.TemporaryDirectory() as td:
            app = make_app(td, backend)
            try:
                card = app.computer_use_action(
                    {"action": "click", "x": 1, "y": 1})["card"]
                view = app.resolve_decision(card["id"],
                                            "approve")
                self.assertEqual(view["outcome_state"],
                                 "uncertain")
            finally:
                app.close()

    def test_generic_decision_cannot_mint_computer_scope(self):
        with tempfile.TemporaryDirectory() as td:
            app = MotherShipApp(pathlib.Path(td))
            try:
                with self.assertRaises(Exception):
                    app.create_decision(
                        "x", "y", "computer:desktop")
            finally:
                app.close()

    def test_default_off_effective_off(self):
        with tempfile.TemporaryDirectory() as td:
            app = MotherShipApp(
                pathlib.Path(td), computer_backend=FakeBackend())
            try:
                feature = app.experimental_status()[
                    "features"]["computer_use"]
                self.assertFalse(feature["opt_in"])
                self.assertFalse(feature["effective"])
                self.assertFalse(feature["default"])
            finally:
                app.close()


class AppContainerLogic(unittest.TestCase):
    """Fake-DLL logic only; not containment evidence."""

    def test_selection_explicit_only(self):
        probes = {"bwrap": lambda: True,
                  "sandbox-exec": lambda: True,
                  "job-object": lambda: True,
                  "appcontainer": lambda: True}
        self.assertEqual(
            isolation.select_backend(
                "auto", platform="win32", probes=probes),
            "job-object")
        self.assertEqual(
            isolation.select_backend(
                "appcontainer", platform="win32",
                probes=probes),
            "appcontainer")
        for platform in ("linux", "darwin"):
            self.assertIsNone(isolation.select_backend(
                "appcontainer", platform=platform,
                probes=probes))
        probes["appcontainer"] = lambda: False
        self.assertIsNone(isolation.select_backend(
            "appcontainer", platform="win32", probes=probes))
        self.assertIn("PARTIAL",
                      isolation.backend_label("appcontainer"))
        if os.name != "nt":
            self.assertFalse(isolation.appcontainer_available())
        self.assertEqual(
            ExecPolicy(isolation="appcontainer").isolation,
            "appcontainer")

    def test_profile_name_and_quoting_and_env(self):
        name = isolation.appcontainer_profile_name("C:/x y")
        self.assertRegex(name, r"^mothership\.sandbox\.[0-9a-f]{32}$")
        self.assertEqual(
            name, isolation.appcontainer_profile_name("C:/x y"))
        with self.assertRaises(ValueError):
            isolation.validate_appcontainer_name("bad name!")
        self.assertEqual(
            isolation.windows_command_line(
                ["prog", "a b", 'c"d', "e\\", ""]),
            'prog "a b" "c\\"d" e\\ ""')
        self.assertEqual(
            isolation.windows_command_line(["a", "b c\\"]),
            'a "b c\\\\"')
        self.assertEqual(
            isolation.windows_env_block({"B": "2", "A": "1"}),
            "A=1\x00B=2\x00\x00")
        with self.assertRaises(ValueError):
            isolation.windows_env_block({"A=B": "1"})

    def test_struct_layouts(self):
        if ctypes.sizeof(ctypes.c_void_p) == 8:
            self.assertEqual(
                ctypes.sizeof(isolation._StartupInfoW), 104)
            self.assertEqual(
                ctypes.sizeof(isolation._StartupInfoExW), 112)
            self.assertEqual(
                ctypes.sizeof(
                    isolation._SecurityCapabilities), 24)
            self.assertEqual(
                ctypes.sizeof(
                    isolation._ProcessInformation), 24)
        caps = isolation._security_capabilities(1234)
        self.assertEqual(caps.CapabilityCount, 0)
        self.assertFalse(caps.Capabilities)

    def _fake_dlls(self, calls, create_hr=0, wait=0):
        class Userenv:
            def CreateAppContainerProfile(
                    self, name, display, desc, caps, count,
                    sid_ref):
                calls.append(("create_profile", name, count))
                sid_ref._obj.value = 4242
                return create_hr

            def DeriveAppContainerSidFromAppContainerName(
                    self, name, sid_ref):
                calls.append(("derive_sid", name))
                sid_ref._obj.value = 4242
                return 0

            def DeleteAppContainerProfile(self, name):
                calls.append(("delete_profile", name))
                return 0

        class Advapi32:
            def ConvertSidToStringSidW(self, sid, text_ref):
                calls.append(("sid_string", sid.value))
                text_ref._obj.value = (
                    "S-1-15-2-111-222-333")
                return 1

            def FreeSid(self, sid):
                calls.append(("free_sid", sid.value))
                return None

        class Kernel32:
            def LocalFree(self, ptr):
                return None

            def InitializeProcThreadAttributeList(
                    self, attr, count, flags, size_ref):
                calls.append(("init_attr", count,
                              attr is None))
                size_ref._obj.value = 64
                return 0 if attr is None else 1

            def UpdateProcThreadAttribute(
                    self, attr, flags, attribute, value,
                    size, prev, ret):
                caps = ctypes.cast(
                    value, ctypes.POINTER(
                        isolation._SecurityCapabilities)
                ).contents
                calls.append(("update_attr", attribute,
                              caps.AppContainerSid,
                              caps.CapabilityCount))
                return 1

            def DeleteProcThreadAttributeList(self, attr):
                calls.append(("delete_attr",))
                return None

            def CreateFileW(self, path, access, share, sec,
                            disposition, flags, template):
                calls.append(("create_file", path))
                return 100 + len(calls)

            def SetHandleInformation(self, handle, mask,
                                     flags):
                return 1

            def CreateProcessW(
                    self, app_name, cmd, proc_sec, thread_sec,
                    inherit, flags, env, cwd, startup_ref,
                    proc_ref):
                startup = startup_ref._obj
                calls.append((
                    "create_process", cmd.value, flags,
                    cwd, startup.StartupInfo.cb,
                    bool(startup.lpAttributeList)))
                proc_ref._obj.hProcess = 9001
                proc_ref._obj.hThread = 9002
                proc_ref._obj.dwProcessId = 777
                return 1

            def WaitForSingleObject(self, handle, ms):
                calls.append(("wait", handle, ms))
                return wait

            def TerminateProcess(self, handle, code):
                calls.append(("terminate", handle))
                return 1

            def GetExitCodeProcess(self, handle, code_ref):
                code_ref._obj.value = 0
                return 1

            def CloseHandle(self, handle):
                calls.append(("close", handle))
                return 1

        return {"kernel32": Kernel32(),
                "userenv": Userenv(),
                "advapi32": Advapi32()}

    def _runner(self, calls, grants, **kw):
        class FakeJob:
            def assign(self, proc):
                calls.append(("job_assign", proc._handle))

            def terminate(self):
                calls.append(("job_terminate",))

            def close(self):
                calls.append(("job_close",))

        def grant(argv):
            grants.append(argv)
            return type("R", (), {"returncode": 0})()

        return isolation.WindowsAppContainerRunner(
            "mothership.sandbox.test",
            dlls=self._fake_dlls(calls, **kw),
            grant_runner=grant,
            job_factory=FakeJob)

    def test_launch_sequence_no_capabilities(self):
        calls, grants = [], []
        runner = self._runner(calls, grants)
        outcome = runner.run(
            ["python.exe", "x.py"], cwd="C:/sb/repo",
            env={"PATH": "C:/Windows"}, timeout_s=5,
            stdout_path="C:/sb/tmp/out", stderr_path="C:/sb/tmp/err",
            grant_rw=["C:/sb/repo"], grant_rx=["C:/Python"])
        self.assertEqual(outcome["exit_code"], 0)
        self.assertFalse(outcome["timed_out"])
        self.assertEqual(outcome["capabilities"], [])
        kinds = [c[0] for c in calls]
        self.assertEqual(kinds[0], "create_profile")
        self.assertIn(("update_attr",
                       isolation
                       .PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
                       4242, 0), calls)
        create = [c for c in calls
                  if c[0] == "create_process"][0]
        self.assertTrue(create[2] & isolation
                        .EXTENDED_STARTUPINFO_PRESENT)
        self.assertTrue(create[2] & isolation
                        .CREATE_UNICODE_ENVIRONMENT)
        self.assertIn(("job_assign", 9001), calls)
        self.assertEqual(
            grants[0],
            ["icacls.exe", "C:/sb/repo", "/grant",
             "*S-1-15-2-111-222-333:(OI)(CI)F", "/Q"])
        self.assertIn("(OI)(CI)RX", grants[1][3])

    def test_existing_profile_derives_sid(self):
        calls, grants = [], []
        runner = self._runner(
            calls, grants,
            create_hr=isolation._HRESULT_ALREADY_EXISTS)
        runner.run(["python.exe"], cwd="C:/sb", env={},
                   timeout_s=1, stdout_path="o",
                   stderr_path="e")
        self.assertIn("derive_sid", [c[0] for c in calls])

    def test_grant_failure_refuses_launch(self):
        calls = []
        runner = isolation.WindowsAppContainerRunner(
            "mothership.sandbox.test",
            dlls=self._fake_dlls(calls),
            grant_runner=lambda argv: type(
                "R", (), {"returncode": 5})(),
            job_factory=lambda: None)
        with self.assertRaises(isolation.AppContainerError):
            runner.run(["python.exe"], cwd="C:/sb", env={},
                       timeout_s=1, stdout_path="o",
                       stderr_path="e",
                       grant_rw=["C:/sb/repo"])
        self.assertNotIn("create_process",
                         [c[0] for c in calls])

    def test_timeout_terminates(self):
        calls, grants = [], []
        runner = self._runner(
            calls, grants, wait=isolation._WAIT_TIMEOUT)
        outcome = runner.run(
            ["python.exe"], cwd="C:/sb", env={},
            timeout_s=1, stdout_path="o", stderr_path="e")
        self.assertTrue(outcome["timed_out"])
        self.assertIn(("terminate", 9001), calls)
        self.assertIn(("job_terminate",), calls)


if __name__ == "__main__":
    unittest.main()
