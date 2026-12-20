"""MCP server core: tools/resources/prompts over JSON-RPC 2.0.

One ``McpServer`` object, three ways to serve it: ``handle()`` for
in-process embedding and tests, ``serve_stdio()`` for the stdio
transport (newline-delimited; stdout carries only MCP messages),
and ``make_http_handler()`` for Streamable HTTP (POST one endpoint,
JSON replies; no server-initiated SSE stream — stated in MCP.md).

Both protocol generations are answered: the legacy ``initialize``
handshake (≤2025-11-25) and the stateless revision (2026-07-28,
``server/discover`` + per-request ``_meta``). Handlers are plain
Python callables; a handler raising ``McpToolError`` becomes an
``isError`` tool result, any other exception becomes a generic
``isError`` result with no traceback leaked to the peer.
"""
import hmac
import ipaddress
import json
import os
import socket
import sys
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mothership_http_refusal import (
    BodyReadTimeout, drain_refused_body, hold_expect_100,
    read_body, send_expect_100_if_pending)

from .protocol import (CLIENT_VERSION, INTERNAL_ERROR,
                       INVALID_PARAMS,
                       INVALID_REQUEST, LATEST_VERSION,
                       LEGACY_VERSION, METHOD_NOT_FOUND, PARSE_ERROR,
                       SUPPORTED_VERSIONS, UNSUPPORTED_VERSION,
                       McpToolError, error_response, result_response,
                       structured_result, text_result,
                       validate_tool_descriptor)


def _binary_stream(stream, default):
    """The binary buffer behind a stdio stream.

    ``None`` means the real stdio stream; a text wrapper
    (sys.stdin) unwraps to its ``.buffer``; an already-binary
    stream (BytesIO, a pipe) passes through. This is what
    keeps locale encoding (cp1252 on Windows) off the wire.
    """
    if stream is None:
        stream = default
    return getattr(stream, "buffer", stream)


class McpServer:
    def __init__(self, name, version=None, instructions=None,
                 max_message_bytes=1_048_576):
        if max_message_bytes <= 0:
            raise ValueError("max_message_bytes must be positive")
        self.name = name
        # Default serverInfo version is the product version
        # (version.py, single source), never a stale literal.
        self.version = version or CLIENT_VERSION
        self.instructions = instructions
        self.max_message_bytes = max_message_bytes
        self._tools = {}       # name -> (descriptor, handler)
        self._resources = {}   # uri -> (descriptor, reader)
        self._prompts = {}     # name -> (descriptor, handler)
        self._prompt_times = []  # prompts/get rate window

    # -- registration ---------------------------------------------------
    def tool(self, name, description, input_schema, handler,
             annotations=None, output_schema=None):
        descriptor = {"name": name, "description": description,
                      "inputSchema": input_schema or
                      {"type": "object", "properties": {}}}
        if annotations is not None:
            descriptor["annotations"] = annotations
        if output_schema is not None:
            descriptor["outputSchema"] = output_schema
        validate_tool_descriptor(descriptor)
        if name in self._tools:
            raise ValueError(f"duplicate tool {name!r}")
        self._tools[name] = (descriptor, handler)
        return descriptor

    def resource(self, uri, name, description, reader,
                 mime_type="application/json"):
        descriptor = {"uri": uri, "name": name,
                      "description": description,
                      "mimeType": mime_type}
        self._resources[uri] = (descriptor, reader)
        return descriptor

    def prompt(self, name, description, arguments, handler):
        descriptor = {"name": name, "description": description,
                      "arguments": arguments or []}
        self._prompts[name] = (descriptor, handler)
        return descriptor

    def capabilities(self):
        return {"tools": {"listChanged": False},
                "resources": {"listChanged": False},
                "prompts": {"listChanged": False}}

    def server_info(self):
        return {"name": self.name, "version": self.version}

    # -- dispatch ---------------------------------------------------------
    def handle(self, message):
        """One JSON-RPC message in, one response dict or None out.

        Notifications (no ``id``) return None. Malformed input gets
        a JSON-RPC error, never an exception across the wire.
        """
        if not isinstance(message, dict) \
                or message.get("jsonrpc") != "2.0" \
                or not isinstance(message.get("method"), str):
            request_id = message.get("id") \
                if isinstance(message, dict) else None
            return error_response(request_id, INVALID_REQUEST,
                                  "invalid JSON-RPC request")
        method = message["method"]
        params = message.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        is_notification = "id" not in message
        request_id = message.get("id")
        # Stateless revision: unsupported _meta version is an error
        # the client can recover from by picking a supported one.
        meta = params.get("_meta") or {}
        if not isinstance(meta, dict):
            meta = {}
        requested = meta.get("io.modelcontextprotocol/protocolVersion")
        if requested is not None and requested not in SUPPORTED_VERSIONS:
            if is_notification:
                return None
            return error_response(
                request_id, UNSUPPORTED_VERSION,
                f"unsupported protocol version {requested!r}",
                data={"supported": list(SUPPORTED_VERSIONS),
                      "requested": requested})
        if is_notification \
                and not method.startswith("notifications/"):
            # v0.6.7 lane A: a notification (no id) naming
            # tools/call executed the handler — side effects
            # must arrive as requests, never as notifications.
            return None
        try:
            result = self._dispatch(method, params)
        except _MethodNotFound:
            if is_notification:
                return None
            return error_response(request_id, METHOD_NOT_FOUND,
                                  f"method not found: {method}")
        except _InvalidParams as exc:
            if is_notification:
                return None
            return error_response(request_id, INVALID_PARAMS, str(exc))
        except McpToolError as exc:
            # Resource/prompt handlers raise this for limits and
            # unconfigured stores; answer, never crash the wire.
            if is_notification:
                return None
            return error_response(request_id, INVALID_PARAMS, str(exc))
        except Exception:
            # v0.6.7 lane A: a resource/prompt handler raising
            # anything else crashed handle() across the wire
            # (tool handlers already failed as isError). Generic
            # internal error, no exception text leaked.
            if is_notification:
                return None
            return error_response(request_id, INTERNAL_ERROR,
                                  "internal error")
        if is_notification:
            return None
        return result_response(request_id, result)

    def _dispatch(self, method, params):
        if method == "initialize":
            requested = params.get("protocolVersion")
            version = requested if requested in SUPPORTED_VERSIONS \
                and requested != LATEST_VERSION else LEGACY_VERSION
            result = {"protocolVersion": version,
                      "capabilities": self.capabilities(),
                      "serverInfo": self.server_info()}
            if self.instructions:
                result["instructions"] = self.instructions
            return result
        if method == "server/discover":
            return {"supportedVersions": list(SUPPORTED_VERSIONS),
                    "capabilities": self.capabilities(),
                    "serverInfo": self.server_info()}
        if method in ("notifications/initialized",
                      "notifications/cancelled"):
            return {}
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": [descriptor for descriptor, _ in
                              self._tools.values()]}
        if method == "tools/call":
            return self._call_tool(params)
        if method == "resources/list":
            return {"resources": [descriptor for descriptor, _ in
                                  self._resources.values()]}
        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) \
                    or uri not in self._resources:
                raise _InvalidParams(f"unknown resource {uri!r}")
            descriptor, reader = self._resources[uri]
            return {"contents": [{
                "uri": uri, "mimeType": descriptor["mimeType"],
                "text": reader()}]}
        if method == "prompts/list":
            return {"prompts": [descriptor for descriptor, _ in
                                self._prompts.values()]}
        if method == "prompts/get":
            name = params.get("name")
            if not isinstance(name, str) \
                    or name not in self._prompts:
                raise _InvalidParams(f"unknown prompt {name!r}")
            descriptor, handler = self._prompts[name]
            arguments = params.get("arguments") \
                if isinstance(params.get("arguments"),
                              dict) else {}
            # Prompt arguments/response are bounded like
            # tools/resources (audit B10): a 2M-char subject
            # returned a 2M-char prompt, unbounded in-process.
            # Rate: 120 prompt calls per minute per server.
            now = time.monotonic()
            self._prompt_times = [
                t for t in self._prompt_times if t > now - 60]
            if len(self._prompt_times) >= 120:
                raise _InvalidParams(
                    "prompt rate limit exceeded: 120 per minute")
            self._prompt_times.append(now)
            try:
                arg_bytes = len(json.dumps(
                    arguments, default=str).encode())
            except (TypeError, ValueError, RecursionError):
                raise _InvalidParams(
                    "prompt arguments are not serializable") \
                    from None
            if arg_bytes > 8192:
                raise _InvalidParams(
                    "prompt arguments exceed 8192 byte cap")
            messages = handler(arguments)
            try:
                resp_bytes = len(json.dumps(
                    messages, default=str).encode())
            except (TypeError, ValueError, RecursionError):
                raise _InvalidParams(
                    "prompt response is not serializable") \
                    from None
            if resp_bytes > 262144:
                raise _InvalidParams(
                    "prompt response exceeds 262144 byte cap")
            return {"description": descriptor["description"],
                    "messages": messages}
        raise _MethodNotFound(method)

    def _call_tool(self, params):
        name = params.get("name")
        if not isinstance(name, str) or name not in self._tools:
            raise _InvalidParams(f"unknown tool {name!r}")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise _InvalidParams("tool arguments must be an object")
        _, handler = self._tools[name]
        try:
            outcome = handler(arguments)
        except McpToolError as exc:
            return text_result(str(exc), is_error=True)
        except Exception as exc:  # never leak a traceback to a peer
            return text_result(
                f"tool {name!r} failed: {type(exc).__name__}",
                is_error=True)
        if isinstance(outcome, dict) and "content" in outcome:
            outcome.setdefault("isError", False)
            return outcome
        if isinstance(outcome, dict):
            return structured_result(outcome)
        return text_result(outcome)

    # -- transports -------------------------------------------------------
    def serve_stdio(self, stdin=None, stdout=None):
        """Newline-delimited JSON-RPC until EOF. Logs go to stderr;
        stdout carries only MCP messages.

        Bytes end to end, UTF-8 explicit: the text streams
        (sys.stdin/sys.stdout) use the locale encoding, which
        on Windows is typically cp1252 and silently corrupts
        non-ASCII JSON-RPC. Reading/writing the binary buffer
        makes the wire encoding UTF-8 on every platform,
        independent of PYTHONUTF8 or console codepage.
        """
        stdin = _binary_stream(stdin, sys.stdin)
        stdout = _binary_stream(stdout, sys.stdout)

        def emit(response):
            data = (json.dumps(response, ensure_ascii=False)
                    + "\n").encode("utf-8")
            try:
                stdout.write(data)
            except TypeError:
                # Text-only stream handed in by a test double.
                stdout.write(data.decode("utf-8"))
            stdout.flush()

        while True:
            # Capped readline (v0.6.7 lane A): iterating stdin
            # read a newline-free flood whole into memory before
            # the byte cap could apply.
            raw = stdin.readline(self.max_message_bytes + 2)
            if isinstance(raw, str):
                raw = raw.encode("utf-8")
            if not raw:
                break
            if len(raw) > self.max_message_bytes \
                    and not raw.endswith(b"\n"):
                # Drain the rest of the oversize line in bounded
                # chunks so its tail is not parsed as a message.
                while True:
                    chunk = stdin.readline(65536)
                    if isinstance(chunk, str):
                        chunk = chunk.encode("utf-8")
                    if not chunk or chunk.endswith(b"\n"):
                        break
                emit(error_response(
                    None, INVALID_REQUEST,
                    "message exceeds "
                    f"{self.max_message_bytes} byte cap"))
                continue
            line = raw.strip()
            if not line:
                continue
            if len(line) > self.max_message_bytes:
                emit(error_response(
                    None, INVALID_REQUEST,
                    "message exceeds "
                    f"{self.max_message_bytes} byte cap"))
                continue
            try:
                message = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                # Deep nesting (50k levels, 100 KB line) raised
                # RecursionError and killed the serve loop
                # (audit B9); HTTP already caught it. Invalid
                # UTF-8 lands here too (UnicodeDecodeError is
                # a ValueError): parse error, never mojibake.
                response = error_response(None, PARSE_ERROR,
                                          "parse error")
            else:
                response = self.handle(message)
            if response is not None:
                emit(response)
        return 0

    def serve_http(self, host="127.0.0.1", port=8767,
                   auth_token=None, auth_token_env=None,
                   allowed_origins=None, path="/mcp"):
        """Bind the HTTP handler, loopback only, and return the
        server (caller runs serve_forever/handle_request).

        There is deliberately no public-bind path here: a
        non-loopback host (0.0.0.0, ::, a LAN/public address or
        name) is refused even with an auth token, because this
        evidence server is a local surface. Exposing MCP beyond
        loopback is a separate, reviewed deployment decision,
        not a flag. With auth_token/auth_token_env every
        request also needs that bearer token."""
        host_norm = str(host).strip().lower().strip("[]")
        if host_norm in ("localhost",) or \
                host_norm.endswith(".localhost"):
            bind_host = "127.0.0.1"
        else:
            try:
                addr = ipaddress.ip_address(host_norm)
            except ValueError:
                raise ValueError(
                    f"refusing to bind MCP HTTP to {host!r}: "
                    "loopback only (127.0.0.1 or ::1), never "
                    "public") from None
            if not addr.is_loopback:
                raise ValueError(
                    f"refusing to bind MCP HTTP to {host!r}: "
                    "loopback only (127.0.0.1 or ::1), never "
                    "public, even with an auth token")
            bind_host = host_norm
        if isinstance(port, bool) or not isinstance(port, int) \
                or not 0 <= port <= 65535:
            raise ValueError("port must be an integer 0-65535")
        handler = self.make_http_handler(
            path=path, auth_token=auth_token,
            auth_token_env=auth_token_env,
            allowed_origins=allowed_origins,
            loopback_only=True)
        class _Server(ThreadingHTTPServer):
            daemon_threads = True
            # Windows SO_REUSEADDR lets a second instance
            # hijack a live port (reaudit P2-4 class).
            allow_reuse_address = os.name != "nt"
            if ":" in bind_host:
                address_family = socket.AF_INET6

            def server_bind(self):
                if os.name == "nt":
                    exclusive = getattr(
                        socket, "SO_EXCLUSIVEADDRUSE", None)
                    if exclusive is not None:
                        self.socket.setsockopt(
                            socket.SOL_SOCKET, exclusive, 1)
                super().server_bind()

            def handle_error(self, request, client_address):
                exc = sys.exc_info()[1]
                if isinstance(exc, (TimeoutError,
                                    ConnectionError)):
                    return
                super().handle_error(request, client_address)

        return _Server((bind_host, port), handler)

    def make_http_handler(self, path="/mcp", auth_token=None,
                          auth_token_env=None,
                          allowed_origins=None,
                          loopback_only=False):
        """Streamable HTTP handler class bound to this server.

        POST JSON-RPC to one endpoint; replies are JSON (no SSE
        stream, no server-initiated messages — GET gets 405).
        Notifications get 202.

        Auth + Origin validation (MCP Streamable HTTP security):
        - With ``auth_token`` (or ``auth_token_env`` naming an env
          var holding it), every request needs
          ``Authorization: Bearer <token>`` (constant-time
          compare); missing/wrong gets 401. Naming an env var
          that is unset/empty raises here — never silently
          downgrade to no-auth.
        - Without a token the handler is loopback-only: non-
          loopback clients and non-loopback ``Host`` headers
          (DNS-rebinding) get 403. Exposing it beyond loopback
          requires configuring a token.
        - ``Origin``, when present, must be allowlisted:
          ``allowed_origins`` if given, else loopback origins
          only. A browser page on another origin (CSRF /
          DNS-rebinding) gets 403, token or not. ``Origin: null``
          is never allowed.
        - POST bodies must be ``application/json`` (415
          otherwise), which also blocks form-encoded CSRF.
        """
        if auth_token_env is not None:
            if auth_token is not None:
                raise ValueError(
                    "pass auth_token or auth_token_env, not both")
            auth_token = os.environ.get(auth_token_env, "").strip()
            if not auth_token:
                raise ValueError(
                    f"auth token env var {auth_token_env} is not "
                    "set; refusing to serve HTTP without auth")
        if auth_token is not None and not str(auth_token).strip():
            raise ValueError("auth_token must be non-empty")
        if auth_token is not None and any(
                c.isspace() or ord(c) < 32
                for c in str(auth_token)):
            raise ValueError(
                "auth_token must not contain whitespace or "
                "control characters")
        allowed = None
        if allowed_origins is not None:
            allowed = {str(o).rstrip("/") for o in allowed_origins}
        server = self

        def _is_loopback_host(host):
            host = (host or "").strip().lower().strip("[]")
            if host in ("localhost",) or host.endswith(".localhost"):
                return True
            try:
                return ipaddress.ip_address(host).is_loopback
            except ValueError:
                return False

        def _origin_allowed(origin):
            if origin is None:
                return True  # non-browser client; auth decides
            origin = origin.strip()
            if not origin or origin.lower() == "null":
                return False
            if allowed is not None:
                return origin.rstrip("/") in allowed
            parsed = urllib.parse.urlparse(origin)
            try:
                _ = parsed.port
            except ValueError:
                return False
            return parsed.scheme in ("http", "https") \
                and not parsed.username and not parsed.password \
                and parsed.path in ("", "/") \
                and not parsed.query and not parsed.fragment \
                and _is_loopback_host(parsed.hostname or "")

        class Handler(BaseHTTPRequestHandler):
            # Bounded socket ops (v0.6.7 lane A): a stalled
            # client held a handler thread forever.
            timeout = 10
            protocol_version = "HTTP/1.1"
            server_version = "NeuGI-MotherShip"
            sys_version = ""

            def log_message(self, *args):  # keep stderr clean
                pass

            def handle_expect_100(self):
                # Body is invited only after gate/content-
                # type/cap checks pass.
                return hold_expect_100(self)

            def send_error(self, code, message=None,
                           explain=None):
                self.close_connection = True
                super().send_error(code, message, explain)
                drain_refused_body(self)

            def _gate(self):
                """True if the request may proceed; else replied."""
                # Duplicate framing/auth headers: a front proxy
                # may read the first, we would read another —
                # refuse the ambiguity (v0.6.7 lane A, parity
                # with the webhook receiver).
                counts = {}
                for _name in self.headers.keys():
                    counts[_name.lower()] = \
                        counts.get(_name.lower(), 0) + 1
                if any(counts.get(_n, 0) > 1 for _n in (
                        "content-length", "content-type",
                        "transfer-encoding", "host",
                        "authorization", "origin")):
                    self._reply(400, {
                        "error": "duplicate framing/auth header"})
                    return False
                if self.headers.get("Transfer-Encoding"):
                    self._reply(400, {
                        "error": "transfer encoding refused"})
                    return False
                if not _origin_allowed(self.headers.get("Origin")):
                    self._reply(403, {"error": "origin not allowed"})
                    return False
                if loopback_only:
                    client_host = self.client_address[0] \
                        if self.client_address else ""
                    raw_host = (self.headers.get("Host")
                                or "").strip()
                    try:
                        _authority = urllib.parse.urlparse(
                            "//" + raw_host)
                        _ = _authority.port
                        host_header = _authority.hostname or ""
                        if _authority.username \
                                or _authority.password \
                                or _authority.path \
                                or _authority.query \
                                or _authority.fragment:
                            host_header = ""
                    except ValueError:
                        host_header = ""
                    if not _is_loopback_host(client_host) \
                            or not _is_loopback_host(host_header):
                        self._reply(403, {
                            "error": "MCP HTTP is loopback-"
                                     "only; non-loopback "
                                     "client or Host refused"})
                        return False
                if auth_token is not None:
                    header = self.headers.get("Authorization") or ""
                    scheme, _, presented = header.partition(" ")
                    # Compare in bytes: a non-ASCII presented
                    # token crashed compare_digest(str, str).
                    if scheme.lower() != "bearer" or not presented \
                            or presented != presented.strip() \
                            or " " in presented \
                            or not hmac.compare_digest(
                                presented.encode(
                                    "utf-8", "surrogatepass"),
                                str(auth_token).encode(
                                    "utf-8", "surrogatepass")):
                        self._reply(
                            401, {"error": "unauthorized"},
                            extra_headers=(
                                ("WWW-Authenticate",
                                 "Bearer"),))
                        return False
                    return True
                client_host = self.client_address[0] \
                    if self.client_address else ""
                raw_host = (self.headers.get("Host") or "").strip()
                # Parse as an authority: "127.0.0.1:80@evil.com"
                # and "[::1]junk" passed the old split-based
                # check while naming a non-loopback host.
                try:
                    _authority = urllib.parse.urlparse(
                        "//" + raw_host)
                    _ = _authority.port
                    host_header = _authority.hostname or ""
                    if _authority.username \
                            or _authority.password \
                            or _authority.path \
                            or _authority.query \
                            or _authority.fragment:
                        host_header = ""
                except ValueError:
                    host_header = ""
                if not _is_loopback_host(client_host) \
                        or not _is_loopback_host(host_header):
                    self._reply(403, {
                        "error": "no auth token configured: MCP "
                                 "HTTP is loopback-only; configure "
                                 "auth_token/auth_token_env to "
                                 "expose it"})
                    return False
                return True

            def do_GET(self):
                if not self._gate():
                    return
                self._reply(405, {"error": "SSE stream not "
                                           "supported; POST only"})

            def do_POST(self):
                if self.path.split("?")[0] != path:
                    self._reply(404, {"error": "unknown path"})
                    return
                if not self._gate():
                    return
                content_type = (self.headers.get("Content-Type")
                                or "").split(";", 1)[0].strip().lower()
                if content_type != "application/json":
                    self._reply(415, {"error": "Content-Type must "
                                               "be application/json"})
                    return
                raw_length = (self.headers.get(
                    "Content-Length") or "").strip()
                # ASCII digits only: int() accepted "+5"/"5_0",
                # which a front proxy frames differently.
                if raw_length and not (
                        raw_length.isascii()
                        and raw_length.isdigit()
                        and len(raw_length) <= 10):
                    self._reply(400, error_response(
                        None, PARSE_ERROR, "bad Content-Length"))
                    return
                length = int(raw_length) if raw_length else 0
                if length > server.max_message_bytes:
                    self._reply(413, error_response(
                        None, INVALID_REQUEST,
                        "message exceeds "
                        f"{server.max_message_bytes} byte cap"))
                    return
                send_expect_100_if_pending(self)
                try:
                    raw = read_body(self, length)
                    message = json.loads(raw.decode("utf-8"))
                except BodyReadTimeout:
                    self._reply(408, error_response(
                        None, INVALID_REQUEST,
                        "request body did not arrive within "
                        "the total deadline"))
                    return
                except (ValueError, UnicodeDecodeError,
                        RecursionError):
                    self._reply(400, error_response(
                        None, PARSE_ERROR, "parse error"))
                    return
                response = server.handle(message)
                if response is None:
                    self.close_connection = True
                    self.send_response(202)
                    self.send_header("Content-Length", "0")
                    self.send_header("Connection", "close")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("X-Content-Type-Options",
                                     "nosniff")
                    self.send_header("Referrer-Policy",
                                     "no-referrer")
                    self.send_header("X-Frame-Options", "DENY")
                    self.end_headers()
                    return
                self._reply(200, response)

            def _reply(self, status, payload,
                       extra_headers=()):
                body = json.dumps(payload).encode()
                # Early replies may precede body consumption;
                # closing prevents leftover-body desync behind
                # a pooling proxy (webhook receiver parity),
                # and the bounded drain after the reply keeps
                # the close a FIN instead of an RST eating
                # the refusal while the client still sends.
                self.close_connection = True
                self.send_response(status)
                self.send_header("Content-Type",
                                 "application/json")
                for name, value in extra_headers:
                    self.send_header(name, value)
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options",
                                 "nosniff")
                self.send_header("Referrer-Policy",
                                 "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Content-Length",
                                 str(len(body)))
                self.send_header("Connection", "close")
                self.end_headers()
                self.wfile.write(body)
                drain_refused_body(self)

        return Handler


class _MethodNotFound(Exception):
    pass


class _InvalidParams(Exception):
    pass
