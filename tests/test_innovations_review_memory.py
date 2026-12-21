"""Innovation backend tests: memory provenance, one-door
review in Proof, plan annotation (all experimental, born OFF
except review which only aggregates existing data)."""
import gc
import json
import pathlib
import sqlite3
import tempfile
import threading
import unittest
import urllib.request

from mothership_app import chat_transport
from mothership_app.app_server import (
    AppServerError, MotherShipApp, make_server)
from mothership_gateway.settings import SettingsError

ROOT = pathlib.Path(__file__).resolve().parent.parent


class MemoryProvenanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = chat_transport.MemoryFTS(
            pathlib.Path(self.tmp.name) / "mem.sqlite3")

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_disabled_shape_unchanged(self):
        saved = self.store.remember("jadwal rapat senin pagi")
        self.assertNotIn("version", saved)
        self.assertNotIn("relation", saved)
        hits = self.store.recall("jadwal rapat")
        self.assertEqual(len(hits), 1)
        self.assertIsNone(hits[0]["version"])
        self.assertIsNone(hits[0]["relation"])
        explained = self.store.explain(saved["id"])
        self.assertFalse(explained["provenance_recorded"])
        self.assertEqual(explained["source"], "user")

    def test_enabled_provenance_and_supersede_chain(self):
        first = self.store.remember(
            "jadwal rapat senin pagi", source="chat",
            provenance_enabled=True)
        self.assertEqual(first["version"], 1)
        self.assertIsNotNone(first["valid_from"])
        second = self.store.supersede(
            first["id"], "jadwal rapat selasa pagi",
            provenance_enabled=True)
        self.assertEqual(second["version"], 2)
        self.assertEqual(second["relation"], "supersedes")
        self.assertEqual(second["related_id"], first["id"])
        hits = self.store.recall("jadwal rapat")
        self.assertEqual([h["id"] for h in hits],
                         [second["id"]])
        self.assertEqual(hits[0]["version"], 2)
        explained = self.store.explain(second["id"])
        self.assertTrue(explained["provenance_recorded"])
        self.assertEqual(
            [c["id"] for c in explained["chain"]],
            [first["id"], second["id"]])
        old = self.store.explain(first["id"])
        self.assertEqual(old["status"], "superseded")
        self.assertIsNotNone(old["valid_until"])
        self.assertEqual(
            [c["id"] for c in old["chain"]],
            [first["id"], second["id"]])

    def test_invalid_provenance_refused_only_when_enabled(self):
        with self.assertRaises(chat_transport.ChatError):
            self.store.remember(
                "fakta penting sekali", provenance_enabled=True,
                version=0)
        with self.assertRaises(chat_transport.ChatError):
            self.store.remember(
                "fakta penting sekali", provenance_enabled=True,
                valid_from=200.0, valid_until=100.0)
        # Disabled: provenance params are ignored, not stored.
        saved = self.store.remember(
            "fakta penting sekali", version=0)
        self.assertNotIn("version", saved)
        self.assertIsNone(self.store.explain("mem_missing"))
        self.assertIsNone(self.store.explain(""))

    def test_legacy_db_migrates(self):
        path = pathlib.Path(self.tmp.name) / "legacy.sqlite3"
        conn = sqlite3.connect(str(path))
        conn.execute(
            "CREATE TABLE memories (id TEXT PRIMARY KEY, "
            "scope TEXT NOT NULL, text TEXT NOT NULL, "
            "source TEXT NOT NULL, status TEXT NOT NULL "
            "DEFAULT 'current', superseded_by TEXT, "
            "learned_at REAL NOT NULL)")
        conn.execute(
            "INSERT INTO memories VALUES ('mem_old', "
            "'personal', 'fakta lama', 'user', 'current', "
            "NULL, 1.0)")
        conn.commit()
        conn.close()
        store = chat_transport.MemoryFTS(path)
        try:
            explained = store.explain("mem_old")
            self.assertFalse(explained["provenance_recorded"])
            saved = store.remember(
                "fakta baru tercatat", provenance_enabled=True)
            self.assertEqual(saved["version"], 1)
        finally:
            store.close()


class AppInnovationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = MotherShipApp(self.tmp.name)

    def tearDown(self):
        # Windows: sqlite handle must close before rmtree.
        try:
            self.app.close()
        except Exception:
            pass
        self.tmp.cleanup()

    def test_experimental_defaults_off_and_status(self):
        self.assertFalse(self.app.settings.get(
            "experimental_memory_provenance"))
        self.assertFalse(self.app.settings.get(
            "experimental_plan_annotation"))
        features = self.app.experimental_status()["features"]
        for name in ("memory_provenance", "plan_annotation"):
            self.assertIn(name, features)
            self.assertFalse(features[name]["opt_in"])
            self.assertFalse(features[name]["effective"])
            self.assertFalse(features[name]["default"])

    def test_remember_memory_flag_and_explain(self):
        off = self.app.remember_memory(
            {"text": "jadwal rapat senin"})
        self.assertNotIn("version", off["memory"])
        self.app.set_setting(
            "experimental_memory_provenance", True)
        on = self.app.remember_memory(
            {"text": "jadwal rapat selasa", "source": "chat"})
        self.assertEqual(on["memory"]["version"], 1)
        self.assertEqual(on["memory"]["source"], "chat")
        explained = self.app.explain_memory(on["memory"]["id"])
        self.assertTrue(
            explained["memory"]["provenance_recorded"])
        with self.assertRaises(SettingsError):
            self.app.explain_memory("mem_nope")

    def test_plan_annotation_lifecycle(self):
        # Off: plan is not stored on the card.
        plain = self.app.create_decision(
            "Plain", "detail", "build:plan",
            plan="step one\nstep two")
        self.assertNotIn("plan", plain)
        with self.assertRaises(SettingsError):
            self.app.annotate_decision(
                plain["id"], [{"line": 1, "comment": "x"}])
        self.app.set_setting(
            "experimental_plan_annotation", True)
        card = self.app.create_decision(
            "Run plan", "detail", "build:plan",
            plan=["step one", "step two"])
        self.assertEqual(card["plan"]["lines"],
                         ["step one", "step two"])
        self.assertEqual(card["plan"]["version"], 1)
        frozen = card["plan"]["hash"]
        feedback = self.app.annotate_decision(
            card["id"], [{"line": 2, "comment": "too risky"}])
        self.assertEqual(feedback["plan_hash"], frozen)
        self.assertEqual(feedback["plan_version"], 2)
        self.assertNotEqual(feedback["plan_version_hash"],
                            frozen)
        self.assertEqual(feedback["annotations"][0]["text"],
                         "step two")
        with self.assertRaises(SettingsError):
            self.app.annotate_decision(
                card["id"], [{"line": 9, "comment": "x"}])
        resolved = self.app.resolve_decision(
            card["id"], "approve")
        self.assertEqual(
            resolved["approved_annotation_hash"],
            feedback["annotation_hash"])
        self.assertEqual(
            resolved["approved_plan_version_hash"],
            feedback["plan_version_hash"])
        with self.assertRaises(AppServerError):
            self.app.annotate_decision(
                card["id"], [{"line": 1, "comment": "late"}])

    def test_review_aggregates_existing_data(self):
        pending = self.app.create_decision(
            "Run tests", "python -m unittest",
            "workspace:terminal")
        done = self.app.create_decision(
            "Send note", "detail", "send:note")
        self.app.resolve_decision(done["id"], "reject")
        self.app.discuss_state = lambda: {"tasks": [{
            "id": "task_1", "label": "research topic",
            "topic": "research", "status": "done",
            "stage": "handoff", "created_at": 1,
            "result": "answer text", "error": None,
            "handoff_id": "hand_1", "progress": 100}]}
        review = self.app.review_state()
        self.assertEqual(review["pending_count"], 1)
        self.assertIsNone(review["workspace_diff"])
        self.assertTrue(review["workspace_diff_reason"])
        by_id = {item["id"]: item for item in review["items"]}
        self.assertEqual(
            by_id[pending["id"]]["intent"], "workspace")
        self.assertEqual(
            by_id[pending["id"]]["commands"],
            ["python -m unittest"])
        self.assertEqual(by_id[done["id"]]["status"],
                         "rejected")
        self.assertEqual(by_id["task_1"]["kind"],
                         "discuss_task")
        self.assertEqual(by_id["task_1"]["test_evidence"],
                         "answer text")
        self.assertEqual(
            review["groups"]["workspace"], [pending["id"]])
        for item in review["items"]:
            self.assertEqual(len(item["snapshot_hash"]), 64)
        again = self.app.review_state()
        self.assertEqual(
            [i["snapshot_hash"] for i in review["items"]],
            [i["snapshot_hash"] for i in again["items"]])

    def test_http_routes(self):
        self.app.set_setting(
            "experimental_memory_provenance", True)
        self.app.set_setting(
            "experimental_plan_annotation", True)
        saved = self.app.remember_memory(
            {"text": "jadwal rapat rabu"})["memory"]
        card = self.app.create_decision(
            "Run plan", "detail", "build:plan",
            plan="step one\nstep two")
        server = make_server(self.app, port=0)
        port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        try:
            def call(method, path, body=None):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{path}",
                    method=method,
                    data=(json.dumps(body).encode()
                          if body is not None else None),
                    headers={
                        "X-Neugi-Token": self.app.token,
                        "Content-Type": "application/json"})
                with urllib.request.urlopen(
                        req, timeout=5) as resp:
                    return json.loads(resp.read())
            review = call("GET", "/api/review")
            self.assertEqual(review["pending_count"], 1)
            explained = call(
                "GET",
                f"/api/memory/explain?id={saved['id']}")
            self.assertEqual(
                explained["memory"]["id"], saved["id"])
            explained2 = call(
                "POST", "/api/memory/explain",
                {"id": saved["id"]})
            self.assertTrue(
                explained2["memory"]["provenance_recorded"])
            feedback = call(
                "POST", "/api/decisions/annotate",
                {"id": card["id"], "annotations": [
                    {"line": 1, "comment": "ok"}]})
            self.assertEqual(feedback["plan_version"], 2)
        finally:
            server.shutdown()
            server.server_close()

    def test_ui_sections_present(self):
        html = (ROOT / "ui" / "app.html").read_text(
            encoding="utf-8")
        js = (ROOT / "ui" / "mothership-app.js").read_text(
            encoding="utf-8")
        proof = html.split('id="view-proof"', 1)[1]
        self.assertIn('id="review-strip"', proof)
        self.assertLess(proof.index('id="review-strip"'),
                        proof.index('id="proof-frame"'))
        self.assertIn('id="memory-provenance"', html)
        for needle in ("/api/review", "/api/memory/explain",
                       "/api/decisions/annotate",
                       "data-plan-line", "data-review-approve",
                       "experimental_memory_provenance",
                       "experimental_plan_annotation"):
            self.assertIn(needle, js)


class SqliteHandleHygieneTest(unittest.TestCase):
    """WinError 32 (reaudit v0.10.14): chat-memory handle
    still open at teardown/interpreter exit blocked
    deleting the app home on Windows."""

    def test_close_idempotent_and_context_manager(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "mem.sqlite3"
            with chat_transport.MemoryFTS(path) as store:
                store.remember("fakta hygiene")
            store.close()  # second close: no error
            with self.assertRaises(sqlite3.ProgrammingError):
                store._conn.execute("SELECT 1")

    def test_dropped_store_closes_handle(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = chat_transport.MemoryFTS(
                pathlib.Path(tmp) / "mem.sqlite3")
            conn = store._conn
            del store
            gc.collect()
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def test_dropped_app_closes_chat_memory(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = MotherShipApp(pathlib.Path(tmp) / "home")
            conn = app.chat_memory._conn
            del app
            gc.collect()
            with self.assertRaises(sqlite3.ProgrammingError):
                conn.execute("SELECT 1")

    def test_failed_init_closes_handle(self):
        # A corrupt db file fails schema init after connect;
        # the half-built store must not leak the handle
        # (on Windows the file would stay undeletable).
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "mem.sqlite3"
            path.write_bytes(b"not a sqlite database" * 64)
            with self.assertRaises(sqlite3.DatabaseError):
                chat_transport.MemoryFTS(path)
            path.unlink()  # deletable: no leaked handle
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
