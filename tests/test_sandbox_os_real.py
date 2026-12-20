"""Real OS sandbox backend proof (darwin sandbox-exec, nt Job).

The structural suite (test_sandbox_os.py) proves profile and
limit shapes everywhere; this file proves the backends
actually enforce on their own platforms. Each class is
skipUnless its platform, so Linux runs neither and claims
nothing: CI on macOS/Windows is what turns these green, and
until a CI run does, physical proof stays PARTIAL.
"""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_executor import isolation


@unittest.skipUnless(sys.platform == "darwin",
                     "sandbox-exec is macOS only; CI macos "
                     "runner proves this")
class SandboxExecReal(unittest.TestCase):
    def _run(self, argv, sandbox_dir):
        wrapped = isolation.build_sandbox_exec_argv(
            argv, sandbox_dir, sandbox_dir, sandbox_dir)
        return subprocess.run(
            wrapped, capture_output=True, text=True,
            timeout=30, encoding="utf-8", errors="replace")

    def test_probe_agrees_with_platform(self):
        if not isolation.sandbox_exec_available():
            # Diagnostic ladder: which widening lets a
            # trivial process start at all on this host?
            import shutil
            exe = shutil.which("sandbox-exec")
            base = isolation.build_sandbox_profile(
                ["/usr/bin/true"], "/tmp", "/tmp", "/tmp")
            variants = {
                "current": base,
                "allow-default":
                    "(version 1)\n(allow default)\n",
                "plus-file-read-all":
                    base + "(allow file-read*)\n",
                "plus-read-narrow":
                    base + "(allow file-read* "
                    "(subpath \"/Library\") "
                    "(subpath \"/opt\") "
                    "(subpath \"/private/var/folders\") "
                    "(subpath \"/private/tmp\") "
                    "(literal \"/\"))\n",
                "plus-read-users":
                    base + "(allow file-read* "
                    "(subpath \"/Users\"))\n",
                "plus-read-private":
                    base + "(allow file-read* "
                    "(subpath \"/private\"))\n",
                "plus-network":
                    base + "(allow network*)\n",
                "deny-default-only":
                    "(version 1)\n(deny default)\n"
                    "(allow process-exec*)\n"
                    "(allow file-read*)\n"
                    "(allow mach*)\n",
            }
            results = {}
            for name, profile in variants.items():
                for cmd in (["/usr/bin/true"],
                            [sys.executable, "-c", "pass"]):
                    r = subprocess.run(
                        [exe, "-p", profile, *cmd],
                        capture_output=True, text=True,
                        timeout=30)
                    results[f"{name}:{cmd[0]}"] = (
                        r.returncode, r.stderr[:200])
            self.fail(f"sandbox-exec probe false; "
                      f"ladder={results}")
        self.assertTrue(isolation.sandbox_exec_available())

    def test_write_inside_ok_outside_denied_network_denied(self):
        python = "/usr/bin/python3" \
            if pathlib.Path("/usr/bin/python3").exists() \
            else sys.executable
        with tempfile.TemporaryDirectory() as td:
            inside = pathlib.Path(td) / "inside"
            inside.mkdir()
            outside = pathlib.Path(td) / "outside.txt"
            # Absolute inside path: the assertion is about
            # the profile, not the working directory.
            ok = self._run(
                [python, "-c",
                 f"open({str(inside / 'marker.txt')!r},'w')"
                 ".write('in')"],
                inside)
            self.assertEqual(
            ok.returncode, 0,
            f"stderr={ok.stderr!r} profile="
            + isolation.build_sandbox_profile(
                [python, "-c", "pass"], inside, inside,
                inside))
            self.assertTrue((inside / "marker.txt").exists())

            denied = self._run(
                [python, "-c",
                 f"open({str(outside)!r},'w').write('out')"],
                inside)
            self.assertNotEqual(denied.returncode, 0)
            self.assertFalse(outside.exists())

            net = self._run(
                [python, "-c",
                 "import socket; "
                 "socket.create_connection("
                 "('127.0.0.1', 9), timeout=5)"],
                inside)
            self.assertNotEqual(net.returncode, 0)

    def test_executor_backend_end_to_end(self):
        from mothership_executor import ExecPolicy, GitSandbox
        with GitSandbox(
                task_id="os-real-darwin",
                policy=ExecPolicy(
                    allow_code_execution=True,
                    isolation="sandbox-exec")) as sb:
            self.assertIn("sandbox-exec", sb.isolation_label)
            result = sb.run(
                ["python3", "-c",
                 "open('inside.txt','w').write('ok'); "
                 "print('ran')"])
            self.assertTrue(result.ok, result.to_dict())
            self.assertTrue((sb.repo / "inside.txt").exists())


@unittest.skipUnless(os.name == "nt",
                     "Job Objects are Windows only; CI "
                     "windows runner proves this")
class JobObjectReal(unittest.TestCase):
    def test_probe_agrees_with_platform(self):
        self.assertTrue(isolation.job_object_available())

    def test_kill_on_close_reaps_child(self):
        proc = subprocess.Popen(
            [sys.executable, "-c",
             "import time; time.sleep(60)"])
        try:
            job = isolation.WindowsJobObject()
            job.assign(proc)
            job.close()  # KILL_ON_JOB_CLOSE
            self.assertIsNotNone(proc.wait(timeout=15))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()

    def test_active_process_limit_blocks_grandchild(self):
        # Limit 1: the leader holds the only slot, so its own
        # attempt to spawn a child must fail inside the job.
        script = (
            "import subprocess, sys\n"
            "try:\n"
            "    subprocess.run([sys.executable, '-c', "
            "'pass'], timeout=20)\n"
            "    print('spawned')\n"
            "except OSError as exc:\n"
            "    print('blocked', type(exc).__name__)\n")
        proc = subprocess.Popen(
            [sys.executable, "-c", script],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace")
        try:
            job = isolation.WindowsJobObject(max_processes=1)
            job.assign(proc)
            out, _err = proc.communicate(timeout=30)
            job.close()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        self.assertIn("blocked", out)

    def test_executor_backend_end_to_end(self):
        from mothership_executor import ExecPolicy, GitSandbox
        with GitSandbox(
                task_id="os-real-windows",
                policy=ExecPolicy(
                    allow_code_execution=True,
                    isolation="job-object")) as sb:
            self.assertIn("job-object", sb.isolation_label)
            result = sb.run(
                ["python3", "-c", "print('ran')"])
            self.assertTrue(result.ok, result.to_dict())
            self.assertIn("ran", result.stdout)


if __name__ == "__main__":
    unittest.main()
