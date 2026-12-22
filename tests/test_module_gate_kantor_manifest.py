"""Lane D regression: the REAL Kantor Lokal manifest must pass
the module gate (F-01, E2E 22 Dec 2026).

The embedded manifest below is a byte-identical copy of
kantor-lokal/mothership-module.json as of 22 Dec 2026, pinned
by sha256. The old hand-made v0.3.0 fixture had no
approvals.request, so the validator ban on every approvals
segment shipped unnoticed and the real v0.5.0 manifest was
refused at preview. If Kantor Lokal changes its manifest,
update this copy + pin in the same change and re-check the
gate verdict; when the original file is present next to this
workspace the test also asserts the copy still matches it.
"""
import hashlib
import json
import pathlib
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from mothership_app.app_server import _frame_src, _page_csp
from mothership_app.module_gate import (
    ModuleGate, ModuleGateError, permission_hash,
    validate_manifest)

ROOT = pathlib.Path(__file__).resolve().parent.parent
KANTOR_MANIFEST_SHA256 = "a939f7828e2db8bcabb5caff635fd98eb2320b2818ceb5ae2355cff7faeac1a1"
KANTOR_MANIFEST_TEXT = '{\n  "schema_version": 2,\n  "name": "kantor-lokal",\n  "label": "Kantor Lokal (small office)",\n  "kind": "custom-app",\n  "version": "0.5.0",\n  "description": "Invoices, stock, customers, documents and tax for small offices worldwide. Local data. MotherShip gate 24/7: human UI/panel, agent REST/MCP, destructive/backup/restore/settings human-only. EN/ID, any currency/locale/tax label.",\n  "panel": {\n    "url": "http://127.0.0.1:8791/",\n    "embed_url": "http://127.0.0.1:8791/panel",\n    "health": "http://127.0.0.1:8791/api/health",\n    "capabilities": "http://127.0.0.1:8791/api/capabilities"\n  },\n  "api_base": "http://127.0.0.1:8791/api",\n  "auth": {\n    "human": "Bearer token data/human-token or UI login cookie",\n    "agent": "Bearer token data/agent-token, held by the MotherShip gate only",\n    "actor_header": "X-Actor is only a name; role comes from the token, cannot spoof"\n  },\n  "mcp": {\n    "command": "python3",\n    "args": [\n      "app.py",\n      "--mcp"\n    ],\n    "transport": "stdio",\n    "tools": 19,\n    "agent_cannot": [\n      "approve",\n      "backup",\n      "restore",\n      "settings"\n    ]\n  },\n  "permissions": {\n    "read": [\n      "dashboard",\n      "aging",\n      "audit_summary",\n      "customers",\n      "products",\n      "invoices",\n      "documents",\n      "capabilities",\n      "approvals"\n    ],\n    "agent_write": [\n      "customers.create/update",\n      "products.create/update",\n      "stock.adjust",\n      "invoices.create/update/mark_paid",\n      "documents.create/update",\n      "approvals.request",\n      "payments.record"\n    ],\n    "human_only": [\n      "approvals.decide",\n      "settings.update",\n      "backup",\n      "restore"\n    ],\n    "destructive": "approval-required: delete customer/product/document, cancel/delete invoice"\n  },\n  "lifecycle": {\n    "init": "python3 app.py --init",\n    "start": "python3 app.py --port 8791",\n    "health": "GET /api/health",\n    "stop": "SIGTERM/SIGINT",\n    "restart_safe": true\n  },\n  "data": "SQLite data/kantor.db + data/dokumen/, backup zip with SHA-256 manifest, no cloud/telemetry",\n  "status": "PARTIAL v0.5.0 global release package prepared locally, not published, licence not yet chosen; MotherShip module gate registry+consent+learning ledger installed MotherShip-side, panel embed ready, panel E2E validation in MotherShip workspace pending. MCP 20 tools verified; consent hash re-verify on install."\n}\n'
KANTOR = json.loads(KANTOR_MANIFEST_TEXT)


class KantorManifestGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.gate = ModuleGate(pathlib.Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def test_fixture_is_byte_identical_to_real_manifest(self):
        self.assertEqual(
            hashlib.sha256(
                KANTOR_MANIFEST_TEXT.encode()).hexdigest(),
            KANTOR_MANIFEST_SHA256)
        original = (pathlib.Path.home() / "workspace"
                    / "kantor-lokal" / "mothership-module.json")
        if original.exists():
            self.assertEqual(
                original.read_bytes(),
                KANTOR_MANIFEST_TEXT.encode(),
                "Kantor manifest changed; refresh this "
                "byte-identical copy and its sha256 pin")

    def test_real_manifest_preview_and_install(self):
        preview = self.gate.preview(KANTOR)
        self.assertIn("approvals.request",
                      preview["manifest"]["permissions"]
                      ["agent_write"])
        self.assertIn("probe", preview)
        status = self.gate.install(
            KANTOR, preview["permission_hash"], by="Rangga")
        self.assertEqual(status["modules"][0]["name"],
                         "kantor-lokal")
        self.assertIn("probe", status)
        self.assertEqual(self.gate.panel_origins(),
                         ["http://127.0.0.1:8791"])

    def test_approvals_request_only_exact(self):
        validate_manifest(KANTOR)  # approvals.request + read
        for bad in ("approvals.decide", "approvals.approve",
                    "approvals.reject", "approvals",
                    "approval.request",
                    "approvals.request.delete",
                    "approvals.request/create",
                    "approvals.request_decide", "backup",
                    "restore.now", "settings.update",
                    "customers.delete", "invoices.cancel"):
            manifest = json.loads(KANTOR_MANIFEST_TEXT)
            manifest["permissions"]["agent_write"].append(bad)
            with self.assertRaises(ModuleGateError, msg=bad):
                validate_manifest(manifest)

    def test_panel_origins_empty_before_install(self):
        self.assertEqual(self.gate.panel_origins(), [])

    def test_frame_src_exact_loopback_only(self):
        self.assertEqual(_frame_src(()), "frame-src 'self'")
        self.assertEqual(
            _frame_src(["http://127.0.0.1:8791",
                        "https://evil.example", "*",
                        "http://127.0.0.1:*",
                        "http://192.168.1.5:8791"]),
            "frame-src 'self' http://127.0.0.1:8791")
        raw = (ROOT / "ui/app.html").read_bytes()
        policy = _page_csp(raw, ("http://127.0.0.1:8791",))
        self.assertIn(
            "frame-src 'self' http://127.0.0.1:8791", policy)
        self.assertNotIn("frame-src *", policy)
        plain = _page_csp(raw)
        self.assertIn("frame-src 'self';", plain + ";")
        self.assertNotIn("8791", plain)

    def test_capabilities_drift_undeclared_agent_write_refused(self):
        caps = {
            "app": "kantor-lokal", "version": KANTOR["version"],
            "permissions": {
                "agent_read": KANTOR["permissions"]["read"],
                "agent_write": KANTOR["permissions"]
                ["agent_write"] + ["invoices.duplicate_draft"],
                "human_only": KANTOR["permissions"]
                ["human_only"]}}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/api/health":
                    body = {"ok": True, "app": "kantor-lokal",
                            "version": KANTOR["version"]}
                else:
                    body = caps
                raw = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type",
                                 "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        server = HTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        try:
            manifest = json.loads(
                KANTOR_MANIFEST_TEXT.replace(
                    "8791", str(port)))
            preview = self.gate.preview(manifest)
            self.assertEqual(
                preview["probe"]["capabilities"]["drift"]
                ["agent_write_undeclared"],
                ["invoices.duplicate_draft"])
            with self.assertRaises(ModuleGateError) as ctx:
                self.gate.install(
                    manifest, permission_hash(manifest),
                    by="Rangga")
            self.assertEqual(ctx.exception.status, 409)
            self.assertEqual(self.gate.status()["modules"], [])
            # Matching capabilities install cleanly.
            caps["permissions"]["agent_write"] = \
                KANTOR["permissions"]["agent_write"]
            status = self.gate.install(
                manifest, permission_hash(manifest), by="Rangga")
            self.assertTrue(status["probe"]["health"]["ok"])
            self.assertEqual(
                status["probe"]["capabilities"]["drift"]
                ["agent_write_undeclared"], [])
        finally:
            server.shutdown()
            server.server_close()

    def test_ui_embed_and_consent_contract(self):
        js = (ROOT / "ui/mothership-app.js").read_text(
            encoding="utf-8")
        html = (ROOT / "ui/app.html").read_text(encoding="utf-8")
        self.assertIn("module-panel-frame", js)
        self.assertIn(
            'sandbox="allow-scripts allow-forms '
            'allow-same-origin allow-downloads"', js)
        self.assertNotIn("allow-top-navigation", js)
        self.assertNotIn("allow-popups", js)
        self.assertIn('target="_blank"', js)  # fallback link
        for element_id in ("module-manifest-input",
                           "module-install-by",
                           "module-preview-btn",
                           "module-install-btn",
                           "module-consent"):
            self.assertIn(element_id, js)
        self.assertIn("/api/modules/preview", js)
        self.assertIn("/api/modules/install", js)
        # Static shell stays frame-src 'self'; the server
        # widens it per installed module at serve time only.
        self.assertIn("frame-src 'self'", html)
        self.assertNotIn("frame-src *", html)
        self.assertIn('id="module-install"', html)


if __name__ == "__main__":
    unittest.main()
