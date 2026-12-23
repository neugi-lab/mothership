"""External-gate harness (fix-all v8): SearXNG / SCIP / TUN.

The probe must stay honest: proven=false without real
evidence, no network without an explicit loopback URL, no
SCIP run without the explicit flag, env presence without
values, nothing installed, nothing spent.
"""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load_probe():
    spec = importlib.util.spec_from_file_location(
        "external_gates_probe",
        ROOT / "tools" / "external_gates_probe.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


probe_mod = _load_probe()
NO_BINARY = lambda name: None  # noqa: E731


class SearxngGateTests(unittest.TestCase):
    def test_no_url_no_probe_no_network(self):
        def forbidden(url, timeout=5):
            raise AssertionError("probed without a URL")
        result = probe_mod.probe(
            env={}, which=NO_BINARY,
            searxng_probe=forbidden)
        gate = result["gates"]["searxng_real"]
        self.assertFalse(gate["configured"])
        self.assertFalse(gate["probed"])
        self.assertFalse(gate["proven"])
        self.assertFalse(result["all_proven"])

    def test_url_probed_via_injected_probe_ok(self):
        seen = {}

        def fake(url, timeout=5):
            seen["url"] = url
            return {"ok": True, "base": url, "results": 3,
                    "engines": ["duckduckgo"],
                    "latency_ms": 4,
                    "note": "real loopback SearXNG answered "
                            "JSON"}
        result = probe_mod.probe(
            env={}, searxng_url="http://127.0.0.1:8080",
            which=NO_BINARY, searxng_probe=fake)
        gate = result["gates"]["searxng_real"]
        self.assertEqual(seen["url"], "http://127.0.0.1:8080")
        self.assertTrue(gate["probed"])
        self.assertTrue(gate["proven"])
        self.assertTrue(gate["human_witness_required"])

    def test_url_from_env_and_unreachable_unproven(self):
        def fake(url, timeout=5):
            return {"ok": False, "base": url,
                    "latency_ms": 1, "note": "unreachable"}
        result = probe_mod.probe(
            env={"NEUGI_SEARXNG_LOCAL_URL":
                 "http://127.0.0.1:9999"},
            which=NO_BINARY, searxng_probe=fake)
        gate = result["gates"]["searxng_real"]
        self.assertTrue(gate["configured"])
        self.assertFalse(gate["proven"])

    def test_public_url_refused_before_network(self):
        # Real probe_searxng_local: validation refuses a
        # non-loopback URL before any socket is opened.
        result = probe_mod.probe(
            env={}, searxng_url="https://example.com",
            which=NO_BINARY)
        gate = result["gates"]["searxng_real"]
        self.assertFalse(gate["probed"])
        self.assertFalse(gate["proven"])
        self.assertIn("loopback", gate["note"])


class ScipGateTests(unittest.TestCase):
    def test_detection_without_flag_never_runs(self):
        def forbidden(argv):
            raise AssertionError("SCIP ran without flag")
        result = probe_mod.probe(
            env={}, which=lambda name: "/usr/bin/scip-python",
            scip_runner=forbidden)
        gate = result["gates"]["scip"]
        self.assertTrue(gate["binary_present"])
        self.assertFalse(gate["ran"])
        self.assertFalse(gate["proven"])

    def test_run_flag_without_binary_unproven(self):
        result = probe_mod.probe(
            env={}, run_scip=True, which=NO_BINARY)
        gate = result["gates"]["scip"]
        self.assertFalse(gate["binary_present"])
        self.assertFalse(gate["ran"])
        self.assertFalse(gate["proven"])

    def test_explicit_run_proves_with_hash(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "a.py").write_text("x = 1\n")

            class Proc:
                returncode = 0

            seen_argv = []

            def runner(argv):
                seen_argv.extend(argv)
                out = pathlib.Path(
                    argv[argv.index("--output") + 1])
                out.write_bytes(b"fake-index-bytes")
                return Proc()
            result = probe_mod.probe(
                env={}, scip_root=root, run_scip=True,
                which=lambda name: "/usr/bin/scip-python",
                scip_runner=runner)
            gate = result["gates"]["scip"]
            self.assertTrue(gate["ran"])
            self.assertTrue(gate["proven"])
            self.assertEqual(gate["run"]["bytes"], 16)
            self.assertEqual(len(gate["run"]["sha256"]), 64)
            self.assertEqual(
                seen_argv[seen_argv.index("--cwd") + 1],
                str(root.resolve()))
            self.assertIn("--project-name", seen_argv)
            self.assertIn("--project-version", seen_argv)
            self.assertNotIn(str(root.resolve()),
                             seen_argv[-1:])


class LiveTunKeyGateTests(unittest.TestCase):
    def test_presence_without_values_never_proven(self):
        marker = "marker-test-value-must-not-appear"
        result = probe_mod.probe(
            env={"SUBQ_API_KEY": marker}, which=NO_BINARY)
        gate = result["gates"]["live_tun_key"]
        self.assertTrue(
            gate["key_env_present"]["SUBQ_API_KEY"])
        self.assertFalse(
            gate["key_env_present"]["NVIDIA_API_KEY"])
        self.assertTrue(gate["any_key_present"])
        self.assertFalse(gate["proven"])
        self.assertNotIn(marker, json.dumps(result))

    def test_empty_env_all_unproven(self):
        result = probe_mod.probe(env={}, which=NO_BINARY)
        self.assertFalse(
            result["gates"]["live_tun_key"]
            ["any_key_present"])
        for gate in result["gates"].values():
            self.assertFalse(gate["proven"])
        self.assertIn("PARTIAL", result["label"])


class CliTests(unittest.TestCase):
    def test_cli_json_honest_without_inputs(self):
        env = dict(os.environ)
        for name in ("SUBQ_API_KEY", "NVIDIA_API_KEY",
                     "NEUGI_SEARXNG_LOCAL_URL"):
            env.pop(name, None)
        proc = subprocess.run(
            [sys.executable,
             str(ROOT / "tools" / "external_gates_probe.py")],
            cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertFalse(result["all_proven"])
        self.assertFalse(
            result["gates"]["searxng_real"]["probed"])
        self.assertFalse(result["gates"]["scip"]["ran"])
        for gate in result["gates"].values():
            self.assertFalse(gate["proven"])

    def test_docs_name_the_harness(self):
        text = (ROOT / "docs" / "PHYSICAL-GATES.md") \
            .read_text(encoding="utf-8")
        self.assertIn("external_gates_probe.py", text)
        self.assertIn("--run-scip", text)


if __name__ == "__main__":
    unittest.main()
