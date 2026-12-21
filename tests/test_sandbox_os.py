"""Per-OS sandbox backends + egress allowlist (Lane A).

Linux proves bwrap selection and fail-closed refusal of the
macOS/Windows backends; the sandbox-exec profile and Job
Object limit struct are asserted structurally here and gated
by real runtime probes on their own platforms. Physical
macOS/Windows execution is PARTIAL (unproven in this build),
which the labels and docs/THREAT-MODEL.md state.
"""
import ctypes
import os
import pathlib
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_executor import ExecPolicy, GitSandbox, PolicyError
from mothership_executor import isolation


def _probes(**overrides):
    probes = {"bwrap": lambda: True,
              "sandbox-exec": lambda: True,
              "job-object": lambda: True}
    probes.update(overrides)
    return probes


class BackendSelection(unittest.TestCase):
    def test_auto_picks_platform_backend(self):
        self.assertEqual(
            isolation.select_backend(
                "auto", platform="linux", probes=_probes()),
            "bwrap")
        self.assertEqual(
            isolation.select_backend(
                "auto", platform="darwin", probes=_probes()),
            "sandbox-exec")
        self.assertEqual(
            isolation.select_backend(
                "auto", platform="win32", probes=_probes()),
            "job-object")

    def test_required_backend_wrong_platform_unavailable(self):
        # Fail closed: no silent substitute backend.
        for mode, platform in (("sandbox-exec", "linux"),
                               ("job-object", "darwin"),
                               ("bwrap", "win32"),
                               ("bwrap", "darwin")):
            self.assertIsNone(isolation.select_backend(
                mode, platform=platform, probes=_probes()),
                (mode, platform))

    def test_probe_failure_means_unavailable(self):
        probes = _probes(**{"sandbox-exec": lambda: False})
        self.assertIsNone(isolation.select_backend(
            "sandbox-exec", platform="darwin", probes=probes))
        self.assertIsNone(isolation.select_backend(
            "auto", platform="darwin", probes=probes))

    def test_none_and_unknown_mode(self):
        self.assertIsNone(isolation.select_backend(
            "none", platform="linux", probes=_probes()))
        with self.assertRaises(ValueError):
            isolation.select_backend("vm", platform="linux")

    def test_labels_do_not_overclaim(self):
        self.assertIn("not AppContainer",
                      isolation.backend_label("job-object"))
        self.assertIn("same user",
                      isolation.backend_label("sandbox-exec"))

    def test_probes_false_off_platform(self):
        if sys.platform != "darwin":
            self.assertFalse(isolation.sandbox_exec_available())
        if os.name != "nt":
            self.assertFalse(isolation.job_object_available())
            with self.assertRaises(RuntimeError):
                isolation.WindowsJobObject()


class SandboxExecProfile(unittest.TestCase):
    def test_deny_default_no_network_sandbox_rw(self):
        with tempfile.TemporaryDirectory() as td:
            repo = pathlib.Path(td) / "repo"
            profile = isolation.build_sandbox_profile(
                ["/usr/bin/python3", "x.py"], repo, repo, repo)
            # SBPL escapes backslashes; normalise so path
            # assertions read the same on Windows temp paths.
            profile = profile.replace("\\\\", "\\")
            self.assertIn("(deny default)", profile)
            self.assertIn("(deny network*)", profile)
            self.assertNotIn("allow network", profile)
            self.assertIn(f'(subpath "{repo.resolve()}")',
                          profile)
            # The operator home / parent of the sandbox is
            # never granted.
            self.assertNotIn(f'(subpath "{pathlib.Path(td).resolve()}")',
                             profile)
            # Exact grant check: the sandbox may live under
            # home (Windows temp), but home itself is not a
            # granted subpath.
            self.assertNotIn(
                f'(subpath "{pathlib.Path.home()}")', profile)

    def test_extra_ro_is_read_only(self):
        with tempfile.TemporaryDirectory() as td:
            repo = pathlib.Path(td) / "repo"
            extra = pathlib.Path(td) / "toolchain"
            profile = isolation.build_sandbox_profile(
                ["/usr/bin/python3"], repo, repo, repo,
                extra_ro_binds=(str(extra),))
            write_lines = [line for line in profile.splitlines()
                           if "file-write" in line]
            self.assertTrue(write_lines)
            for line in write_lines:
                self.assertNotIn(str(extra.resolve()), line)

    def test_quote_in_path_is_escaped_not_injected(self):
        with tempfile.TemporaryDirectory() as td:
            repo = pathlib.Path(td) / 're"po) (allow network*) (x'
            profile = isolation.build_sandbox_profile(
                ["/usr/bin/python3"], repo, repo, repo)
            # The quote is escaped, so the injected text
            # stays inside the path string literal.
            self.assertIn('re\\"po) (allow network*) (x"',
                          profile)
            self.assertNotIn('re"po)', profile)

    def test_argv_shape(self):
        with tempfile.TemporaryDirectory() as td:
            argv = isolation.build_sandbox_exec_argv(
                ["/usr/bin/python3", "x.py"], td, td, td,
                _exe="/usr/bin/sandbox-exec")
            self.assertEqual(argv[:2],
                             ["/usr/bin/sandbox-exec", "-p"])
            self.assertEqual(argv[3:],
                             ["/usr/bin/python3", "x.py"])


class JobObjectLimits(unittest.TestCase):
    def test_limit_struct_flags_and_values(self):
        info = isolation._job_limit_struct(64, 1 << 30)
        flags = info.BasicLimitInformation.LimitFlags
        self.assertTrue(
            flags & isolation.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE)
        self.assertTrue(
            flags & isolation.JOB_OBJECT_LIMIT_ACTIVE_PROCESS)
        self.assertTrue(
            flags & isolation.JOB_OBJECT_LIMIT_PROCESS_MEMORY)
        self.assertEqual(
            info.BasicLimitInformation.ActiveProcessLimit, 64)
        self.assertEqual(info.ProcessMemoryLimit, 1 << 30)
        # Extended-limit struct layout (Win64): basic (64) +
        # io counters (48) + 4 SIZE_T fields.
        if ctypes.sizeof(ctypes.c_size_t) == 8:
            self.assertEqual(ctypes.sizeof(info), 144)

    def test_limit_struct_rejects_bad_limits(self):
        for bad in ((0, 1), (1, 0), (True, 1), (1, -5)):
            with self.assertRaises(ValueError):
                isolation._job_limit_struct(*bad)


class EgressAllowlist(unittest.TestCase):
    PUBLIC = staticmethod(lambda host: ["93.184.216.34"])

    def test_empty_allowlist_denies_all(self):
        ok, _ = isolation.check_egress_host(
            "example.com", [], resolver=self.PUBLIC)
        self.assertFalse(ok)
        ok, _ = isolation.check_egress_host(
            "example.com", "example.com", resolver=self.PUBLIC)
        self.assertFalse(ok)

    def test_exact_and_wildcard(self):
        self.assertTrue(isolation.check_egress_host(
            "api.example.com", ["*.example.com"],
            resolver=self.PUBLIC)[0])
        # Wildcard does not match the apex.
        self.assertFalse(isolation.check_egress_host(
            "example.com", ["*.example.com"],
            resolver=self.PUBLIC)[0])
        self.assertFalse(isolation.check_egress_host(
            "evil-example.com", ["*.example.com"],
            resolver=self.PUBLIC)[0])
        self.assertFalse(isolation.check_egress_host(
            "api.example.com.evil.com", ["*.example.com"],
            resolver=self.PUBLIC)[0])

    def test_private_answers_poison_lookup(self):
        for answers in (["127.0.0.1"], ["10.0.0.5"],
                        ["169.254.169.254"],
                        ["93.184.216.34", "192.168.1.1"],
                        ["::1"], ["fe80::1"], []):
            ok, _ = isolation.check_egress_host(
                "api.example.com", ["api.example.com"],
                resolver=lambda host, a=answers: a)
            self.assertFalse(ok, answers)

    def test_resolver_failure_denies(self):
        def boom(host):
            raise OSError("nxdomain")
        self.assertFalse(isolation.check_egress_host(
            "api.example.com", ["api.example.com"],
            resolver=boom)[0])

    def test_literal_and_numeric_spellings(self):
        self.assertFalse(isolation.check_egress_host(
            "127.0.0.1", ["127.0.0.1"])[0])
        self.assertFalse(isolation.check_egress_host(
            "2130706433", ["2130706433"])[0])
        self.assertFalse(isolation.check_egress_host(
            "0x7f000001", ["0x7f000001"])[0])
        self.assertTrue(isolation.check_egress_host(
            "93.184.216.34", ["93.184.216.34"])[0])

    def test_private_only_when_explicit_and_allowlisted(self):
        self.assertTrue(isolation.check_egress_host(
            "127.0.0.1", ["127.0.0.1"], allow_private=True)[0])
        self.assertFalse(isolation.check_egress_host(
            "127.0.0.1", ["example.com"],
            allow_private=True)[0])

    def test_malformed_hosts_denied(self):
        for host in ("", "a b.com", "user@example.com",
                     "example.com:443", "exam_ple.com",
                     "*.example.com", "example.com/path",
                     None, 42):
            self.assertFalse(isolation.check_egress_host(
                host, ["example.com"],
                resolver=self.PUBLIC)[0], host)


@unittest.skipUnless(sys.platform.startswith("linux"),
                     "fail-closed cross-platform refusal is "
                     "asserted from Linux")
class ExecutorFailClosed(unittest.TestCase):
    def test_policy_accepts_new_modes_rejects_bogus(self):
        for mode in isolation.ISOLATION_MODES:
            ExecPolicy(isolation=mode)
        with self.assertRaises(PolicyError):
            ExecPolicy(isolation="vm")

    def test_required_foreign_backend_refuses_code(self):
        for mode in ("sandbox-exec", "job-object",
                     "appcontainer"):
            with GitSandbox(
                    task_id="os-sandbox",
                    policy=ExecPolicy(
                        allow_code_execution=True,
                        isolation=mode)) as sb:
                self.assertEqual(
                    sb.isolation_label,
                    f"{mode}-required-unavailable")
                result = sb.run(
                    ["python3", "-c",
                     "open('marker.txt','w').write('ran')"])
                self.assertFalse(result.ok, mode)
                self.assertIn("fail closed", result.rejected)
                self.assertEqual(
                    result.isolation,
                    f"{mode}-required-unavailable")
                self.assertFalse(
                    (sb.repo / "marker.txt").exists(), mode)

    def test_auto_still_runs_code_on_linux(self):
        with GitSandbox(
                task_id="os-sandbox-auto",
                policy=ExecPolicy(
                    allow_code_execution=True)) as sb:
            result = sb.run(["python3", "-c", "print('hi')"])
            self.assertTrue(result.ok, result.to_dict())
            self.assertIn("hi", result.stdout)
            self.assertIn(result.isolation,
                          ("bwrap",
                           "netns-only (same-uid residual)",
                           "policy-only (same-uid residual)"))


if __name__ == "__main__":
    unittest.main()
