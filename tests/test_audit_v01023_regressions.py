"""Regression tests for audit v0.10.23 fixes (PARTIAL candidate)."""
import os
import pathlib
import tempfile
import threading
import unittest
from unittest import mock


class FirewallDoubleSpend(unittest.TestCase):
    def test_token_single_use_under_threads(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = mock.patch.dict(os.environ, {
                "NEUGI_HUMAN_AUTHORITY_KEY": "audit-test-key-0123456789",
                "NEUGI_HOME": tmp})
            env.start(); self.addCleanup(env.stop)
            from mothership_executor.firewall import (
                Action, PrivilegedActionFirewall, WRITE_SENSITIVE)
            fw = PrivilegedActionFirewall()
            action = Action(WRITE_SENSITIVE, "write", detail={"p": "x"})
            token = fw.mint_approval_token(action, "rangga")
            results = []
            barrier = threading.Barrier(8)
            def spend():
                barrier.wait()
                results.append(fw.authorize(action, approval_token=dict(token)).allowed)
            threads = [threading.Thread(target=spend) for _ in range(8)]
            for t in threads: t.start()
            for t in threads: t.join()
            self.assertEqual(results.count(True), 1, results)


class DiscussAndMerge(unittest.TestCase):
    def test_discuss_never_approved(self):
        from mothership_core_session import CoreSession, ItemStatus
        s = CoreSession()
        item = s.submit("halo", direct=False)
        out = s.sync_decision(item.item_id, "approved", executed=True)
        self.assertNotIn(out.status, (ItemStatus.DISETUJUI, ItemStatus.DONE))

    def test_merge_keeps_options_and_promoted(self):
        from mothership_core_session import SharedSessionStore
        old = {"session": {"items": [], "approvals": [],
               "options": [{"option_id": "o1"}], "promoted": ["a"], "seq": 1}}
        new = {"session": {"items": [], "approvals": [],
               "options": [{"option_id": "o2"}], "promoted": ["b"], "seq": 2}}
        merged = SharedSessionStore._merge(old, new)
        ids = {o["option_id"] for o in merged["session"]["options"]}
        self.assertEqual(ids, {"o1", "o2"})
        self.assertEqual(set(merged["session"]["promoted"]), {"a", "b"})


class TuiDecoderSplit(unittest.TestCase):
    def test_split_at_every_byte(self):
        from mothership_core_session import TuiInputDecoder
        payload = "aé\x1b[A\x1b[3~z".encode("utf-8")
        for cut in range(len(payload) + 1):
            d = TuiInputDecoder()
            events = d.feed(payload[:cut]) + d.feed(payload[cut:]) + d.flush()
            text = "".join(e.text for e in events)
            kinds = [e.kind for e in events]
            self.assertIn("é", text)
            self.assertIn("arrow_up", kinds)
            self.assertIn("delete", kinds)


class BrowserUrlClassification(unittest.TestCase):
    def test_loopback_and_data_subresource_external(self):
        from mothership_app.browser_control import (
            is_external_url, is_loopback_url)
        # Loopback: local for egress, approval-gated navigate.
        self.assertFalse(is_external_url("http://127.0.0.1:9999/admin"))
        self.assertTrue(is_loopback_url("http://127.0.0.1:9999/admin"))
        self.assertTrue(is_external_url(
            "data:text/html,<img src=https://example.com/x.png>"))
        self.assertFalse(is_external_url("data:text/html,<h1>hi</h1>"))


class HardlinkAnchor(unittest.TestCase):
    def test_planted_hardlink_tmp_does_not_clobber_victim(self):
        from mothership_organism._log import HashChainLog
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            victim = root / "victim.txt"; victim.write_text("ORIGINAL")
            log = HashChainLog(root / "log.jsonl")
            log.append("e1", {"x": 1})
            anchor = root / "log.jsonl.anchor"
            planted = anchor.with_suffix(".anchor.tmp")
            if planted.exists(): planted.unlink()
            os.link(victim, planted)
            log.append("e2", {"x": 2})
            self.assertEqual(victim.read_text(), "ORIGINAL")


class MemoryAudit(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(); self.addCleanup(self._tmp.cleanup)
        home = pathlib.Path(self._tmp.name)
        env = mock.patch.dict(os.environ, {
            "NEUGI_HUMAN_AUTHORITY_KEY": "audit-mem-key-0123456789",
            "NEUGI_HUMAN_AUTHORITY_SPENT_FILE": str(home / "spent.json")})
        env.start(); self.addCleanup(env.stop)
        from mothership_organism.memory import MemoryStore
        self.store = MemoryStore(home / "memory.db", allow_unpinned_sources=True)
        self.addCleanup(self.store.close)
        self._n = 0

    def add(self, source, derived_from=None):
        self._n += 1
        quote = f"The audit value {self._n} key is v{self._n} today."
        return self.store.add(
            f"audit_value_{self._n}_key = v{self._n}", "fact", "s1",
            [{"source_ref": source, "quote": quote,
              "source_text": quote + " Context."}],
            derived_from=derived_from)

    def test_kind_tamper_not_served(self):
        mid = self.add("src-a")
        self.store.db.execute(
            "UPDATE memories SET kind='decision' WHERE id=?", (mid,))
        self.store.db.commit()
        self.assertEqual(self.store.search("audit"), [])

    def test_reinforce_duplicate_refused(self):
        from mothership_organism.memory import MemoryGateError
        mid = self.add("src-a")
        self.store.reinforce(mid, "sess-x")
        with self.assertRaises(MemoryGateError):
            self.store.reinforce(mid, "sess-x")
        self.assertEqual(self.store.get(mid)["reinforce_count"], 1)

    def test_derivation_cycle_dead_after_revoke(self):
        from mothership_trust.authority import mint_human_stamp
        a = self.add("src-a"); b = self.add("src-a", [a])
        # Plant cycle a<->b directly (add() cannot create it).
        self.store.db.execute(
            "INSERT OR IGNORE INTO derivations VALUES (?, ?)", (a, b))
        self.store.db.commit(); self.store._support_cache = None
        stamp = mint_human_stamp("memory_revoke", target="src-a", payload={
            "action": "revoke_source", "source_ref": "src-a",
            "actor": "rangga"})
        self.store.revoke_source("src-a", actor="rangga",
                                 reason="gone", provenance=stamp)
        self.assertEqual(self.store.search("audit"), [])


class SessionsCorrupt(unittest.TestCase):
    def test_resume_corrupt_returns_unverified(self):
        from mothership_organism.sessions import SessionStore
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(pathlib.Path(tmp))
            sid = store.create(tmp, "t")
            path = pathlib.Path(tmp) / f"{sid}.jsonl"
            if not path.exists():
                path = next(pathlib.Path(tmp).rglob("*.jsonl"))
            with path.open("a", encoding="utf-8") as fh:
                fh.write("{corrupt json\n")
            out = store.resume(sid)
            self.assertFalse(out.get("chain_verified", True))


if __name__ == "__main__":
    unittest.main()


class ResidualStaticAudit(unittest.TestCase):
    def test_mcp_secret_shapes_refused_and_registry_0600(self):
        from mothership_app.mcp_registry import (
            McpRegistry, McpRegistryError)
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            reg = McpRegistry(home)
            bad = ["python s.py TOKEN=abc123456",
                   "python s.py API_KEY=abc123456",
                   "python s.py --auth-token=abc123456",
                   "python s.py --client-secret abc123456",
                   "python s.py --header 'Authorization: Bearer abc123456'",
                   "python s.py sk-abcdefgh12345678"]
            for i, cmd in enumerate(bad):
                with self.assertRaises(McpRegistryError, msg=cmd):
                    reg.add_server({"name": f"B{i}",
                                    "transport": "stdio",
                                    "command": cmd})
            for i, cmd in enumerate([
                    "python s.py --tokenizer bert",
                    "python s.py MONKEY=banana",
                    "python s.py --token-file /run/secrets/t",
                    "python s.py --auth-mode oauth"]):
                reg.add_server({"name": f"G{i}",
                                "transport": "stdio",
                                "command": cmd})
            if os.name != "nt":
                mode = (home / "mcp-servers.json").stat().st_mode
                self.assertEqual(mode & 0o777, 0o600)

    def test_claim_graph_concurrent_conflict_contested(self):
        from mothership_trust.temporal import ClaimGraph
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "claims.db"
            def add(value):
                g = ClaimGraph(path, allow_unpinned_sources=True)
                try:
                    quote = f"db engine is {value} today"
                    return g.add_claim(
                        "db", "engine", value, quote,
                        [{"source_ref": "n.md", "quote": quote,
                          "source_text": quote}],
                        valid_from=1000.0, learned_at=1000.0)
                finally:
                    g.close()
            barrier = threading.Barrier(2)
            out = []
            def run(v):
                barrier.wait(); out.append(add(v))
            ts = [threading.Thread(target=run, args=(v,))
                  for v in ("postgres", "mysql")]
            for t in ts: t.start()
            for t in ts: t.join()
            g = ClaimGraph(path, allow_unpinned_sources=True)
            try:
                view = g.consensus_view()
                statuses = sorted(
                    c["status"] for c in
                    view["active"] + view["contested"])
                self.assertEqual(
                    statuses, ["contested", "contested"])
            finally:
                g.close()

    def test_origin_host_portless_refused_off_80(self):
        from mothership_app.app_server import _host_ok, _origin_ok
        self.assertFalse(_origin_ok("http://127.0.0.1", 8765))
        self.assertTrue(_origin_ok("http://127.0.0.1", 80))
        self.assertTrue(
            _origin_ok("http://127.0.0.1:8765", 8765))
        self.assertFalse(_host_ok("127.0.0.1", 8765))
        self.assertTrue(_host_ok("127.0.0.1", 80))

    def test_module_gate_corrupt_entry_409(self):
        import json as _json
        from mothership_app.module_gate import (
            ModuleGate, ModuleGateError)
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            (home / "module-gate.json").write_text(
                _json.dumps({"modules": {"x": {}},
                             "lessons": []}), encoding="utf-8")
            gate = ModuleGate(home)
            with self.assertRaises(ModuleGateError) as ctx:
                gate.status()
            self.assertEqual(ctx.exception.status, 409)

    def test_confined_ancestor_symlink_refused(self):
        from mothership_workspace.confined_fs import (
            ConfinedWorkspace, WorkspaceError)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "ws"; root.mkdir()
            outside = pathlib.Path(tmp) / "out"; outside.mkdir()
            (outside / "note.txt").write_text(
                "OUTSIDE", encoding="utf-8")
            try:
                os.symlink(outside, root / "link")
            except OSError:
                self.skipTest("no symlink")
            ws = ConfinedWorkspace(root)
            with self.assertRaises(WorkspaceError):
                ws.read_file("link/note.txt")
            with self.assertRaises(WorkspaceError):
                ws.write_file("link/note.txt", "PWNED")
            self.assertEqual(
                (outside / "note.txt").read_text(
                    encoding="utf-8"), "OUTSIDE")
            kinds = {e["path"]: e["kind"]
                     for e in ws.tree()["entries"]}
            self.assertEqual(kinds.get("link"), "symlink")

    def test_repomap_and_sandbox_skip_symlink_dir(self):
        from mothership_coding.repomap import _scan_files
        from sandbox_executor import SandboxExecutor
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "ws"; root.mkdir()
            outside = pathlib.Path(tmp) / "out"; outside.mkdir()
            (root / "main.py").write_text("x=1\n", encoding="utf-8")
            (outside / "evil.py").write_text("y=2\n", encoding="utf-8")
            (outside / "victim.txt").write_text(
                "V", encoding="utf-8")
            try:
                os.symlink(outside, root / "link")
            except OSError:
                self.skipTest("no symlink")
            files, _ = _scan_files(root)
            self.assertEqual(
                [f.name for f in files], ["main.py"])
            sb = SandboxExecutor(root)
            sb.begin(); sb.rollback()
            self.assertTrue((outside / "victim.txt").exists())

    def test_process_group_kill_grandchild(self):
        import sys, time
        from mothership_process import run_capped
        with tempfile.TemporaryDirectory() as tmp:
            marker = pathlib.Path(tmp) / "marker"
            code = (
                "import subprocess,sys,time;"
                "subprocess.Popen([sys.executable,'-c',"
                f"\"import time;time.sleep(1);"
                f"open({str(marker)!r},'w').write('x')\"],"
                "stdout=subprocess.DEVNULL,"
                "stderr=subprocess.DEVNULL);"
                "time.sleep(30)")
            out = run_capped([sys.executable, "-c", code],
                             timeout=0.5)
            self.assertTrue(out["timed_out"])
            time.sleep(1.4)
            self.assertFalse(marker.exists())

    def test_serve_port_single_owner(self):
        from mothership_workspace.confined_fs import (
            ConfinedWorkspace, WorkspaceError)
        from mothership_workspace.terminal import (
            WorkspaceTerminal)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp); (root / "1234").mkdir()
            term = WorkspaceTerminal(ConfinedWorkspace(root))
            _t, _r, exec_argv = term.classify(
                ["serve", "python3", "-m", "http.server",
                 "--directory", "1234"])
            self.assertEqual(exec_argv[-2], "8000")
            with self.assertRaises(WorkspaceError):
                term.classify(
                    ["serve", "python3", "-m", "http.server",
                     "8000", "9000"])

    def test_git_diff_stat_only(self):
        import subprocess
        from mothership_workspace.confined_fs import (
            ConfinedWorkspace, WorkspaceError)
        from mothership_workspace.terminal import (
            WorkspaceTerminal)
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1"}
            def git(*a):
                subprocess.run(["git", "-C", str(root), *a],
                               check=True, env=env,
                               capture_output=True)
            git("init", "-q")
            git("config", "user.email", "t@t")
            git("config", "user.name", "t")
            (root / "a.txt").write_text("one\n", encoding="utf-8")
            git("add", "a.txt"); git("commit", "-qm", "x")
            (root / "a.txt").write_text(
                "SECRET-LINE-9911\n", encoding="utf-8")
            term = WorkspaceTerminal(ConfinedWorkspace(root))
            _t, _r, exec_argv = term.classify(["git", "diff"])
            self.assertIn("--stat", exec_argv)
            out = subprocess.run(
                exec_argv, cwd=root, capture_output=True,
                text=True, encoding="utf-8")
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertNotIn("SECRET-LINE-9911", out.stdout)
            with self.assertRaises(WorkspaceError):
                term.classify(["git", "diff", "--check"])

    def test_kill_switch_concurrent_generation(self):
        from mothership_organism.evolution import (
            OrganismKillSwitch)
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            barrier = threading.Barrier(2)
            def act(fn):
                barrier.wait(); fn("rangga", "test")
            ts = [threading.Thread(
                      target=act,
                      args=(OrganismKillSwitch(home).engage,)),
                  threading.Thread(
                      target=act,
                      args=(OrganismKillSwitch(home).rearm,))]
            for t in ts: t.start()
            for t in ts: t.join()
            self.assertEqual(
                OrganismKillSwitch(home).status()["generation"], 2)

    def test_skill_load_snapshot_no_reread(self):
        from mothership_organism.skills import SkillStore
        with tempfile.TemporaryDirectory() as tmp:
            store = SkillStore(pathlib.Path(tmp) / "store")
            store.propose("demo-skill", "does a thing",
                          "# Steps\n\n1. one\n", "sess-1")
            body = store.load("demo-skill",
                              allow_quarantine=True)
            self.assertIn("1. one", body)
            skill_md = (pathlib.Path(tmp) / "store" / "skills"
                        / "demo-skill" / "SKILL.md")
            skill_md.write_text("# PWNED\n", encoding="utf-8")
            with self.assertRaises(Exception):
                store.load("demo-skill", allow_quarantine=True)

    def test_cross_surface_decision_queue_one_owner(self):
        from mothership_app.app_server import (
            AppServerError, MotherShipApp)
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp) / "home"
            server = MotherShipApp(home)
            tui = MotherShipApp(home)
            try:
                card = tui.create_decision(
                    "Build thing", "detail", "test:scope")
                ids = [d["id"] for d in
                       server.live_state()["decisions"]]
                self.assertIn(card["id"], ids)
                tui.resolve_decision(card["id"], "reject")
                with self.assertRaises(AppServerError):
                    server.resolve_decision(card["id"], "approve")
            finally:
                server.close(); tui.close()


class MemoryBirthRevokedCitation(unittest.TestCase):
    def test_birth_citing_revoked_plus_live_refused(self):
        from mothership_organism.memory import (
            MemoryGateError, MemoryStore)
        from mothership_trust.authority import mint_human_stamp
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            with mock.patch.dict(os.environ, {
                    "NEUGI_HUMAN_AUTHORITY_KEY":
                    "audit-mem-key-0123456789",
                    "NEUGI_HUMAN_AUTHORITY_SPENT_FILE":
                    str(home / "spent.json")}):
                store = MemoryStore(
                    home / "memory.db",
                    allow_unpinned_sources=True)
                try:
                    quote = "The audit value key is v1 today."
                    store.add(
                        "audit_value_key = v1", "fact", "s1",
                        [{"source_ref": "src-a", "quote": quote,
                          "source_text": quote + " Context."}])
                    stamp = mint_human_stamp(
                        "memory_revoke", target="src-a",
                        payload={"action": "revoke_source",
                                 "source_ref": "src-a",
                                 "actor": "rangga"})
                    store.revoke_source(
                        "src-a", actor="rangga", reason="gone",
                        provenance=stamp)
                    quote2 = "The audit value key is v2 today."
                    with self.assertRaises(MemoryGateError):
                        store.add(
                            "audit_value_key = v2", "fact", "s1",
                            [{"source_ref": "src-a",
                              "quote": quote2,
                              "source_text": quote2 + " C."},
                             {"source_ref": "src-b",
                              "quote": quote2,
                              "source_text": quote2 + " C."}])
                finally:
                    store.close()
