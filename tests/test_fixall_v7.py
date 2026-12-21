import os
import pathlib
import tempfile
import unittest

import injection_defense
import neugi_cli
from mothership_app import connect_ipc


class ScanPruneTests(unittest.TestCase):
    def test_ingest_prunes_skipped_trees(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "node_modules").mkdir()
            (root / "src").mkdir()
            (root / "src" / "a.py").write_text("x=1\n")
            for i in range(50):
                (root / "node_modules" / f"f{i}.py").write_text(
                    "x=1\n")
            cands = neugi_cli._ingest_candidates(root)
            self.assertEqual(
                [c[1].as_posix() for c in cands], ["src/a.py"])

    def test_trust_scan_prunes_and_finds_config(self):
        with tempfile.TemporaryDirectory() as td:
            root = pathlib.Path(td)
            (root / "node_modules").mkdir()
            (root / "node_modules" / "AGENTS.md").write_text(
                "x")
            (root / "AGENTS.md").write_text("y")
            found = injection_defense.workspace_trust_scan(root)
            self.assertEqual([f["path"] for f in found],
                             ["AGENTS.md"])

    def test_long_line_excerpt_bounded(self):
        line = "token " + "x" * 40000
        result = injection_defense.scan_files(
            [("a.md", [line])])
        for finding in result["findings"]:
            self.assertLessEqual(len(finding["excerpt"]), 160)


@unittest.skipUnless(os.name == "posix", "POSIX IPC")
class ConnectIPCTests(unittest.TestCase):
    def test_exchange_without_argv(self):
        with tempfile.TemporaryDirectory() as td:
            server = connect_ipc.ConnectIPCServer(
                td, lambda code: "tok" if code == "abc"
                else None)
            path = server.start()
            try:
                self.assertEqual(
                    connect_ipc.exchange_via_ipc(path, "abc"),
                    "tok")
                self.assertIsNone(
                    connect_ipc.exchange_via_ipc(path, "no"))
                self.assertEqual(
                    oct(pathlib.Path(td).stat().st_mode)[-3:],
                    "700")
            finally:
                server.stop()

    def test_status_honest(self):
        status = connect_ipc.ipc_status()
        self.assertFalse(status["windows_named_pipe"])
        self.assertIn("same-uid", status["residual"])


class HarnessTests(unittest.TestCase):
    def test_windows_probe_honest(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "wrp", "tools/windows_reaudit_probe.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        result = mod.probe(run_targeted=False)
        self.assertIn("PARTIAL", result["label"])


if __name__ == "__main__":
    unittest.main()
