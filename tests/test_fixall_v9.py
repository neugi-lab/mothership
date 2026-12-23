"""Brutal reaudit v8.1 regressions (fix-all v9).

Covers the three measured defects: approval card invisible in
UI/badge with no decision.created event, tab_open losing the
created tab id, and CLI memory revoke not reaching chat memory.
"""
import json
import pathlib
import sqlite3
import os
import subprocess
import threading
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from mothership_app import browser_control as bc
from mothership_app.app_server import MotherShipApp
from mothership_app.browser_control import (
    BrowserController, BrowserError)
from mothership_app.chat_transport import MemoryFTS
from mothership_app.memory_owner import UnifiedMemoryRevoker
from mothership_organism.memory import MemoryGateError, MemoryStore
from mothership_trust.authority import mint_human_stamp


def stamp(action, target, actor="auditor"):
    payload = {"action": action, "actor": actor}
    if action == "revoke_memory":
        payload["memory_id"] = target
    else:
        payload["source_ref"] = target
    return mint_human_stamp(
        "memory_revoke", target=target, actor=actor,
        payload=payload)


class ApprovalReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = MotherShipApp(
            pathlib.Path(self.tmp.name) / "home")

    def tearDown(self):
        self.app.close()
        self.tmp.cleanup()

    def test_api_card_emits_decision_created_and_state(self):
        card = self.app.create_decision(
            "Open https://www.iana.org/ in the browser",
            "external navigation", "browser:external",
            binding="v9-test-binding")
        self.assertEqual(card["status"], "pending")
        events = self.app.events_since(0)["events"]
        created = [e for e in events
                   if e["kind"] == "decision.created"]
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["decision_id"], card["id"])
        self.assertIn(card["id"], created[0]["summary"])
        state = self.app.live_state()
        self.assertEqual(state["pending_count"], 1)
        self.assertEqual(
            [d["id"] for d in state["decisions"]],
            [card["id"]])
        self.assertEqual(
            self.app.review_state()["pending_count"], 1)

    def test_state_newest_pending_first_and_count(self):
        ids = []
        for i in range(3):
            ids.append(self.app.create_decision(
                f"Action {i}", "detail", f"scope:{i}")["id"])
        state = self.app.live_state()
        self.assertEqual(state["pending_count"], 3)
        self.assertEqual(
            [d["id"] for d in state["decisions"]],
            list(reversed(ids)))

    def test_ui_reconciles_every_poll_from_state(self):
        js = (ROOT / "ui" / "mothership-app.js").read_text(
            encoding="utf-8")
        poll = js[js.index("async function pollLive()"):]
        poll = poll[:poll.index("function startLivePolling()")]
        self.assertIn("await refreshLiveState();", poll)
        self.assertIn("await refreshProofBadge()", poll)
        self.assertNotIn("pollCount%5===0)await refreshApprovals",
                         poll)
        self.assertIn("data.pending_count", js)
        self.assertIn("renderedCards===list.length", js)


class FakeCDP:
    def __init__(self, fail_navigate=False):
        self.url = "about:blank"
        self.title = ""
        self._dead = None
        self.on_event = None
        self.fail_navigate = fail_navigate
        self._slots = []

    def call(self, method, params=None, timeout=5):
        params = params or {}
        if method == "Page.navigate":
            if self.fail_navigate:
                raise BrowserError("navigation timed out", 504)
            self.url = params.get("url", self.url)
            for slot in self._slots:
                slot[1].append({"method": slot[2]})
                slot[0].set()
            return {"frameId": "f1"}
        if method == "Runtime.evaluate":
            return {"result": {"value": {
                "url": self.url, "title": self.title,
                "ready": "complete"}}}
        if method == "Page.getNavigationHistory":
            return {"currentIndex": 0, "entries": [
                {"id": 1, "url": self.url}]}
        return {}

    def expect_event(self, method):
        slot = [threading.Event(), [], method]
        self._slots.append(slot)
        return slot

    def discard_event(self, slot):
        if slot in self._slots:
            self._slots.remove(slot)

    def event_fired(self, slot):
        return bool(slot and slot[1])

    def close(self):
        self._dead = OSError("closed")


class TabOpenTests(unittest.TestCase):
    def controller(self, fail_navigate=False):
        tmp = tempfile.mkdtemp(prefix="ms-v9-tab-")
        controller = BrowserController(tmp)
        first = FakeCDP()
        first.url = "http://127.0.0.1:9/a"
        controller._cdp = first
        controller._target_id = "target-1"
        controller._url = first.url
        controller._base = "http://127.0.0.1:9999"
        controller._provider = "cdp-launched"
        seq = {"n": 1}

        def http_json(url, method="GET", timeout=3.0):
            seq["n"] += 1
            return {
                "id": f"target-{seq['n']}",
                "webSocketDebuggerUrl":
                    f"ws://127.0.0.1/target-{seq['n']}",
            }

        def cdp(ws_url, on_event=None):
            page = FakeCDP(fail_navigate=fail_navigate)
            page.on_event = on_event
            return page

        patcher = mock.patch.multiple(
            bc, _http_json=http_json, _CDP=cdp)
        patcher.start()
        self.addCleanup(patcher.stop)
        return controller

    def test_tab_open_blank_and_url_include_tab_id(self):
        controller = self.controller()
        blank = controller.open_tab(source="agent")
        self.assertEqual(blank["tab_id"], "t2")
        self.assertEqual(blank["tab"]["tab_id"], "t2")
        self.assertEqual(blank["active_tab_id"], "t2")
        with_url = controller.open_tab(
            url="http://127.0.0.1:9/b", source="agent",
            activate=False)
        self.assertEqual(with_url["tab_id"], "t3")
        self.assertEqual(with_url["tab"]["tab_id"], "t3")
        self.assertEqual(with_url["active_tab_id"], "t2")

    def test_failed_first_navigation_error_carries_tab_id(self):
        controller = self.controller(fail_navigate=True)
        with self.assertRaises(BrowserError) as ctx:
            controller.open_tab(
                url="http://127.0.0.1:9/slow", source="agent")
        self.assertEqual(ctx.exception.details["tab_id"], "t2")
        self.assertEqual(
            ctx.exception.details["tab"]["tab_id"], "t2")
        self.assertIn(
            "t2",
            [t["tab_id"]
             for t in controller.status()["tabs"]])


class MemoryRevokeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.tmp.name) / "home"
        self.home.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def test_cli_revoke_reaches_chat_memory_and_fts(self):
        chat = MemoryFTS(self.home / "chat-memory.sqlite3")
        saved = chat.remember(
            "auditor zebra memory must disappear",
            source="audit-source")
        memory_id = saved["id"]
        self.assertTrue(chat.recall("zebra"))
        chat.close()

        proc = subprocess.run(
            [sys.executable, str(ROOT / "neugi_cli.py"),
             "memory", "revoke", memory_id,
             "--by", "auditor"],
            cwd=ROOT,
            env={**os.environ,
                 "NEUGI_MOTHERSHIP_HOME": str(self.home)}, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertIn(memory_id, result["revoked"])
        self.assertIn("chat", result["stores"])

        chat = MemoryFTS(self.home / "chat-memory.sqlite3")
        try:
            self.assertEqual(chat.recall("zebra"), [])
            self.assertEqual(
                chat.explain(memory_id)["status"], "revoked")
            db = sqlite3.connect(
                self.home / "chat-memory.sqlite3")
            try:
                fts = db.execute(
                    "SELECT COUNT(*) FROM memories_fts f "
                    "JOIN memories m ON m.rowid=f.rowid "
                    "WHERE m.id=?", (memory_id,)).fetchone()[0]
            finally:
                db.close()
            self.assertEqual(fts, 0)
        finally:
            chat.close()

    def test_api_revoke_reaches_chat_and_requires_actor(self):
        app = MotherShipApp(self.home)
        try:
            saved = app.remember_memory({
                "text": "api walnut memory",
                "source": "audit-source"})["memory"]
            with self.assertRaises(Exception):
                app.revoke_memory({"id": saved["id"]})
            result = app.revoke_memory({
                "id": saved["id"], "by": "auditor",
                "reason": "reaudit"})
            self.assertTrue(result["revoked"])
            self.assertEqual(app.chat_memory.recall("walnut"), [])
            events = app.events_since(0)["events"]
            self.assertIn(
                "memory.revoked", [e["kind"] for e in events])
        finally:
            app.close()

    def test_unified_owner_both_stores_and_source(self):
        chat = MemoryFTS(self.home / "chat-memory.sqlite3")
        chat_saved = chat.remember(
            "shared source chat memory",
            source="shared-source")
        organism = MemoryStore(self.home / "memory.db")
        # Organism add is proof-gated; insert through its own
        # schema only to prove cross-store source propagation
        # in this regression fixture.
        with organism.db:
            organism.db.execute(
                "INSERT INTO memories(id, claim, kind, status, "
                "session_id, created_at) VALUES(?,?,?,?,?,?)",
                ("mem_organism_v9", "shared source organism",
                 "fact", "active", "test", 1))
            organism.db.execute(
                "INSERT INTO citations(memory_id, source_ref, "
                "quote, quote_sha256, source_sha256) "
                "VALUES(?,?,?,?,?)",
                ("mem_organism_v9", "shared-source",
                 "shared source organism", "x", "y"))
            organism.db.execute(
                "INSERT INTO memory_fts(memory_id, claim, quote) "
                "VALUES(?,?,?)",
                ("mem_organism_v9", "shared source organism",
                 "shared source organism"))
        organism.close()
        chat.close()

        with UnifiedMemoryRevoker(self.home) as revoker:
            result = revoker.revoke_source(
                "shared-source", actor="auditor",
                provenance=stamp(
                    "revoke_source", "shared-source"))
        self.assertIn(chat_saved["id"], result["revoked"])
        self.assertIn("mem_organism_v9", result["revoked"])
        self.assertEqual(
            set(result["stores"]), {"chat", "organism"})

    def test_unknown_and_unstamped_revoke_fail(self):
        chat = MemoryFTS(self.home / "chat-memory.sqlite3")
        saved = chat.remember("stamp gate memory")
        chat.close()
        with UnifiedMemoryRevoker(self.home) as revoker:
            with self.assertRaises(MemoryGateError):
                revoker.revoke_memory(
                    saved["id"], actor="auditor",
                    provenance=None)
            with self.assertRaises(MemoryGateError):
                revoker.revoke_memory(
                    "mem_missing", actor="auditor",
                    provenance=stamp(
                        "revoke_memory", "mem_missing"))


if __name__ == "__main__":
    unittest.main()
