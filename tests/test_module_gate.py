"""Module gate: consent-pinned custom-app registry + learning."""
import json
import pathlib
import tempfile
import unittest

from mothership_app.module_gate import (
    ModuleGate, ModuleGateError, permission_hash, validate_manifest)

KANTOR = {
    "schema_version": 2, "name": "kantor-lokal",
    "label": "Kantor Lokal (office/UMKM)", "kind": "custom-app",
    "version": "0.3.0",
    "panel": {"url": "http://127.0.0.1:8791/",
              "embed_url": "http://127.0.0.1:8791/panel",
              "health": "http://127.0.0.1:8791/api/health",
              "capabilities": "http://127.0.0.1:8791/api/capabilities"},
    "api_base": "http://127.0.0.1:8791/api",
    "permissions": {
        "read": ["dashboard", "invoices"],
        "agent_write": ["invoices.create", "stock.adjust"],
        "human_only": ["approvals.decide", "backup", "restore"],
        "destructive": "approval-required"},
    "mcp": {"transport": "stdio", "command": "python3",
            "args": ["app.py", "--mcp"], "tools": 18,
            "agent_cannot": ["approve", "backup", "restore",
                             "settings"]},
    "lifecycle": {"init": "python3 app.py --init",
                  "start": "python3 app.py --port 8791",
                  "health": "GET /api/health",
                  "stop": "SIGTERM"}}


class ModuleGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gate = ModuleGate(pathlib.Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def install(self):
        return self.gate.install(
            KANTOR, permission_hash(KANTOR), by="Rangga")

    def test_preview_consent_install_status(self):
        preview = self.gate.preview(KANTOR)
        self.assertIn("Human-only", preview["consent_text"])
        status = self.install()
        self.assertEqual(status["modules"][0]["name"], "kantor-lokal")
        self.assertEqual(
            status["modules"][0]["panel_embed_url"],
            "http://127.0.0.1:8791/panel")

    def test_consent_hash_mismatch_refused(self):
        with self.assertRaises(ModuleGateError):
            self.gate.install(KANTOR, "0" * 64, by="Rangga")

    def test_non_loopback_and_secret_and_agent_approve_refused(self):
        bad = json.loads(json.dumps(KANTOR))
        bad["panel"]["url"] = "http://192.168.1.5:8791/"
        with self.assertRaises(ModuleGateError):
            validate_manifest(bad)
        bad = json.loads(json.dumps(KANTOR))
        bad["description"] = "token sk-1234567890abcdefghij"
        with self.assertRaises(ModuleGateError):
            validate_manifest(bad)
        bad = json.loads(json.dumps(KANTOR))
        bad["permissions"]["agent_write"].append("approve.decide")
        with self.assertRaises(ModuleGateError):
            validate_manifest(bad)
        bad = json.loads(json.dumps(KANTOR))
        bad["mcp"]["agent_cannot"] = ["approve"]
        with self.assertRaises(ModuleGateError):
            validate_manifest(bad)

    def test_consent_binds_api_and_mcp_and_downgrade_refused(self):
        changed = json.loads(json.dumps(KANTOR))
        changed["api_base"] = "http://127.0.0.1:9999/api"
        with self.assertRaises(ModuleGateError):
            self.gate.install(
                changed, permission_hash(KANTOR), by="Rangga")
        bad = json.loads(json.dumps(KANTOR))
        bad["permissions"]["agent_write"].append("approvals.decide")
        with self.assertRaises(ModuleGateError):
            validate_manifest(bad)
        bad = json.loads(json.dumps(KANTOR))
        bad["permissions"]["agent_write"].append("customers.delete")
        with self.assertRaises(ModuleGateError):
            validate_manifest(bad)
        self.install()
        older = json.loads(json.dumps(KANTOR))
        older["version"] = "0.2.0"
        with self.assertRaises(ModuleGateError):
            self.gate.install(
                older, permission_hash(older), by="Rangga")

    def test_learning_candidate_needs_measured_success(self):
        self.install()
        out = self.gate.record_outcome(
            "kantor-lokal", "correction",
            lesson="Invoice jatuh tempo: ingatkan 3 hari sebelum")
        lesson_id = out["lesson_candidate"]["id"]
        with self.assertRaises(ModuleGateError):
            self.gate.promote_lesson(lesson_id, by="Rangga")
        for _ in range(3):
            self.gate.record_outcome("kantor-lokal", "success")
        promoted = self.gate.promote_lesson(lesson_id, by="Rangga")
        self.assertEqual(promoted["status"], "promoted")
        self.assertEqual(len(self.gate.active_lessons()), 1)
        self.gate.revoke_lesson(lesson_id, by="Rangga")
        self.assertEqual(self.gate.active_lessons(), [])
        self.assertEqual(self.gate.status()["lessons"], [])

    def test_drift_freezes_promotion(self):
        self.install()
        out = self.gate.record_outcome(
            "kantor-lokal", "correction", lesson="x")
        for _ in range(3):
            self.gate.record_outcome("kantor-lokal", "success")
        for _ in range(4):
            self.gate.record_outcome("kantor-lokal", "failure")
        with self.assertRaises(ModuleGateError):
            self.gate.promote_lesson(
                out["lesson_candidate"]["id"], by="Rangga")

    def test_health_probe_unreachable_is_honest(self):
        dead = json.loads(json.dumps(KANTOR).replace("8791", "8799"))
        self.gate.install(dead, permission_hash(dead), by="Rangga")
        result = self.gate.probe_health("kantor-lokal", timeout=0.5)
        self.assertFalse(result["ok"])


if __name__ == "__main__":
    unittest.main()
