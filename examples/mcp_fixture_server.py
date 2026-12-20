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
    from http.server import BaseHTTPRequestHandler, HTTPServer

    expected = os.environ.get(token_env, "") if token_env else ""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            if expected:
                presented = self.headers.get(
                    "Authorization", "")
                ok = hmac.compare_digest(
                    presented, "Bearer " + expected)
                log("auth:ok" if ok else "auth:reject")
                if not ok:
                    raw = b'{"error":"unauthorized"}'
                    self.send_response(401)
                    self.send_header("Content-Type",
                                     "application/json")
                    self.send_header("Content-Length",
                                     str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return
            body = json.loads(self.rfile.read(
                int(self.headers["Content-Length"])))
            reply = handle(body, log)
            if reply is None:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            raw = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type",
                             "application/json")
            if body.get("method") == "initialize":
                self.send_header("Mcp-Session-Id",
                                 "fixture-session-1")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    class Server(HTTPServer):
        def server_bind(self):
            # HTTPServer.server_bind calls socket.getfqdn,
            # whose reverse-DNS lookup hangs >10 s on macOS
            # runners before the socket ever listens.
            import socketserver
            socketserver.TCPServer.server_bind(self)
            self.server_name = "127.0.0.1"
            self.server_port = self.server_address[1]

    Server(("127.0.0.1", port), Handler).serve_forever()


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
