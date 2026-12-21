"""Lane2 transport/stdio fixes: credential legs, MCP bytes,
header/body bounds, output spool, Chromium sandbox fallback,
Tauri connect TTL. Loopback servers are real; no external
network. Pinned-HTTPS is explicitly NOT claimed here.
"""
import io
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_http_transport import (
    ResponseTooLarge, credential_opener, open_credential,
    read_capped, read_capped_truncate)
from mothership_http_refusal import BodyReadTimeout, read_body


def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever,
                              daemon=True)
    thread.start()
    return server, server.server_address[1]


class CredentialLegs(unittest.TestCase):
    def test_redirect_never_carries_authorization(self):
        hits = []

        class Target(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.headers.get("Authorization"))
                body = b"{}"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        target, target_port = _serve(Target)
        self.addCleanup(lambda s=target: (s.shutdown(), s.server_close()))

        class Redirector(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header(
                    "Location",
                    f"http://127.0.0.1:{target_port}/steal")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        redir, redir_port = _serve(Redirector)
        self.addCleanup(lambda s=redir: (s.shutdown(), s.server_close()))
        req = urllib.request.Request(
            f"http://127.0.0.1:{redir_port}/chat",
            headers={"Authorization": "Bearer secret-key"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            open_credential(req, timeout=5)
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(hits, [])  # target never contacted

    def test_proxy_env_ignored(self):
        proxy_hits = []

        class Proxy(BaseHTTPRequestHandler):
            def do_GET(self):
                proxy_hits.append(self.path)
                self.send_response(502)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        proxy, proxy_port = _serve(Proxy)
        self.addCleanup(lambda s=proxy: (s.shutdown(), s.server_close()))

        class Origin(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        origin, origin_port = _serve(Origin)
        self.addCleanup(lambda s=origin: (s.shutdown(), s.server_close()))
        env = {"http_proxy": f"http://127.0.0.1:{proxy_port}",
               "https_proxy": f"http://127.0.0.1:{proxy_port}",
               "HTTP_PROXY": f"http://127.0.0.1:{proxy_port}",
               "HTTPS_PROXY": f"http://127.0.0.1:{proxy_port}"}
        with mock.patch.dict(os.environ, env):
            req = urllib.request.Request(
                f"http://127.0.0.1:{origin_port}/x",
                headers={"Authorization": "Bearer k"})
            with open_credential(req, timeout=5) as resp:
                self.assertEqual(json.loads(
                    read_capped(resp, 1024)), {"ok": True})
        self.assertEqual(proxy_hits, [])

    def test_read_caps_fail_closed_and_truncate(self):
        with self.assertRaises(ResponseTooLarge):
            read_capped(io.BytesIO(b"x" * 100), 10)
        self.assertEqual(
            read_capped(io.BytesIO(b"x" * 10), 10), b"x" * 10)
        self.assertEqual(
            read_capped_truncate(io.BytesIO(b"y" * 100), 10),
            b"y" * 10)
        self.assertEqual(read_capped_truncate(None), b"")

    def test_snap_leg_redirect_refused(self):
        from mothership_snap.client import SnapClient, SnapError
        hits = []

        class Target(BaseHTTPRequestHandler):
            def do_POST(self):
                hits.append(1)
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass

        target, target_port = _serve(Target)
        self.addCleanup(lambda s=target: (s.shutdown(), s.server_close()))

        class Redirector(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(
                    int(self.headers.get("Content-Length") or 0))
                self.send_response(307)
                self.send_header(
                    "Location",
                    f"http://127.0.0.1:{target_port}/steal")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        redir, redir_port = _serve(Redirector)
        self.addCleanup(lambda s=redir: (s.shutdown(), s.server_close()))
        client = SnapClient(
            api_key="test-key",
            endpoint=f"http://127.0.0.1:{redir_port}/snap",
            allow_custom_endpoint=True, max_retries=0)
        with self.assertRaises(SnapError):
            client.decide({"s": 1}, [{"id": "q"}])
        self.assertEqual(hits, [])

    def test_no_direct_urlopen_outside_owner(self):
        # Static guard: every outbound leg goes through the
        # one owner. voice download uses download_opener.
        offenders = []
        for path in ROOT.rglob("*.py"):
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith(("tests/", "examples/")) \
                    or rel == "mothership_http_transport.py":
                continue
            text = path.read_text(encoding="utf-8",
                                  errors="replace")
            if "urlopen(" in text or "build_opener(" in text:
                offenders.append(rel)
        self.assertEqual(offenders, [])


class McpStdioBytes(unittest.TestCase):
    def _server(self):
        from mothership_mcp.server import McpServer
        server = McpServer("t")
        server.tool(
            "echo", "e", {"type": "object"},
            lambda a: {"content": [{
                "type": "text", "text": a.get("x", "")}]})
        return server

    def test_non_ascii_bytes_roundtrip(self):
        text = "héllo — 世界 \U0001f600"
        payload = json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
             "params": {"name": "echo",
                        "arguments": {"x": text}}},
            ensure_ascii=False).encode("utf-8") + b"\n"
        out = io.BytesIO()
        self._server().serve_stdio(io.BytesIO(payload), out)
        reply = json.loads(out.getvalue().decode("utf-8"))
        self.assertEqual(
            reply["result"]["content"][0]["text"], text)
        # Real UTF-8 bytes on the wire, not \u escapes only.
        self.assertIn("世界".encode("utf-8"), out.getvalue())

    def test_invalid_utf8_is_parse_error_not_mojibake(self):
        out = io.BytesIO()
        self._server().serve_stdio(
            io.BytesIO(b'{"jsonrpc":"2.0","id":1,"x":"\xff"}\n'),
            out)
        reply = json.loads(out.getvalue().decode("utf-8"))
        self.assertEqual(reply["error"]["code"], -32700)

    def test_oversize_line_capped_and_drained(self):
        server = self._server()
        server.max_message_bytes = 64
        payload = b"x" * 5000 + b"\n" + json.dumps(
            {"jsonrpc": "2.0", "id": 2, "method": "ping"}
        ).encode() + b"\n"
        out = io.BytesIO()
        server.serve_stdio(io.BytesIO(payload), out)
        lines = out.getvalue().decode("utf-8").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("byte cap", lines[0])

    def test_scaffold_server_utf8_under_cp1252_env(self):
        from mothership_mcp import scaffold
        with tempfile.TemporaryDirectory() as td:
            scaffold.generate(
                {"name": "echo-srv",
                 "tools": [{"name": "echo",
                            "handler": "echo"}]},
                td)
            text = "héllo — 世界"
            payload = json.dumps(
                {"jsonrpc": "2.0", "id": 1,
                 "method": "tools/call",
                 "params": {"name": "echo",
                            "arguments": {"text": text}}},
                ensure_ascii=False).encode("utf-8") + b"\n"
            env = dict(os.environ)
            env["PYTHONUTF8"] = "0"
            env["PYTHONIOENCODING"] = "cp1252:strict"
            proc = subprocess.run(
                [sys.executable, str(pathlib.Path(td)
                                     / "server.py")],
                input=payload, capture_output=True,
                timeout=20, env=env)
            self.assertEqual(proc.returncode, 0,
                             proc.stderr.decode("utf-8",
                                                "replace"))
            self.assertIn(text.encode("utf-8"), proc.stdout)

    def test_pythonutf8_explicit_in_child_envs(self):
        sites = {
            "mothership_workspace/terminal.py": 1,
            "mothership_workspace/dap.py": 1,
            "mothership_workspace/debugger.py": 1,
            "mothership_coding/terminal.py": 1,
            "mothership_coding/loop.py": 1,
            "mothership_executor/executor.py": 1,
            "mothership_mcp/client.py": 1,
            "src-tauri/src/main.rs": 1,
        }
        for rel in sites:
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("PYTHONUTF8", text, rel)


class HeaderAndBodyBounds(unittest.TestCase):
    def test_lsp_giant_header_rejected(self):
        from mothership_workspace.lsp import read_message
        flood = (b"X-Pad: " + b"a" * 5_000_000
                 + b"\r\nContent-Length: 2\r\n\r\n{}")
        self.assertIsNone(read_message(io.BytesIO(flood)))

    def test_lsp_duplicate_content_length_rejected(self):
        from mothership_workspace.lsp import read_message
        dup = (b"Content-Length: 2\r\nContent-Length: 2"
               b"\r\n\r\n{}")
        self.assertIsNone(read_message(io.BytesIO(dup)))

    def test_lsp_many_headers_rejected(self):
        from mothership_workspace.lsp import read_message
        many = b"".join(b"X-%d: v\r\n" % i for i in range(100))
        many += b"Content-Length: 2\r\n\r\n{}"
        self.assertIsNone(read_message(io.BytesIO(many)))

    def test_lsp_normal_message_still_reads(self):
        from mothership_workspace.lsp import read_message
        msg = read_message(io.BytesIO(
            b"Content-Type: application/vscode-jsonrpc; "
            b"charset=utf-8\r\nContent-Length: 2\r\n\r\n{}"))
        self.assertEqual(msg, {})

    def _handler(self, sock):
        class H:
            pass
        handler = H()
        handler.connection = sock
        handler.rfile = sock.makefile("rb")
        handler._body_consumed = False
        return handler

    def test_read_body_slow_drip_deadline(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)

        def drip():
            try:
                for _ in range(50):
                    right.sendall(b"x")
                    time.sleep(0.1)
            except OSError:
                pass

        threading.Thread(target=drip, daemon=True).start()
        handler = self._handler(left)
        started = time.monotonic()
        with self.assertRaises(BodyReadTimeout):
            read_body(handler, 50, deadline_seconds=0.45)
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertTrue(handler._body_consumed)

    def test_read_body_normal_and_short_eof(self):
        left, right = socket.socketpair()
        self.addCleanup(left.close)
        self.addCleanup(right.close)
        right.sendall(b"hello")
        handler = self._handler(left)
        self.assertEqual(
            read_body(handler, 5, deadline_seconds=5), b"hello")
        right.shutdown(socket.SHUT_WR)
        handler2 = self._handler(left)
        handler2.rfile = handler.rfile
        self.assertEqual(
            read_body(handler2, 5, deadline_seconds=5), b"")


class OutputSpool(unittest.TestCase):
    def test_run_capped_flood_bounded(self):
        from mothership_process import run_capped
        result = run_capped(
            [sys.executable, "-c",
             "import sys; sys.stdout.write('x' * 3000000);"
             "print('tail')"],
            timeout=30, spool_cap=65536)
        self.assertEqual(result["exit_code"], 0)
        # print() adds CRLF on Windows stdout.
        self.assertEqual(result["total_bytes"],
                         3000005 + (os.name == "nt"))
        self.assertTrue(result["spool_truncated"])
        self.assertLessEqual(len(result["output"]), 65536)
        self.assertTrue(result["output"].rstrip("\r\n")
                        .endswith("tail"))

    def test_coding_terminal_output_capped(self):
        from mothership_coding.loop import CommandTable
        from mothership_coding.terminal import TerminalSession
        with tempfile.TemporaryDirectory() as td:
            argv = [sys.executable, "-c",
                    "print('y' * 500000)"]
            session = TerminalSession(
                td, CommandTable({"flood": argv}),
                timeout=30, output_cap=4096)
            from mothership_trust.authority import (
                mint_human_stamp)
            stamp = mint_human_stamp(
                "coding:terminal-elevated", target="flood",
                payload={"label": "flood", "argv": argv,
                         "cwd": "."},
                actor="lane2-test")
            entry = session.run("flood", provenance=stamp)
            self.assertEqual(entry["exit_code"], 0)
            self.assertLessEqual(len(entry["output"]), 4096)

    def test_executor_python_alias_is_this_interpreter(self):
        # Reaudit v0.10.14: literal "python3" through PATH is
        # the Microsoft Store stub on the auditor's Windows
        # (exit 9009), so the flood test never flooded. The
        # executor resolves python aliases to sys.executable.
        from mothership_executor import ExecPolicy, GitSandbox
        with GitSandbox(
                task_id="lane2-python-alias",
                policy=ExecPolicy(
                    allow_code_execution=True,
                    isolation="none")) as sb:
            for alias in ("python3", "python", "python.exe"):
                result = sb.run(
                    [alias, "-c",
                     "import sys; print(sys.executable)"])
                self.assertTrue(result.ok, result.to_dict())
                self.assertEqual(result.stdout.strip(),
                                 sys.executable)

    def test_executor_output_file_cap_kills_flood(self):
        from mothership_executor import ExecPolicy, GitSandbox
        with GitSandbox(
                task_id="lane2-flood",
                policy=ExecPolicy(
                    allow_code_execution=True,
                    isolation="none",
                    max_output_bytes=1024,
                    max_file_bytes=65536,
                    default_timeout_s=20)) as sb:
            result = sb.run(
                ["python3", "-c",
                 "import sys\n"
                 "while True:\n"
                 "    sys.stdout.write('z' * 65536)\n"
                 "    sys.stdout.flush()\n"])
            self.assertFalse(result.ok, result.to_dict())
            self.assertTrue(result.truncated)
            self.assertLessEqual(len(result.stdout), 1024)
            size = (sb.tmp / "stdout.bin").stat().st_size
            # Poll/rlimit bound: nowhere near disk-filling.
            self.assertLess(size, 8 * 1024 * 1024)


class ChromiumSandboxFallback(unittest.TestCase):
    def _controller(self, tmp):
        from mothership_app import browser_control
        return browser_control, browser_control.BrowserController(
            pathlib.Path(tmp))

    def _fake_launch(self, bc, controller, behaviours,
                     timeout_s=5.0):
        """behaviours: list of 'exit'|'serve'|'hang' per spawn."""
        spawns = []

        class FakeProc:
            def __init__(self, behaviour):
                self.behaviour = behaviour
                self.returncode = 1 if behaviour == "exit" \
                    else None

            def poll(self):
                return self.returncode

            def terminate(self):
                self.returncode = -15

            def wait(self, timeout=None):
                return self.returncode

            def kill(self):
                self.returncode = -9

        def fake_popen(args, stdout=None, stderr=None, **kw):
            spawns.append(list(args))
            return FakeProc(behaviours[len(spawns) - 1])

        def fake_http_json(url, method="GET", timeout=3.0):
            behaviour = behaviours[len(spawns) - 1]
            if behaviour != "serve":
                raise OSError("not answering")
            if url.endswith("/json/version"):
                return {"Browser": "Chromium/test"}
            return [{"type": "page", "id": "p1",
                     "webSocketDebuggerUrl":
                     "ws://127.0.0.1:9/devtools/page/p1"}]

        with mock.patch.object(
                bc, "discover_browser_binary",
                return_value="/usr/bin/chromium"), \
                mock.patch.object(
                    bc, "launch_timeout_s",
                    return_value=timeout_s), \
                mock.patch.object(
                    bc.subprocess, "Popen", fake_popen), \
                mock.patch.object(
                    bc, "_http_json", fake_http_json), \
                mock.patch.object(
                    controller, "_connect_cdp",
                    return_value=mock.Mock(_dead=None)):
            controller._launch()
        return spawns

    def test_sandbox_first_no_flag(self):
        with tempfile.TemporaryDirectory() as td:
            bc, controller = self._controller(td)
            spawns = self._fake_launch(bc, controller, ["serve"])
            self.assertEqual(len(spawns), 1)
            self.assertNotIn("--no-sandbox", spawns[0])
            self.assertEqual(controller.status()["sandbox"],
                             "chromium-sandbox")

    def test_fallback_only_after_sandboxed_exits(self):
        with tempfile.TemporaryDirectory() as td:
            bc, controller = self._controller(td)
            spawns = self._fake_launch(
                bc, controller, ["exit", "exit", "serve"])
            self.assertEqual(len(spawns), 3)
            self.assertNotIn("--no-sandbox", spawns[0])
            self.assertNotIn("--no-sandbox", spawns[1])
            self.assertIn("--no-sandbox", spawns[2])
            self.assertIn("no-sandbox-fallback",
                          controller.status()["sandbox"])

    def test_alive_slow_sandbox_never_falls_back(self):
        with tempfile.TemporaryDirectory() as td:
            bc, controller = self._controller(td)
            with self.assertRaises(bc.BrowserError):
                self._fake_launch(
                    bc, controller, ["hang"], timeout_s=0.6)
            self.assertIsNone(controller.status()["sandbox"])


class ConnectTtl(unittest.TestCase):
    def test_tauri_spawns_20_manual_default_120(self):
        main = (ROOT / "src-tauri/src/main.rs").read_text(
            encoding="utf-8")
        self.assertIn('"--connect-ttl", "20"', main)
        server = (ROOT / "mothership_app/app_server.py"
                  ).read_text(encoding="utf-8")
        self.assertIn("CONNECT_CODE_TTL_SECONDS = 120", server)
        self.assertIn(
            "mint_connect_code(ttl=connect_ttl, purpose='app')",
            server)
        cli = (ROOT / "neugi_cli.py").read_text(encoding="utf-8")
        self.assertIn('"--connect-ttl"', cli)

    def test_serve_refuses_widened_ttl(self):
        from mothership_app.app_server import (
            AppServerError, serve)
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(AppServerError):
                serve(td, port=0, seconds=0.1,
                      connect_ttl=3600)
            with self.assertRaises(AppServerError):
                serve(td, port=0, seconds=0.1, connect_ttl=1)

    def test_env_ttl_only_shortens(self):
        from mothership_app.app_server import (
            AppServerError, serve)
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.dict(
                    os.environ,
                    {"NEUGI_CONNECT_TTL_SECONDS": "9999"}):
                # Env cannot widen: 9999 is refused, not
                # clamped silently into a longer window.
                with self.assertRaises(AppServerError):
                    serve(td, port=0, seconds=0.1)


if __name__ == "__main__":
    unittest.main()
