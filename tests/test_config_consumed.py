"""The init starter config is consumed, not decorative.

fix takes fix_defaults (allow_prefix/test_cmds) when flags are
absent, routing/budget reach route/assist/fix through
routing_config, doctor reports what is consumed, explicit flags
win, and a broken or secret-carrying config is a human error.
"""
import contextlib
import io
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import neugi_cli
from mothership_portable_lock import replace_exact_text


def _write(path, text):
    # write_bytes, never write_text: on Windows write_text
    # translates \n to CRLF, which silently changes fixture
    # bytes (a CRLF calc.py vs an LF plan old-text).
    path.write_bytes(text.encode())


def _args(**kw):
    base = {"config": None, "routing_config": None,
            "budget_tokens": None, "budget_cost": None}
    base.update(kw)
    return types.SimpleNamespace(**base)


STARTER = {
    "budget_tokens": 123456,
    "budget_cost_usd": 2.5,
    "routing": {"core_provider": "savant",
                "small_provider": "kilo", "pin": {}},
    "fix_defaults": {
        "allow_prefix": ["src/"],
        "test_cmds": {"unit": "python3 -m unittest discover"},
    },
}


class StarterConfigLoading(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)

    def _write(self, cfg, name="neugi-mothership.json"):
        path = self.dir / name
        _write(path, cfg if isinstance(cfg, str)
               else json.dumps(cfg))
        return path

    def test_explicit_config_loaded(self):
        path = self._write(STARTER, "mine.json")
        cfg, loaded = neugi_cli._load_starter_config(
            _args(config=str(path)))
        self.assertEqual(cfg["budget_tokens"], 123456)
        self.assertEqual(loaded, path)

    def test_default_config_discovered_in_cwd(self):
        self._write(STARTER)
        cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, cwd)
        cfg, path = neugi_cli._load_starter_config(_args())
        self.assertIsNotNone(cfg)
        self.assertEqual(path.name, "neugi-mothership.json")

    def test_absent_default_config_is_none(self):
        cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, cwd)
        cfg, path = neugi_cli._load_starter_config(_args())
        self.assertIsNone(cfg)
        self.assertIsNone(path)

    def test_missing_explicit_config_is_human_error(self):
        with self.assertRaises(SystemExit) as ctx:
            neugi_cli._load_starter_config(
                _args(config=str(self.dir / "nope.json")))
        self.assertIn("does not exist", str(ctx.exception))
        self.assertIn("init", str(ctx.exception))

    def test_broken_json_is_human_error_not_traceback(self):
        path = self._write("{not json", "broken.json")
        with self.assertRaises(SystemExit) as ctx:
            neugi_cli._load_starter_config(
                _args(config=str(path)))
        self.assertIn("not valid JSON", str(ctx.exception))

    def test_type_error_is_human_error(self):
        path = self._write({"budget_tokens": "banana"}, "bad.json")
        with self.assertRaises(SystemExit) as ctx:
            neugi_cli._load_starter_config(
                _args(config=str(path)))
        self.assertIn("budget_tokens", str(ctx.exception))

    def test_secret_keys_refused(self):
        for cfg in ({"api_key": "dummy"},
                    {"routing": {"small_provider": "kilo",
                                 "client_secret": "dummy"}},
                    {"fix_defaults": {"allow_prefix": ["src/"],
                                      "password": "dummy"}}):
            path = self._write(cfg, "secret.json")
            with self.subTest(cfg=list(cfg)):
                with self.assertRaises(SystemExit) as ctx:
                    neugi_cli._load_starter_config(
                        _args(config=str(path)))
                self.assertIn("secrets", str(ctx.exception))


class RoutingBudgetConsumption(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)
        self.starter = self.dir / "neugi-mothership.json"
        _write(self.starter, json.dumps(STARTER))

    def test_starter_routing_and_budget_consumed(self):
        cfg = neugi_cli.routing_config(
            _args(config=str(self.starter)))
        self.assertEqual(cfg["small_provider"], "kilo")
        self.assertEqual(cfg["budget_tokens"], 123456)
        self.assertEqual(cfg["budget_cost_usd"], 2.5)
        meter = neugi_cli.make_meter(cfg)
        self.assertEqual(meter.budget_tokens, 123456)

    def test_routing_config_file_overrides_starter(self):
        routing = self.dir / "routing.json"
        _write(routing, json.dumps(
            {"small_provider": "savant", "budget_tokens": 999}))
        cfg = neugi_cli.routing_config(_args(
            config=str(self.starter),
            routing_config=str(routing)))
        self.assertEqual(cfg["small_provider"], "savant")
        self.assertEqual(cfg["budget_tokens"], 999)
        # Untouched starter values still apply underneath.
        self.assertEqual(cfg["budget_cost_usd"], 2.5)

    def test_budget_flags_override_everything(self):
        cfg = neugi_cli.routing_config(_args(
            config=str(self.starter), budget_tokens=7,
            budget_cost=0.25))
        self.assertEqual(cfg["budget_tokens"], 7)
        self.assertEqual(cfg["budget_cost_usd"], 0.25)

    def test_no_config_keeps_defaults(self):
        cwd = os.getcwd()
        os.chdir(self.dir)
        self.addCleanup(os.chdir, cwd)
        self.starter.unlink()
        cfg = neugi_cli.routing_config(_args())
        self.assertEqual(cfg["small_provider"], "savant")
        self.assertIsNone(cfg["budget_tokens"])


class InitAndDoctor(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = pathlib.Path(self._tmp.name)

    def test_init_writes_consumed_template(self):
        out = self.dir / "neugi-mothership.json"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = neugi_cli.cmd_init(types.SimpleNamespace(
                out=str(out)))
        self.assertEqual(rc, 0)
        text = buf.getvalue()
        self.assertNotIn("not consumed", text)
        self.assertIn("fix_defaults", text)
        cfg = json.loads(out.read_text(encoding="utf-8"))
        self.assertNotIn("not consumed", cfg["_comment"])
        # The written template loads and routes cleanly.
        loaded, _ = neugi_cli._load_starter_config(
            _args(config=str(out)))
        self.assertEqual(
            loaded["fix_defaults"]["allow_prefix"], ["src/"])
        routing = neugi_cli.routing_config(
            _args(config=str(out)))
        self.assertEqual(routing["small_provider"], "savant")
        # init never overwrites.
        with contextlib.redirect_stdout(io.StringIO()):
            rc = neugi_cli.cmd_init(types.SimpleNamespace(
                out=str(out)))
        self.assertEqual(rc, 2)

    def test_doctor_reports_consumed_config(self):
        path = self.dir / "neugi-mothership.json"
        _write(path, json.dumps(STARTER))
        buf = io.StringIO()
        env = {k: v for k, v in os.environ.items()
               if k != "SUBQ_API_KEY"}
        with mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(buf):
            rc = neugi_cli.cmd_doctor(types.SimpleNamespace(
                config=str(path),
                organism_home=str(self.dir / "home")))
        out = buf.getvalue()
        self.assertIn("consumed by fix/route/assist", out)
        self.assertIn("routing.small_provider=kilo", out)
        self.assertIn("budget_tokens=123456", out)
        self.assertIn("fix allow_prefix=src/", out)
        self.assertIn("fix test_cmds=unit", out)
        self.assertIn(rc, (0, 1))  # isolation may warn/fail by host

    def test_doctor_flags_broken_config(self):
        path = self.dir / "neugi-mothership.json"
        _write(path, "{broken")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = neugi_cli.cmd_doctor(types.SimpleNamespace(
                config=str(path),
                organism_home=str(self.dir / "home")))
        self.assertEqual(rc, 1)
        self.assertIn("not valid JSON", buf.getvalue())


@unittest.skipUnless(shutil.which("git"), "git required")
class FixConsumesConfig(unittest.TestCase):
    """End-to-end: fix with no --allow-prefix/--test-cmd flags."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = pathlib.Path(self._tmp.name) / "repo"
        (self.repo / "src").mkdir(parents=True)
        (self.repo / "tests").mkdir()
        _write(self.repo / "src" / "calc.py",
               "def add(a, b):\n    return a - b  # bug\n")
        _write(self.repo / "tests" / "test_calc.py",
               "import sys, unittest\n"
               "sys.path.insert(0, 'src')\n"
               "from calc import add\n"
               "class T(unittest.TestCase):\n"
               "    def test_add(self):\n"
               "        self.assertEqual(add(2, 3), 5)\n")
        plan = {"steps": [
            {"order": 1, "op": "run_tests", "test_label": "unit",
             "claim": "self.assertEqual(add(2, 3), 5)",
             "position": "tests/test_calc.py:L6",
             "rationale": "confirm red"},
            {"order": 2, "op": "replace_exact",
             "path": "src/calc.py",
             "old": "    return a - b  # bug\n",
             "new": "    return a + b\n",
             "claim": "return a - b  # bug",
             "position": "src/calc.py:L2",
             "rationale": "fix operator"},
            {"order": 3, "op": "run_tests", "test_label": "unit",
             "claim": "self.assertEqual(add(2, 3), 5)",
             "position": "tests/test_calc.py:L6",
             "rationale": "confirm green"},
        ]}
        _write(self.repo / "plan.json", json.dumps(plan))
        python = sys.executable.replace("\\", "/")
        cfg = {"fix_defaults": {
            "allow_prefix": ["src/"],
            "test_cmds": {
                "unit": f"{python} -m unittest discover -s tests"}}}
        _write(self.repo / "neugi-mothership.json",
               json.dumps(cfg))
        self._git("init", "-q", "-b", "main")
        self._git("add", "-A")
        self._git("-c", "user.name=t", "-c",
                  "user.email=t@example.com", "commit", "-qm", "init")

    def _git(self, *argv):
        subprocess.run(["git", *argv], cwd=self.repo, check=True,
                       capture_output=True, text=True, encoding="utf-8", errors="replace")

    def _fix(self, *extra):
        env = dict(os.environ)
        env["HOME"] = str(pathlib.Path(self._tmp.name) / "home")
        env.pop("SUBQ_API_KEY", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "neugi_cli.py"), "fix",
             "--repo", ".", "--task", "Fix the add bug",
             "--mock-plan", "plan.json", "--approve",
             "--export", str(pathlib.Path(self._tmp.name)
                             / "export"),
             *extra],
            cwd=self.repo, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120)

    def test_fix_defaults_from_config_only(self):
        proc = self._fix()
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)
        self.assertIn("supplied fix defaults", proc.stdout)
        self.assertIn("allow_prefix", proc.stdout)
        self.assertIn("test_cmds", proc.stdout)
        self.assertIn("return a + b",
                      (self.repo / "src" / "calc.py").read_text(encoding="utf-8"))

    def test_explicit_flag_wins_over_config(self):
        # Config prefix would refuse the src/ edit; the explicit
        # flag must win and the fix must still land.
        cfg = json.loads(
            (self.repo / "neugi-mothership.json").read_text(encoding="utf-8"))
        cfg["fix_defaults"]["allow_prefix"] = ["docs/"]
        _write(self.repo / "neugi-mothership.json",
               json.dumps(cfg))
        proc = self._fix("--allow-prefix", "src/")
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)
        self.assertIn("return a + b",
                      (self.repo / "src" / "calc.py").read_text(encoding="utf-8"))

    def test_fix_lf_plan_on_crlf_checkout(self):
        # Windows checkout: calc.py CRLF, plan old-text LF.
        calc = self.repo / "src" / "calc.py"
        calc.write_bytes(
            b"def add(a, b):\r\n    return a - b  # bug\r\n")
        # autocrlf would normalize the CRLF fixture back to
        # the committed LF blob and leave nothing to commit
        # on Windows CI; pin it off for this commit.
        self._git("-c", "core.autocrlf=false", "add", "-A")
        self._git("-c", "core.autocrlf=false",
                  "-c", "user.name=t", "-c",
                  "user.email=t@example.com",
                  "commit", "-qm", "crlf checkout")
        proc = self._fix()
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)
        data = calc.read_bytes()
        self.assertIn(b"return a + b\r\n", data)
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_broken_config_is_human_error(self):
        _write(self.repo / "neugi-mothership.json", "{broken")
        proc = self._fix()
        self.assertNotEqual(proc.returncode, 0)
        combined = proc.stdout + proc.stderr
        self.assertIn("Config error", combined)
        self.assertNotIn("Traceback", combined)


class ReplaceExactLineEndings(unittest.TestCase):
    """LF plan vs CRLF checkout (and reverse) must still edit,
    preserving the file's ending style; ambiguity refuses."""

    def test_lf_old_matches_crlf_file(self):
        text = "def add(a, b):\r\n    return a - b\r\n"
        count, out = replace_exact_text(
            text, "    return a - b\n", "    return a + b\n")
        self.assertEqual(count, 1)
        self.assertEqual(
            out, "def add(a, b):\r\n    return a + b\r\n")

    def test_crlf_old_matches_lf_file(self):
        text = "a\nb\n"
        count, out = replace_exact_text(text, "b\r\n", "c\r\n")
        self.assertEqual((count, out), (1, "a\nc\n"))

    def test_exact_match_wins_unchanged(self):
        text = "a\r\nb\n"
        count, out = replace_exact_text(text, "b\n", "c\n")
        self.assertEqual((count, out), (1, "a\r\nc\n"))

    def test_ambiguous_after_conversion_refuses(self):
        text = "x\r\nx\r\n"
        count, out = replace_exact_text(text, "x\n", "y\n")
        self.assertEqual(count, 2)
        self.assertIsNone(out)

    def test_absent_still_zero(self):
        count, out = replace_exact_text("a\r\n", "z\n", "y\n")
        self.assertEqual((count, out), (0, None))


if __name__ == "__main__":
    unittest.main()
