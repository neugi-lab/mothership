"""Lane E: memory revocation propagation, local code graph,
private local SearXNG search (all PARTIAL, experimental OFF).

Revocation cases are Graphiti-style invalidation: chains,
diamonds, partial sources, multi-source claims, recall after
revoke, and the hash-chained Proof audit trail.
"""
import json
import os
import pathlib
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _stamp(scope, target, payload):
    from mothership_trust.authority import mint_human_stamp
    return mint_human_stamp(scope, target=target, payload=payload)


class RevocationBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        home = pathlib.Path(self._tmp.name)
        env = mock.patch.dict(os.environ, {
            "NEUGI_HUMAN_AUTHORITY_KEY":
                "lane-e-test-key-0123456789",
            "NEUGI_HUMAN_AUTHORITY_SPENT_FILE":
                str(home / "spent.json")})
        env.start()
        self.addCleanup(env.stop)
        from mothership_organism.memory import MemoryStore
        self.store = MemoryStore(
            home / "memory.db", allow_unpinned_sources=True)
        self.addCleanup(self.store.close)
        self._n = 0

    def add(self, source, derived_from=None, sources=None):
        self._n += 1
        key = f"value_{self._n}_key"
        val = f"v{self._n}"
        quote = f"The value {self._n} key is {val} today."
        refs = sources or [source]
        citations = [{
            "source_ref": ref, "quote": quote,
            "source_text": quote + " Supporting context follows."}
            for ref in refs]
        return self.store.add(
            f"{key} = {val}", "fact", "session-1", citations,
            derived_from=derived_from)

    def revoke_source(self, ref, reason="source withdrawn"):
        return self.store.revoke_source(
            ref, actor="rangga", reason=reason,
            provenance=_stamp("memory_revoke", ref, {
                "action": "revoke_source", "source_ref": ref,
                "actor": "rangga"}))

    def revoke_memory(self, memory_id):
        return self.store.revoke_memory(
            memory_id, actor="rangga", reason="direct",
            provenance=_stamp("memory_revoke", memory_id, {
                "action": "revoke_memory",
                "memory_id": memory_id, "actor": "rangga"}))

    def status(self, memory_id):
        return self.store.get(memory_id)["status"]


class RevocationPropagation(RevocationBase):
    def test_01_single_source_revoke(self):
        a = self.add("src-a")
        out = self.revoke_source("src-a")
        self.assertEqual(out["revoked"], [a])
        self.assertEqual(self.status(a), "revoked")

    def test_02_chain_transitive(self):
        a = self.add("src-a")
        b = self.add("src-a", [a])
        c = self.add("src-a", [b])
        out = self.revoke_source("src-a")
        self.assertEqual(set(out["revoked"]), {a, b, c})

    def test_03_diamond(self):
        a = self.add("src-a")
        b = self.add("src-a", [a])
        c = self.add("src-a", [a])
        d = self.add("src-a", [b, c])
        out = self.revoke_source("src-a")
        self.assertEqual(set(out["revoked"]), {a, b, c, d})

    def test_04_partial_source_child_degraded_not_revoked(self):
        a = self.add("src-a")
        b = self.add("src-b", [a])  # own live citation
        out = self.revoke_source("src-a")
        self.assertEqual(out["revoked"], [a])
        self.assertIn(b, out["degraded"])
        view = self.store.get(b)
        self.assertEqual(view["status"], "active")
        self.assertTrue(view["degraded"])
        self.assertEqual(view["support"], {"dead": 1, "total": 2})

    def test_05_multi_source_claim_partial_then_full(self):
        a = self.add(None, sources=["src-a", "src-b"])
        out = self.revoke_source("src-a")
        self.assertEqual(out["revoked"], [])
        self.assertTrue(self.store.get(a)["degraded"])
        out = self.revoke_source("src-b")
        self.assertEqual(out["revoked"], [a])

    def test_06_recall_after_revoke_serves_nothing_revoked(self):
        a = self.add("src-a")
        self.assertTrue(self.store.search("value"))
        self.revoke_source("src-a")
        self.assertEqual(self.store.search("value"), [])
        # Audit v0.10.21 #3: revoke purges the FTS index,
        # so even the audit search view serves nothing;
        # the tombstone row itself stays revoked.
        audit_view = self.store.search(
            "value", include_revoked=True)
        self.assertEqual(audit_view, [])
        self.assertEqual(self.store.get(a)["status"],
                         "revoked")

    def test_07_degraded_still_recalled_but_flagged(self):
        a = self.add(None, sources=["src-a", "src-b"])
        self.revoke_source("src-a")
        hits = self.store.search("value")
        self.assertEqual(len(hits), 1)
        self.assertTrue(hits[0]["degraded"])

    def test_08_audit_trail_proof_events(self):
        a = self.add("src-a")
        b = self.add("src-b", [a])
        self.revoke_source("src-a", reason="retracted paper")
        events = [(e["event"], e["detail"])
                  for e in self.store.log.entries()]
        kinds = [k for k, _ in events]
        self.assertIn("source_revoked", kinds)
        self.assertIn("memory_revoked", kinds)
        self.assertIn("memories_degraded", kinds)
        revoked = [d for k, d in events
                   if k == "memory_revoked"][0]
        self.assertEqual(revoked["cause"], "source_revoked:src-a")
        self.assertEqual(revoked["reason"], "retracted paper")
        self.assertTrue(self.store.audit()["ok"])
        self.assertEqual(
            self.store.get(a)["revocation"]["cause"],
            "source_revoked:src-a")
        self.assertEqual(self.store.revoked_sources()[0]
                         ["source_ref"], "src-a")

    def test_09_revoke_requires_human_stamp(self):
        from mothership_organism.memory import MemoryGateError
        self.add("src-a")
        with self.assertRaises(MemoryGateError):
            self.store.revoke_source("src-a", actor="rangga")
        with self.assertRaises(MemoryGateError):
            self.store.revoke_source(
                "src-a", actor="rangga", provenance="human")

    def test_10_revoke_idempotent(self):
        a = self.add("src-a")
        self.revoke_source("src-a")
        out = self.revoke_source("src-a")
        self.assertTrue(out["already_revoked"])
        self.assertEqual(out["revoked"], [])
        self.assertTrue(self.store.audit()["ok"])

    def test_11_born_revoked_refused(self):
        from mothership_organism.memory import MemoryGateError
        self.add("src-a")
        self.revoke_source("src-a")
        with self.assertRaises(MemoryGateError):
            self.add("src-a")

    def test_12_derive_from_revoked_refused(self):
        from mothership_organism.memory import MemoryGateError
        a = self.add("src-a")
        self.revoke_source("src-a")
        with self.assertRaises(MemoryGateError):
            self.add("src-b", [a])

    def test_13_derive_from_missing_refused(self):
        from mothership_organism.memory import MemoryGateError
        with self.assertRaises(MemoryGateError):
            self.add("src-a", ["mem_missing"])

    def test_14_direct_revoke_memory_propagates(self):
        a = self.add("src-a")
        b = self.add("src-a", [a])
        out = self.revoke_memory(a)
        # b still stands on its own live citation: degraded,
        # not revoked, until that source is revoked too.
        self.assertEqual(out["revoked"], [a])
        self.assertIn(b, out["degraded"])
        out = self.revoke_source("src-a")
        self.assertEqual(out["revoked"], [b])
        self.assertTrue(self.store.audit()["ok"])

    def test_15_direct_revoke_idempotent_and_stamp(self):
        from mothership_organism.memory import MemoryGateError
        a = self.add("src-a")
        with self.assertRaises(MemoryGateError):
            self.store.revoke_memory(a, actor="rangga")
        self.revoke_memory(a)
        out = self.revoke_memory(a)
        self.assertTrue(out["already_revoked"])

    def test_16_unrelated_source_untouched(self):
        a = self.add("src-a")
        b = self.add("src-b")
        self.revoke_source("src-a")
        self.assertEqual(self.status(b), "active")
        self.assertFalse(self.store.get(b)["degraded"])

    def test_17_revoked_cannot_reinforce_or_supersede(self):
        from mothership_organism.memory import MemoryGateError
        a = self.add("src-a")
        self.revoke_source("src-a")
        with self.assertRaises(MemoryGateError):
            self.store.reinforce(a, "session-2")

    def test_18_planted_revoked_status_detected(self):
        a = self.add("src-a")
        self.store.db.execute(
            "UPDATE memories SET status='revoked' WHERE id=?",
            (a,))
        self.store.db.commit()
        audit = self.store.audit()
        self.assertFalse(audit["ok"])
        self.assertTrue(any("without a" in p
                            for p in audit["problems"]))

    def test_19_status_edited_back_detected(self):
        a = self.add("src-a")
        self.revoke_source("src-a")
        self.store.db.execute(
            "UPDATE memories SET status='active' WHERE id=?",
            (a,))
        self.store.db.commit()
        self.store._support_cache = None
        audit = self.store.audit()
        self.assertFalse(audit["ok"])
        self.assertTrue(any("every support is" in p
                            for p in audit["problems"]))

    def test_20_planted_derivation_not_served(self):
        a = self.add("src-a")
        b = self.add("src-b")
        self.store.db.execute(
            "INSERT INTO derivations VALUES (?,?)", (b, a))
        self.store.db.commit()
        self.store._support_cache = None
        self.assertFalse(self.store.get(b)["audit_verified"])
        self.assertNotIn(b, [m["id"]
                             for m in self.store.list()])

    def test_21_delete_parent_propagates(self):
        a = self.add("src-a")
        b = self.add("src-a", [a])
        # b also cites src-a; delete a then revoke src-a is not
        # needed: b keeps its own citation, so it degrades.
        self.store.delete(a, actor="rangga", provenance=_stamp(
            "memory_delete", a,
            {"memory_id": a, "actor": "rangga"}))
        view = self.store.get(b)
        self.assertEqual(view["status"], "active")
        self.assertTrue(view["degraded"])
        self.assertTrue(self.store.audit()["ok"])

    def test_22_export_lists_revoked_sources(self):
        self.add("src-a")
        self.revoke_source("src-a")
        exported = self.store.export()
        self.assertEqual(
            [r["source_ref"]
             for r in exported["revoked_sources"]], ["src-a"])
        self.assertEqual(exported["audit"]["counts"]["revoked"], 1)

    def test_23_wide_fanout(self):
        a = self.add("src-a")
        children = [self.add("src-a", [a]) for _ in range(8)]
        out = self.revoke_source("src-a")
        self.assertEqual(set(out["revoked"]),
                         {a, *children})

    def test_24_two_parents_one_dead_degraded(self):
        a = self.add("src-a")
        b = self.add("src-b")
        c = self.add("src-c", [a, b])
        self.revoke_source("src-a")
        view = self.store.get(c)
        self.assertEqual(view["status"], "active")
        self.assertTrue(view["degraded"])
        self.revoke_source("src-b")
        self.revoke_source("src-c")
        self.assertEqual(self.status(c), "revoked")


class CodeGraph(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = pathlib.Path(self._tmp.name)
        (self.root / "alpha.py").write_text(
            "def helper_value():\n    return 41\n\n"
            "def compute_total():\n    return helper_value() + 1\n")
        (self.root / "beta.py").write_text(
            "from alpha import compute_total\n\n"
            "def run_report():\n    return compute_total()\n")
        (self.root / "notes.js").write_text(
            "function renderPanel() { return 1; }\n")

    def test_census_symbols_calls_imports(self):
        from mothership_coding.repomap import census_code_graph
        graph = census_code_graph(self.root)
        names = {s["name"] for s in graph["symbols"]}
        self.assertTrue(
            {"helper_value", "compute_total", "run_report",
             "renderPanel"} <= names)
        calls = [e for e in graph["edges"]
                 if e["kind"] == "calls"
                 and e["callee"] == "compute_total"]
        self.assertTrue(calls)
        self.assertEqual(calls[0]["confidence"], "ast-verified")
        imports = [e for e in graph["edges"]
                   if e["kind"] == "imports"
                   and e["dst"] == "alpha.py"]
        self.assertTrue(imports)
        self.assertIn("scip", graph)

    def test_explore_citations_and_budget(self):
        from mothership_coding.repomap import explore_code_graph
        out = explore_code_graph(
            self.root, "compute_total", token_budget=512)
        self.assertIn("alpha.py:", out["text"])
        for line in out["text"].splitlines():
            self.assertRegex(line, r"^[^:]+:\d+: ")
        self.assertLessEqual(out["estimated_tokens"], 512 + 40)
        self.assertTrue(out["staleness"]["fresh"])

    def test_staleness_detected_by_hash(self):
        from mothership_coding.repomap import (
            census_code_graph, explore_code_graph,
            sync_code_graph)
        graph = census_code_graph(self.root)
        (self.root / "alpha.py").write_text(
            "def helper_value():\n    return 42\n")
        sync = sync_code_graph(self.root, graph)
        self.assertFalse(sync["fresh"])
        self.assertEqual(sync["changed"], ["alpha.py"])
        out = explore_code_graph(
            self.root, "helper_value", graph=graph)
        self.assertFalse(out["staleness"]["fresh"])

    def test_measure_saving_on_real_fixture(self):
        from mothership_coding.repomap import (
            measure_code_graph_saving)
        out = measure_code_graph_saving(
            ROOT / "mothership_organism",
            "MemoryStore revoke search")
        self.assertGreater(out["whole_estimated_tokens"],
                           out["subgraph_estimated_tokens"])
        self.assertEqual(out["tool_calls_after"], 1)
        self.assertGreater(out["tool_calls_before"], 1)

    def test_explore_rejects_bad_input(self):
        from mothership_coding._common import CodingError
        from mothership_coding.repomap import explore_code_graph
        with self.assertRaises(CodingError):
            explore_code_graph(self.root, "")
        with self.assertRaises(CodingError):
            explore_code_graph(self.root, "x", depth=9)


class _SearxngFixture(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/search"):
            body = json.dumps({"results": [
                {"title": "Example result",
                 "url": "https://example.com/page",
                 "content": "A cited snippet."},
                {"title": "Private result",
                 "url": "http://127.0.0.1:9/secret",
                 "content": "must be filtered"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, *args):
        pass


class SearxngLocal(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), _SearxngFixture)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def test_loopback_fixture_search(self):
        from web_research import WebResearch
        out = WebResearch(searxng_local_url=self.url
                          ).search_searxng_local("mothership")
        self.assertEqual(len(out["results"]), 1)
        self.assertEqual(out["results"][0]["provider"],
                         "searxng_local")
        self.assertTrue(out["results"][0]["untrusted"])

    def test_non_loopback_refused(self):
        from web_research import WebResearch, WebResearchError
        for url in ("http://192.168.1.10:8080",
                    "https://searx.example.com",
                    "http://2130706433:8080",
                    "http://{u}:{w}{at}127.0.0.1:8080".format(u="user", w="word", at=chr(64))):
            with self.assertRaises(WebResearchError, msg=url):
                WebResearch(searxng_local_url=url
                            ).search_searxng_local("query text")

    def test_unconfigured_refused_honestly(self):
        from web_research import WebResearch, WebResearchError
        with self.assertRaises(WebResearchError):
            WebResearch().search_searxng_local("query text")

    def test_unreachable_loopback_honest_error(self):
        from web_research import WebResearch, WebResearchError
        with self.assertRaises(WebResearchError):
            WebResearch(
                searxng_local_url="http://127.0.0.1:1",
                timeout=2).search_searxng_local("query text")

    def test_settings_born_off_and_loopback_validated(self):
        from mothership_gateway.settings import (
            SETTINGS_SCHEMA, SettingsError, SettingsStore)
        self.assertFalse(
            SETTINGS_SCHEMA["experimental_searxng_local"]
            ["default"])
        self.assertFalse(
            SETTINGS_SCHEMA["experimental_code_graph"]["default"])
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            with mock.patch.dict(os.environ, {
                    "NEUGI_HUMAN_AUTHORITY_KEY":
                        "lane-e-test-key-0123456789",
                    "NEUGI_HUMAN_AUTHORITY_SPENT_FILE":
                        str(home / "spent.json")}):
                store = SettingsStore(home)
                with self.assertRaises(SettingsError):
                    store.set(
                        "searxng_local_url",
                        "http://192.168.1.10:8080",
                        provenance=_stamp(
                            "settings", "searxng_local_url", {
                                "key": "searxng_local_url",
                                "value":
                                    "http://192.168.1.10:8080"}))


class McpOneDoor(unittest.TestCase):
    def _tool_names(self, server):
        names = []
        # McpServer keeps a tool registry; list via protocol
        # handler shape used by the registry probe.
        result = server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/list",
            "params": {}})
        tools = (result.get("result") or {}).get("tools") or []
        return [t["name"] for t in tools]

    def test_tools_born_absent(self):
        from mothership_mcp.evidence import build_evidence_server
        names = self._tool_names(build_evidence_server())
        self.assertNotIn("mothership_code_explore", names)
        self.assertNotIn("mothership_local_search", names)

    def test_tools_registered_when_configured(self):
        from mothership_mcp.evidence import build_evidence_server
        with tempfile.TemporaryDirectory() as tmp:
            pathlib.Path(tmp, "a.py").write_text(
                "def alpha_fn():\n    return 1\n")
            server = build_evidence_server(
                code_graph_root=tmp,
                searxng_local_url="http://127.0.0.1:8080")
            names = self._tool_names(server)
            self.assertIn("mothership_code_explore", names)
            self.assertIn("mothership_local_search", names)
            result = server.handle({
                "jsonrpc": "2.0", "id": 2,
                "method": "tools/call",
                "params": {"name": "mothership_code_explore",
                           "arguments": {"query": "alpha_fn"}}})
            text = json.dumps(result)
            self.assertIn("a.py:1", text)


if __name__ == "__main__":
    unittest.main()
