#!/usr/bin/env python3
"""Standalone external MCP fixture server (stdio or HTTP).

A tiny, deterministic, read-only MCP server that runs as its
own process, so MotherShip's tools/call lane can be proven
end-to-end against a server MotherShip did not build and does
not host in-process. It is a test/example fixture, not a
product server: two tools (echo, add), no state, no network
of its own beyond the optional loopback HTTP listener.

Usage:
  python3 examples/mcp_fixture_server.py [--log PATH]
      stdio transport (newline JSON-RPC on stdin/stdout).
  python3 examples/mcp_fixture_server.py --http PORT
          [--token-env ENV_VAR_NAME] [--log PATH]
      Streamable-HTTP transport on 127.0.0.1:PORT/mcp. When
      --token-env names an environment variable, every request
      must carry ``Authorization: Bearer <that value>`` or it
      gets 401; the value itself is never logged or printed.

--log appends one line per JSON-RPC method (plus
``call:<tool>`` for tools/call and ``auth:ok``/``auth:reject``
for HTTP), so a test can prove exactly what ran. The token
value never enters the log.

HTTP mode prints ``READY <port>`` on stdout once listening
(pass ``--http 0`` for an ephemeral port): the caller learns
the real port from the server itself instead of racing a
free-port probe whose throwaway connection could abort the
first real request on Windows (reaudit v0.10.14).
"""
import argparse
import hmac
import json
import os
import sys

TOOLS = [
    {"name": "echo",
     "description": "echo fixture tool: returns its text",
     "inputSchema": {"type": "object", "properties": {
         "text": {"type": "string"}}},
     "annotations": {"readOnlyHint": True}},
    {"name": "add",
     "description": "add fixture tool: sums two numbers",
     "inputSchema": {"type": "object", "properties": {
         "a": {"type": "number"}, "b": {"type": "number"}}},
     "annotations": {"readOnlyHint": True}},
]


def handle(message, log):
    """One JSON-RPC message -> reply dict or None (notification)."""
    method = message.get("method", "?")
    log(method)
    if method == "tools/call":
        log("call:" + str((message.get("params") or {})
                          .get("name")))
    if "id" not in message:
        return None
    if method == "initialize":
        result = {"protocolVersion": "2025-11-25",
                  "capabilities": {},
                  "serverInfo": {"name": "mcp-fixture",
                                 "version": "1"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
        if name == "echo":
            text = "echo:" + str(args.get("text", ""))
            result = {"content": [{"type": "text",
                                   "text": text}],
                      "isError": False}
        elif name == "add":
            total = args.get("a", 0) + args.get("b", 0)
            result = {"content": [{"type": "text",
                                   "text": str(total)}],
                      "isError": False}
        else:
            result = {"content": [{"type": "text",
                                   "text": "unknown tool"}],
                      "isError": True}
    else:
        result = {}
    return {"jsonrpc": "2.0", "id": message["id"],
            "result": result}


def serve_stdio(log):
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        reply = handle(json.loads(line), log)
        if reply is not None:
            print(json.dumps(reply), flush=True)


def serve_http(port, token_env, log):
    import socket
    import socketserver
    from http.server import (
        BaseHTTPRequestHandler, ThreadingHTTPServer)

    expected = os.environ.get(token_env, "") if token_env else ""

    class Handler(BaseHTTPRequestHandler):
        # One request per connection, closed cleanly after
        # the response: no keep-alive handler thread parked
        # on a client that already left.
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _reply(self, code, raw, session=False):
            self.send_response(code)
            self.send_header("Content-Type",
                             "application/json")
            if session:
                self.send_header("Mcp-Session-Id",
                                 "fixture-session-1")
            self.send_header("Content-Length",
                             str(len(raw)))
            self.send_header("Connection", "close")
            self.end_headers()
            if raw:
                self.wfile.write(raw)
            self.close_connection = True

        def do_POST(self):
            # Drain the request body BEFORE any reply,
            # including 401: closing a socket with unread
            # body in the receive buffer makes Windows send
            # RST, and the client sees ConnectionAbortedError
            # instead of the 401 it was owed (reaudit
            # v0.10.14 wrong-bearer flake).
            try:
                length = int(
                    self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > 1024 * 1024:
                self._reply(400, b'{"error":"bad length"}')
                return
            raw_body = self.rfile.read(length) if length else b""
            if expected:
                presented = self.headers.get(
                    "Authorization", "")
                ok = hmac.compare_digest(
                    presented, "Bearer " + expected)
                log("auth:ok" if ok else "auth:reject")
                if not ok:
                    self._reply(
                        401, b'{"error":"unauthorized"}')
                    return
            body = json.loads(raw_body)
            reply = handle(body, log)
            if reply is None:
                self._reply(202, b"")
                return
            self._reply(
                200, json.dumps(reply).encode(),
                session=body.get("method") == "initialize")

    class Server(ThreadingHTTPServer):
        # Threaded: a stalled/aborted connection can never
        # head-of-line block the real request behind it
        # (the old single-threaded HTTPServer did exactly
        # that with the readiness probe connection).
        daemon_threads = True
        # Windows SO_REUSEADDR lets a second process bind
        # a live port and steal/reset connections.
        allow_reuse_address = os.name != "nt"

        def server_bind(self):
            if os.name == "nt":
                exclusive = getattr(
                    socket, "SO_EXCLUSIVEADDRUSE", None)
                if exclusive is not None:
                    self.socket.setsockopt(
                        socket.SOL_SOCKET, exclusive, 1)
            # Skip HTTPServer.server_bind's getfqdn(): a
            # reverse-DNS stall on a slow Windows box delays
            # listen() for zero benefit on loopback.
            socketserver.TCPServer.server_bind(self)
            self.server_name = "127.0.0.1"
            self.server_port = self.server_address[1]

        def handle_error(self, request, client_address):
            exc = sys.exc_info()[1]
            if isinstance(exc, (TimeoutError,
                                ConnectionError)):
                return  # client went away; not a fault
            super().handle_error(request, client_address)

    server = Server(("127.0.0.1", port), Handler)
    print(f"READY {server.server_address[1]}", flush=True)
    server.serve_forever()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="standalone external MCP fixture server")
    parser.add_argument("--http", type=int, default=None,
                        metavar="PORT",
                        help="serve HTTP on 127.0.0.1:PORT/mcp "
                             "instead of stdio")
    parser.add_argument("--token-env", default=None,
                        metavar="NAME",
                        help="env var holding the required "
                             "bearer token (HTTP only)")
    parser.add_argument("--log", default=None, metavar="PATH",
                        help="append method/call lines here")
    args = parser.parse_args(argv)

    def log(line):
        if args.log:
            with open(args.log, "a", encoding="utf-8",
                      newline="\n") as handle:
                handle.write(line + "\n")

    if args.http is not None:
        serve_http(args.http, args.token_env, log)
    else:
        serve_stdio(log)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
