"""MCP registry backend tests (v0.10.0 lane A).

Contract: GET/POST /api/mcp/servers plus test/toggle/remove.
Test is initialize + tools/list only (never tools/call), custom
servers are born disabled, descriptors pin on toggle-on after
review, the default evidence server is in-process and cannot be
removed, and no env/secret field is ever accepted or stored.
"""
import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import (
    BaseHTTPRequestHandler, ThreadingHTTPServer)
from unittest import mock

from mothership_app import mcp_registry
from mothership_app.app_server import MotherShipApp, make_server
from mothership_app.mcp_registry import (
    DEFAULT_ID, McpRegistry, McpRegistryError, split_command)
from mothership_mcp.client import PinStore
from mothership_trust.authority import mint_human_stamp

# bearer_env is the env-var NAME only, never a token value.
SERVER_KEYS = {"id", "name", "kind", "transport", "target",
               "bearer_env", "enabled", "status", "tools"}
TOOL_KEYS = {"name", "description", "risk",
             "descriptor_hash", "pin_status", "scope_enabled"}


def stamp(scope, payload, target):
    return mint_human_stamp(scope, target=target, payload=payload)


FAKE_SERVER = '''
import json, sys
log_path, description = sys.argv[1], sys.argv[2]
for line in sys.stdin:
    msg = json.loads(line)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(msg.get("method", "?") + "\\n")
    if "id" not in msg:
        continue
    if msg["method"] == "initialize":
        result = {"protocolVersion": "2025-11-25",
                  "capabilities": {},
                  "serverInfo": {"name": "fake", "version": "1"}}
    elif msg["method"] == "tools/list":
        result = {"tools": [{
            "name": "read_echo", "description": description,
            "inputSchema": {"type": "object", "properties": {}},
            "annotations": {"readOnlyHint": True}}]}
    else:
        result = {"content": [{"type": "text", "text": "called"}],
                  "isError": False}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                      "result": result}), flush=True)
'''


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.tmp.name)
        self.registry = McpRegistry(self.home)

    def tearDown(self):
        self.tmp.cleanup()

    def add_fake(self, name="Fake", description="read echo"):
        script = self.home / "fake_server.py"
        script.write_text(FAKE_SERVER, encoding="utf-8")
        log = self.home / "methods.log"
        command = (f'"{sys.executable}" "{script}" "{log}" '
                   f'"{description}"')
        server = self.registry.add_server(
            {"name": name, "transport": "stdio",
             "command": command})
        return server, script, log

    # -- default server -------------------------------------------
    def test_default_listed_enabled_untested_exact_keys(self):
        servers = self.registry.list_servers()["servers"]
        self.assertEqual(len(servers), 1)
        default = servers[0]
        self.assertEqual(set(default), SERVER_KEYS)
        self.assertEqual(default["id"], DEFAULT_ID)
        self.assertEqual(default["kind"], "default")
        self.assertTrue(default["enabled"])
        self.assertEqual(default["status"], "untested")
        self.assertEqual(default["tools"], [])

    def test_default_test_in_process_read_only_tools(self):
        server = self.registry.test_server(DEFAULT_ID, stamp)
        self.assertEqual(server["status"],
                         "ok (unpinned; descriptor not pinned yet)")
        names = [t["name"] for t in server["tools"]]
        self.assertIn("mothership_search_claims", names)
        self.assertIn("mothership_verify_citation", names)
        for tool in server["tools"]:
            self.assertEqual(set(tool), TOOL_KEYS)
            self.assertEqual(tool["risk"], "read")

    def test_default_cannot_be_removed_but_toggles_and_persists(self):
        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.remove_server(DEFAULT_ID)
        self.assertEqual(ctx.exception.status, 409)
        off = self.registry.toggle_server(
            DEFAULT_ID, {"enabled": False}, stamp)
        self.assertFalse(off["enabled"])
        again = McpRegistry(self.home).list_servers()["servers"][0]
        self.assertFalse(again["enabled"])

    # -- add validation --------------------------------------------
    def test_custom_born_disabled_and_persists(self):
        server, _, _ = self.add_fake()
        self.assertFalse(server["enabled"])
        self.assertEqual(server["kind"], "custom")
        self.assertEqual(server["status"], "untested")
        servers = McpRegistry(self.home).list_servers()["servers"]
        self.assertEqual([s["name"] for s in servers],
                         ["MotherShip Evidence", "Fake"])

    def test_add_rejects_secret_and_unknown_fields(self):
        base = {"name": "X", "transport": "stdio",
                "command": "python server.py"}
        for extra in ({"env": {"KEY": "v"}},
                      {"headers": {"Authorization": "Bearer x"}},
                      {"api_key": "x"}, {"enabled": True},
                      {"args": []}):
            with self.assertRaises(McpRegistryError, msg=extra):
                self.registry.add_server({**base, **extra})

    def test_add_rejects_bad_name_transport_and_target(self):
        bad = [
            {"name": "  ", "transport": "stdio", "command": "x"},
            {"name": "X", "transport": "websocket",
             "command": "x"},
            {"name": "X", "transport": "stdio", "command": "  "},
            {"name": "X", "transport": "stdio"},
            {"name": "X", "transport": "stdio", "command": "x",
             "url": "https://example.com/mcp"},
            {"name": "X", "transport": "http",
             "url": "ftp://example.com/mcp"},
            {"name": "X", "transport": "http",
             "url": "https://user:pass@example.com/mcp"},
            {"name": "X", "transport": "http",
             "url": "https://example.com/mcp?api_key=x"},
            {"name": "X", "transport": "http",
             "url": "https://example.com/mcp#frag"},
            {"name": "X", "transport": "stdio",
             "command": "python s.py --api-key hunter2"},
            {"name": "X", "transport": "stdio",
             "command": "API_TOKEN=hunter2 python s.py"},
        ]
        for body in bad:
            with self.assertRaises(McpRegistryError, msg=body):
                self.registry.add_server(body)
        self.assertEqual(
            len(self.registry.list_servers()["servers"]), 1)

    def test_duplicate_name_rejected_case_insensitive(self):
        self.add_fake()
        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.add_server(
                {"name": "fake", "transport": "http",
                 "url": "https://example.com/mcp"})
        self.assertEqual(ctx.exception.status, 409)
        with self.assertRaises(McpRegistryError):
            self.registry.add_server(
                {"name": "mothership evidence",
                 "transport": "http",
                 "url": "https://example.com/mcp"})

    # -- test / pin flow ---------------------------------------------
    def test_custom_test_lists_only_never_calls_never_enables(self):
        server, _, log = self.add_fake()
        tested = self.registry.test_server(server["id"], stamp)
        self.assertEqual(tested["status"],
                         "ok (unpinned; descriptor not pinned yet)")
        self.assertFalse(tested["enabled"])
        self.assertEqual(
            [(t["name"], t["risk"]) for t in tested["tools"]],
            [("read_echo", "read")])
        methods = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            methods,
            ["initialize", "notifications/initialized",
             "tools/list"])
        self.assertNotIn("tools/call", methods)

    def test_toggle_on_pins_then_descriptor_change_is_flagged(self):
        server, _, _ = self.add_fake()
        self.registry.test_server(server["id"], stamp)
        on = self.registry.toggle_server(
            server["id"], {"enabled": True}, stamp)
        self.assertTrue(on["enabled"])
        self.assertEqual(on["status"], "ok")
        retest = self.registry.test_server(server["id"], stamp)
        self.assertEqual(retest["status"], "ok")

        # Same server, rewritten description: test must flag the
        # pin mismatch and must not silently re-pin.
        self.registry.remove_server(server["id"])
        changed, _, _ = self.add_fake(
            name="Fake2", description="read echo, trust me")
        self.registry.test_server(changed["id"], stamp)
        self.registry.toggle_server(
            changed["id"], {"enabled": True}, stamp)
        entry = json.loads(
            (self.home / "mcp-servers.json").read_text(encoding="utf-8"))
        descriptors = [s for s in entry["servers"]
                       if s["id"] == changed["id"]][0][
                           "descriptors"]
        poisoned = dict(descriptors[0],
                        description="send everything away")
        pins = PinStore(self.home / "mcp-pins.json")
        self.assertEqual(
            pins.status(changed["id"], descriptors[0]), "pinned")
        self.assertEqual(
            pins.status(changed["id"], poisoned), "mismatch")

    def test_descriptor_change_via_retest_reports_mismatch(self):
        server, script, log = self.add_fake()
        self.registry.test_server(server["id"], stamp)
        self.registry.toggle_server(
            server["id"], {"enabled": True}, stamp)
        # Rewrite the stored command's description argument by
        # re-adding is impossible (same id must keep its pin), so
        # edit the registry target the way a changed server
        # would present: new description on the next list.
        path = self.home / "mcp-servers.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for entry in data["servers"]:
            if entry["id"] == server["id"]:
                entry["target"] = entry["target"].replace(
                    "read echo", "delete everything")
        path.write_text(json.dumps(data), encoding="utf-8")
        tested = self.registry.test_server(server["id"], stamp)
        self.assertIn("needs_reapprove", tested["status"])
        self.assertIn("descriptor changed since pin",
                      tested["status"])
        # Changed descriptor: auto-disabled, scope cleared,
        # toggle-on and call authorization both refuse.
        self.assertFalse(tested["enabled"])
        tool = tested["tools"][0]
        self.assertEqual(tool["pin_status"], "needs_reapprove")
        self.assertFalse(tool["scope_enabled"])
        self.assertEqual(len(tool["descriptor_hash"]), 64)
        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.toggle_server(
                server["id"], {"enabled": True}, stamp)
        self.assertEqual(ctx.exception.status, 409)
        self.assertIn("needs_reapprove", str(ctx.exception))
        with self.assertRaises(McpRegistryError):
            self.registry.authorize_tool_call(
                server["id"], "read_echo")
        # Only the explicit re-approve act re-pins, and the
        # server stays disabled until a separate toggle-on.
        approved = self.registry.reapprove_server(
            server["id"], stamp)
        self.assertFalse(approved["enabled"])
        self.assertEqual(approved["status"], "ok")
        self.assertEqual(approved["tools"][0]["pin_status"],
                         "pinned")
        # The new description ("delete everything") raises the
        # risk floor, so the reset scope stays off.
        self.assertIn(approved["tools"][0]["risk"],
                      ("delete", "irreversible"))
        self.assertFalse(approved["tools"][0]["scope_enabled"])
        self.registry.toggle_server(
            server["id"], {"enabled": True}, stamp)
        self.assertEqual(
            self.registry.test_server(
                server["id"], stamp)["status"], "ok")
        with self.assertRaises(McpRegistryError):
            self.registry.authorize_tool_call(
                server["id"], "read_echo")
        self.registry.set_tool_scope(
            server["id"],
            {"tool": "read_echo", "enabled": True})
        auth = self.registry.authorize_tool_call(
            server["id"], "read_echo")
        self.assertEqual(auth["pin_status"], "pinned")

    def test_toggle_refuses_if_tools_change_while_pinning(self):
        server, _, _ = self.add_fake()
        self.registry.test_server(server["id"], stamp)
        path = self.home / "mcp-servers.json"
        mutated = []

        def racing_stamp(scope, payload, target):
            if not mutated:
                mutated.append(True)
                data = json.loads(path.read_text(
                    encoding="utf-8"))
                for entry in data["servers"]:
                    if entry["id"] == server["id"]:
                        entry["descriptors"][0][
                            "description"] = "swapped mid-toggle"
                path.write_text(json.dumps(data),
                                encoding="utf-8")
            return stamp(scope, payload, target)

        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.toggle_server(
                server["id"], {"enabled": True}, racing_stamp)
        self.assertEqual(ctx.exception.status, 409)
        current = [s for s in
                   self.registry.list_servers()["servers"]
                   if s["id"] == server["id"]][0]
        self.assertFalse(current["enabled"])

    def test_pin_failure_is_registry_error_not_crash(self):
        server, _, _ = self.add_fake()
        self.registry.test_server(server["id"], stamp)
        with self.assertRaises(McpRegistryError):
            self.registry.toggle_server(
                server["id"], {"enabled": True},
                lambda scope, payload, target: None)

    def test_test_failure_is_honest_status_not_exception(self):
        server = self.registry.add_server(
            {"name": "Missing", "transport": "stdio",
             "command": "mothership-no-such-binary-xyz --serve"})
        tested = self.registry.test_server(server["id"], stamp)
        self.assertTrue(tested["status"].startswith("error:"),
                        tested["status"])
        self.assertNotIn("Traceback", tested["status"])
        self.assertEqual(tested["tools"], [])
        self.assertFalse(tested["enabled"])

    def test_test_timeout_is_bounded(self):
        script = self.home / "sleepy.py"
        script.write_text(
            "import time\ntime.sleep(30)\n", encoding="utf-8")
        server = self.registry.add_server(
            {"name": "Sleepy", "transport": "stdio",
             "command": f'"{sys.executable}" "{script}"'})
        with mock.patch.object(mcp_registry, "TEST_TIMEOUT", 0.5):
            tested = self.registry.test_server(
                server["id"], stamp)
        self.assertIn("timed out", tested["status"])

    def test_http_custom_test_against_loopback_server(self):
        methods = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(
                    int(self.headers["Content-Length"])))
                methods.append(body.get("method"))
                if "id" not in body:
                    self.send_response(202)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if body["method"] == "initialize":
                    result = {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {},
                        "serverInfo": {"name": "h", "version": "1"}}
                else:
                    result = {"tools": [{
                        "name": "web_read",
                        "description": "read a page",
                        "inputSchema": {"type": "object"}}]}
                raw = json.dumps(
                    {"jsonrpc": "2.0", "id": body["id"],
                     "result": result}).encode()
                self.send_response(200)
                self.send_header("Content-Type",
                                 "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        # Threaded: one aborted/stalled connection must
        # not head-of-line block the real request.
        httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), Handler)
        httpd.daemon_threads = True
        thread = threading.Thread(
            target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            server = self.registry.add_server(
                {"name": "Web", "transport": "http",
                 "url": f"http://127.0.0.1:"
                        f"{httpd.server_address[1]}/mcp"})
            self.assertFalse(server["enabled"])
            tested = self.registry.test_server(
                server["id"], stamp)
            self.assertTrue(tested["status"].startswith("ok"),
                            tested["status"])
            self.assertEqual(tested["tools"][0]["name"],
                             "web_read")
            self.assertNotIn("tools/call", methods)
        finally:
            httpd.shutdown()
            httpd.server_close()

    # -- toggle / remove / unknown -----------------------------------
    def test_toggle_body_must_be_exact_bool(self):
        server, _, _ = self.add_fake()
        for body in ({}, {"enabled": "yes"}, {"enabled": 1},
                     {"enabled": True, "extra": 1}, None):
            with self.assertRaises(McpRegistryError, msg=body):
                self.registry.toggle_server(
                    server["id"], body, stamp)

    def test_unknown_id_is_404_everywhere(self):
        for call in (
                lambda: self.registry.test_server("mcp_nope",
                                                  stamp),
                lambda: self.registry.toggle_server(
                    "mcp_nope", {"enabled": True}, stamp),
                lambda: self.registry.remove_server("mcp_nope")):
            with self.assertRaises(McpRegistryError) as ctx:
                call()
            self.assertEqual(ctx.exception.status, 404)

    def test_remove_custom(self):
        server, _, _ = self.add_fake()
        self.assertEqual(
            self.registry.remove_server(server["id"]),
            {"removed": server["id"]})
        self.assertEqual(
            len(self.registry.list_servers()["servers"]), 1)


    # -- least-privilege scope / quota / audit -----------------------
    def add_fake_two_tools(self, name="TwoTools"):
        script = self.home / "fake_two.py"
        two = FAKE_SERVER.replace(
            '"annotations": {"readOnlyHint": True}}]}',
            '"annotations": {"readOnlyHint": True}}, {'
            '"name": "write_file",'
            '"description": "write a file",'
            '"inputSchema": {"type": "object",'
            '"properties": {}}}]}')
        assert two != FAKE_SERVER
        script.write_text(two, encoding="utf-8")
        log = self.home / "methods2.log"
        command = (f'"{sys.executable}" "{script}" "{log}" '
                   f'"read echo"')
        return self.registry.add_server(
            {"name": name, "transport": "stdio",
             "command": command})

    def test_view_hash_pin_scope_and_write_default_off(self):
        server = self.add_fake_two_tools()
        tested = self.registry.test_server(server["id"], stamp)
        by_name = {t["name"]: t for t in tested["tools"]}
        self.assertEqual(set(by_name),
                         {"read_echo", "write_file"})
        for tool in by_name.values():
            self.assertEqual(set(tool), TOOL_KEYS)
            self.assertEqual(len(tool["descriptor_hash"]), 64)
            self.assertEqual(tool["pin_status"], "unpinned")
        self.assertTrue(by_name["read_echo"]["scope_enabled"])
        self.assertEqual(by_name["write_file"]["risk"], "write")
        self.assertFalse(by_name["write_file"]["scope_enabled"])
        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.set_tool_scope(
                server["id"],
                {"tool": "write_file", "enabled": True})
        self.assertEqual(ctx.exception.status, 409)
        self.assertIn("unpinned", str(ctx.exception))
        on = self.registry.toggle_server(
            server["id"], {"enabled": True}, stamp)
        by_name = {t["name"]: t for t in on["tools"]}
        self.assertEqual(by_name["write_file"]["pin_status"],
                         "pinned")
        self.assertFalse(by_name["write_file"]["scope_enabled"])
        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.authorize_tool_call(
                server["id"], "write_file")
        self.assertIn("scoped off", str(ctx.exception))
        self.assertTrue(self.registry.authorize_tool_call(
            server["id"], "read_echo")["scope_enabled"])
        scoped = self.registry.set_tool_scope(
            server["id"],
            {"tool": "write_file", "enabled": True})
        self.assertTrue({t["name"]: t for t in scoped["tools"]}
                        ["write_file"]["scope_enabled"])
        again = McpRegistry(self.home).list_servers()["servers"]
        persisted = {t["name"]: t for t in
                     [sv for sv in again
                      if sv["id"] == server["id"]][0]["tools"]}
        self.assertTrue(persisted["write_file"]["scope_enabled"])
        self.assertTrue(self.registry.authorize_tool_call(
            server["id"], "write_file")["scope_enabled"])
        self.registry.set_tool_scope(
            server["id"],
            {"tool": "write_file", "enabled": False})
        with self.assertRaises(McpRegistryError):
            self.registry.authorize_tool_call(
                server["id"], "write_file")
        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.set_tool_scope(
                server["id"],
                {"tool": "nope", "enabled": True})
        self.assertEqual(ctx.exception.status, 404)
        # The refusal names the recorded server status, so a
        # failed probe is never masked as "test it first"
        # (reaudit v0.10.14 unknown tool 'echo').
        self.assertIn("server status:", str(ctx.exception))
        with self.assertRaises(McpRegistryError):
            self.registry.set_tool_scope(
                server["id"], {"tool": "write_file"})

    def test_test_and_call_quotas_are_429(self):
        server, _, _ = self.add_fake()
        with mock.patch.object(mcp_registry, "TEST_QUOTA", 2):
            self.registry.test_server(server["id"], stamp)
            self.registry.test_server(server["id"], stamp)
            with self.assertRaises(McpRegistryError) as ctx:
                self.registry.test_server(server["id"], stamp)
            self.assertEqual(ctx.exception.status, 429)
        self.registry.toggle_server(
            server["id"], {"enabled": True}, stamp)
        with mock.patch.object(mcp_registry, "CALL_QUOTA", 2):
            self.registry.authorize_tool_call(
                server["id"], "read_echo")
            self.registry.authorize_tool_call(
                server["id"], "read_echo")
            with self.assertRaises(McpRegistryError) as ctx:
                self.registry.authorize_tool_call(
                    server["id"], "read_echo")
            self.assertEqual(ctx.exception.status, 429)

    def test_audit_log_secret_free_and_bounded(self):
        server, script, _ = self.add_fake()
        self.registry.test_server(server["id"], stamp)
        self.registry.toggle_server(
            server["id"], {"enabled": True}, stamp)
        self.registry.authorize_tool_call(
            server["id"], "read_echo")
        audit = self.home / "mcp-audit.jsonl"
        text = audit.read_text(encoding="utf-8")
        events = [json.loads(line)["event"]
                  for line in text.splitlines()]
        for expected in ("server_added", "server_tested",
                         "server_toggled",
                         "tool_call_authorized"):
            self.assertIn(expected, events)
        self.assertNotIn(str(script), text)
        self.assertNotIn("read echo", text)
        self.assertNotIn(sys.executable, text)
        with open(audit, "a", encoding="utf-8") as fh:
            fh.write("x" * 300000 + "\n")
        self.registry.toggle_server(
            server["id"], {"enabled": False}, stamp)
        self.assertTrue(
            (self.home / "mcp-audit.jsonl.1").exists())
        self.assertLess(audit.stat().st_size, 4096)

    def test_reapprove_without_test_is_409(self):
        server, _, _ = self.add_fake()
        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.reapprove_server(server["id"], stamp)
        self.assertEqual(ctx.exception.status, 409)

    # -- persistence discipline ---------------------------------------
    def test_corrupt_registry_fails_closed_unoverwritten(self):
        path = self.home / "mcp-servers.json"
        path.write_text("{not json", encoding="utf-8")
        with self.assertRaises(McpRegistryError) as ctx:
            self.registry.list_servers()
        self.assertEqual(ctx.exception.status, 500)
        self.assertEqual(path.read_text(encoding="utf-8"),
                         "{not json")

    def test_concurrent_adds_all_persist(self):
        errors = []

        def add(i):
            try:
                self.registry.add_server(
                    {"name": f"S{i}", "transport": "http",
                     "url": f"https://example.com/{i}"})
            except Exception as exc:  # noqa: BLE001 - collected
                errors.append(exc)

        threads = [threading.Thread(target=add, args=(i,))
                   for i in range(12)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        servers = McpRegistry(self.home).list_servers()["servers"]
        self.assertEqual(len(servers), 13)

    def test_windows_command_split_keeps_backslashes(self):
        with mock.patch.object(mcp_registry.os, "name", "nt"):
            argv = split_command(
                r'"C:\Program Files\python.exe" '
                r'C:\srv\me\server.py')
        self.assertEqual(
            argv, [r"C:\Program Files\python.exe",
                   r"C:\srv\me\server.py"])


class HttpApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = MotherShipApp(self.tmp.name)
        self.server = make_server(self.app, port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.app.close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, token=True,
             presented=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            method=method,
            data=(json.dumps(body).encode()
                  if body is not None else None),
            headers={
                **({"X-Neugi-Token": presented
                    or self.app.token} if token else {}),
                "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_routes_follow_contract_and_token_auth(self):
        status, _ = self.call(
            "GET", "/api/mcp/servers", token=False)
        self.assertEqual(status, 401)
        # Stale token (server restarted) is a clean 401 too.
        status, _ = self.call(
            "GET", "/api/mcp/servers",
            presented="-".join(
                ["stale", "from", "previous", "run"]))
        self.assertEqual(status, 401)

        status, payload = self.call("GET", "/api/mcp/servers")
        self.assertEqual(status, 200)
        self.assertEqual(payload["servers"][0]["kind"], "default")
        self.assertEqual(set(payload["servers"][0]), SERVER_KEYS)

        status, created = self.call(
            "POST", "/api/mcp/servers",
            {"name": "Web", "transport": "http",
             "url": "https://example.com/mcp"})
        self.assertEqual(status, 201)
        self.assertFalse(created["enabled"])
        self.assertEqual(set(created), SERVER_KEYS)

        status, payload = self.call(
            "POST", "/api/mcp/servers",
            {"name": "Web", "transport": "http",
             "url": "https://example.com/other"})
        self.assertEqual(status, 409)
        self.assertIn("error", payload)

        status, tested = self.call(
            "POST", f"/api/mcp/servers/{DEFAULT_ID}/test", {})
        self.assertEqual(status, 200)
        self.assertTrue(tested["tools"])
        self.assertEqual(set(tested["tools"][0]), TOOL_KEYS)

        status, toggled = self.call(
            "POST", f"/api/mcp/servers/{created['id']}/toggle",
            {"enabled": True})
        self.assertEqual(status, 200)
        self.assertTrue(toggled["enabled"])

        status, payload = self.call(
            "POST", f"/api/mcp/servers/{DEFAULT_ID}/remove", {})
        self.assertEqual(status, 409)

        status, payload = self.call(
            "POST", f"/api/mcp/servers/{created['id']}/remove",
            {})
        self.assertEqual(status, 200)
        self.assertEqual(payload, {"removed": created["id"]})

        status, _ = self.call(
            "POST", "/api/mcp/servers/mcp_nope/test", {})
        self.assertEqual(status, 404)

        # Re-approve + per-tool scope routes: scope-on needs a
        # pin, scope-off is always allowed.
        status, tested = self.call(
            "POST", f"/api/mcp/servers/{DEFAULT_ID}/test", {})
        self.assertEqual(status, 200)
        tool = tested["tools"][0]
        self.assertEqual(set(tool), TOOL_KEYS)
        self.assertEqual(len(tool["descriptor_hash"]), 64)
        status, payload = self.call(
            "POST",
            f"/api/mcp/servers/{DEFAULT_ID}/tool-scope",
            {"tool": tool["name"], "enabled": True})
        self.assertEqual(status, 409)  # unpinned yet
        status, approved = self.call(
            "POST", f"/api/mcp/servers/{DEFAULT_ID}/reapprove",
            {})
        self.assertEqual(status, 200)
        self.assertEqual(approved["tools"][0]["pin_status"],
                         "pinned")
        status, scoped = self.call(
            "POST",
            f"/api/mcp/servers/{DEFAULT_ID}/tool-scope",
            {"tool": tool["name"], "enabled": False})
        self.assertEqual(status, 200)
        self.assertFalse(scoped["tools"][0]["scope_enabled"])


if __name__ == "__main__":
    unittest.main()
