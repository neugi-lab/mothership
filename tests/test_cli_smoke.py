"""CLI smoke: demo PASS, doctor runs, route explains offline."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _run(argv, cwd, env_extra=None):
    env = dict(os.environ)
    env.pop("SUBQ_API_KEY", None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, *argv], cwd=cwd, env=env,
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


class CliSmoke(unittest.TestCase):
    def test_demo_passes_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run([str(ROOT / "demo.py")], cwd=tmp)
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)
        self.assertIn("MOCK DEMO result: PASS", proc.stdout)
        self.assertIn("not a model score", proc.stdout)

    def test_doctor_runs_without_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run(
                [str(ROOT / "neugi_cli.py"), "doctor"],
                cwd=tmp,
                env_extra={"HOME": tmp,
                           "NEUGI_MOTHERSHIP_HOME":
                               str(pathlib.Path(tmp) / "home")})
        self.assertIn(proc.returncode, (0, 1),
                      proc.stdout + proc.stderr)
        self.assertIn("NeuGI MotherShip v", proc.stdout)
        self.assertNotIn("Traceback", proc.stdout + proc.stderr)

    def test_route_explains_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run(
                [str(ROOT / "neugi_cli.py"), "route",
                 "--kind", "classify", "--text", "short text",
                 "--organism-home", str(pathlib.Path(tmp) / "home")],
                cwd=tmp, env_extra={"HOME": tmp})
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)
        self.assertIn('"provider"', proc.stdout)

    def test_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = _run([str(ROOT / "neugi_cli.py"), "--version"],
                        cwd=tmp)
        self.assertEqual(proc.returncode, 0)
        self.assertIn("neugi-mothership", proc.stdout)


if __name__ == "__main__":
    unittest.main()
