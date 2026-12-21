"""MCP client: scoped approval + tool-description pinning.

Connecting to an external MCP server means running someone else's
code (stdio) or trusting someone else's endpoint (HTTP), and its
tool descriptions land in a model's context. Two deterministic
guards sit between that and execution, reusing the v0.5.0 layers:

- **Launch approval before execution (stdio).** Spawning an
  external server runs someone else's code, so launch itself needs
  a scoped human approval pinned to the exact launch descriptor
  (argv/cwd/env-keys/file hashes, see launch.py). No approval, a
  changed descriptor, or data provenance: the process never starts.
  A digest-bound ``approver`` callback may approve one launch (and
  record the pin when a gate is configured).
- **Scoped approval per server.** A tool call is authorized through
  the connector registry (grant per ``mcp:<server>`` + scope) and
  the approval policy (remembered always-approve per server/tool/
  risk, presets, hard floor: irreversible/spending/public always
  ask). Risk comes from tool annotations, raised — never lowered —
  by the deterministic keyword floor over name+description. No
  grant / no approval / data provenance: denied or asked, never
  silently allowed. An ``approver`` callback is how the host asks
  the human once; without one, ``ask`` blocks the call.
- **Descriptor pinning (anti tool-poisoning), mandatory.** A
  SHA-256 over each tool's name, description, schemas and
  annotations, recorded by a named human. No pin store configured
  means no tool call at all (fail closed, not opt-in); the
  descriptor is re-listed fresh on every call, and a descriptor
  that does not match its pin — description rewritten, schema
  widened, risk hints dropped — blocks the call until a human
  re-pins. New tools on a known server are unpinned and blocked
  likewise. Generic exec tools (run_command/shell/arbitrary-code
  shapes) floor at EXECUTE + per-call human approval whatever
  the server claims.

Tool results are data, not authority: every result is wrapped with
its provenance and ``trusted: False`` for the firewall layer.

Transports: stdio subprocess (real, tested) and Streamable HTTP
client (POST JSON-RPC, JSON or SSE replies, session-id + protocol
version headers; tested against a local server). OAuth 2.1 + PKCE
is implemented in mothership_connectors (McpOAuthClient) and plugs in
via HttpTransport(bearer_provider=...): loopback-proven, live
held. A static bearer-token from a named env var is also
supported; a bare oauth=True without bearer_provider raises with
guidance instead of pretending (MCP.md).
"""
import hashlib
import inspect
import json
import os
import pathlib
import queue
import re
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from mothership_http_transport import fake_ip_consent_hosts
from mothership_snap.reflexes import marker_risk_floor
from mothership_trust.approvals import (
    NEVER_ALWAYS, action_risk_floor as _name_risk_floor)
from mothership_trust.authority import (
    is_human, mint_human_stamp, provenance_label,
    typed_canonical)

from .launch import (LaunchApprovalRequired, LaunchGate,
                     approve_stamp_payload, check_stamp_payload,
                     descriptor_digest, server_descriptor)
from .protocol import (CLIENT_VERSION, CLIENT_NAME, LEGACY_VERSION, McpError,
                       SUPPORTED_VERSIONS, descriptor_hash,
                       notification, request, stateless_meta,
                       validate_tool_descriptor)


class McpDenied(McpError):
    """Approval/grant layer refused the call."""


class ApprovalRequired(McpDenied):
    """A human must decide; no approver callback approved it."""


class ToolPoisoningError(McpError):
    """Descriptor does not match its human-recorded pin."""


# -- pin store ---------------------------------------------------------

def pin_stamp_payload(server, tool_name, hash_value):
    """Exact payload a human stamp must bind to pin one
    descriptor (v0.6.8 lane A, audit A4). Mint sites use this
    helper so the binding cannot drift from the gate."""
    return {"action": "pin", "server": server,
            "tool": tool_name, "hash": hash_value}


def launch_authorize_stamp_payload(server, digest):
    """Exact payload a human stamp must bind to authorize
    launching one server descriptor (scope-only mcp_pin stamp
    authorized any launch)."""
    return {"action": "authorize_launch", "server": server,
            "descriptor_sha256": digest}


def pin_tools_stamp_payload(server, pins):
    """Batch payload for pin_tools: every descriptor hash the
    human reviewed, by pin key. A server that swaps a
    descriptor between review and pin changes the manifest
    and the stamp no longer matches."""
    return {"action": "pin_tools", "server": server,
            "pins": dict(pins)}


class PinStore:
    """Human-recorded descriptor pins on a sealed JsonStore.

    v0.5.4 P1-2: pins were the last plain-JSON authority store;
    editing a pin hash blessed a poisoned descriptor. Now HMAC-
    sealed + cross-anchored like every other authority store.
    Only a human stamp may pin or re-pin.
    """

    def __init__(self, path):
        from mothership_trust._patterns import JsonStore
        self.path = pathlib.Path(path)
        self._store = JsonStore(path, "mcp_pin")

    @property
    def data(self):
        nested = {}
        for item in self._store.all():
            nested.setdefault(item["server"], {})[item["tool"]] = {
                "hash": item.get("hash"),
                "pinned_by": item.get("pinned_by"),
                "pinned_at": item.get("pinned_at")}
        return nested

    def pin(self, server, tool, pinned_by, provenance=None,
            ts=None, _consume=True):
        if not isinstance(server, str) or not server.strip() \
                or not isinstance(tool, dict) \
                or not isinstance(tool.get("name"), str) \
                or not tool["name"]:
            raise McpError("pin needs a server and a named tool")
        if not isinstance(pinned_by, str) \
                or not pinned_by.strip():
            raise McpError("pinned_by is required")
        hash_value = descriptor_hash(tool)
        # Bound stamp (audit A4): a stamp minted for another
        # server/tool/descriptor must not pin this one. A
        # wildcard break-glass stamp must be bound to this
        # exact pin action; there is no wildcard exemption.
        if not is_human(
                provenance, "mcp_pin", consume=_consume,
                target=f"{server}::{tool['name']}",
                payload=pin_stamp_payload(
                    server, tool["name"], hash_value)):
            raise McpError(
                f"{provenance_label(provenance)} provenance is data, not authority: "
                "only a human can pin a tool descriptor")
        return self._record(server, tool, pinned_by, ts=ts)

    def _record(self, server, tool, pinned_by, ts=None):
        """Record one pin. Callers must have verified the
        human stamp for this exact descriptor (pin) or for
        the whole reviewed manifest (pin_tools)."""
        item = {"id": f"{server}::{tool['name']}",
                "server": server, "tool": tool["name"],
                "hash": descriptor_hash(tool),
                "pinned_by": pinned_by,
                "pinned_at": float(ts if ts is not None
                                   else time.time()),
                "status": "active"}
        self._store.put(item, "mcp_pin_recorded", ts=ts)
        return {"hash": item["hash"], "pinned_by": pinned_by,
                "pinned_at": item["pinned_at"]}

    def status(self, server, tool):
        """``pinned`` | ``new`` | ``mismatch`` for one descriptor."""
        entry = (self.data.get(server) or {}).get(tool["name"])
        if entry is None:
            return "new"
        if not isinstance(entry, dict) \
                or not isinstance(entry.get("hash"), str):
            return "mismatch"
        return "pinned" if entry["hash"] == descriptor_hash(tool) \
            else "mismatch"

    def pinned_hash(self, server, tool_name):
        entry = (self.data.get(server) or {}).get(tool_name)
        return entry["hash"] if entry else None

    def verify_audit(self):
        return self._store.verify_audit()


# -- transports ----------------------------------------------------------

class StdioTransport:
    """Launch an MCP server subprocess; newline JSON-RPC.

    Launch is default-deny: ``start()`` refuses to spawn the process
    unless a LaunchGate approval pins this exact descriptor, or a
    digest-bound approver callback approves this one launch.
    """

    def __init__(self, command, env=None, cwd=None,
                 server_name=None, launch_gate=None, approver=None,
                 provenance=None):
        if not command or not all(isinstance(c, str) and c
                                  for c in command):
            raise McpError("stdio command must be a non-empty argv")
        self.command = list(command)
        self.env = env
        self.cwd = cwd
        self.server_name = server_name
        self.launch_gate = launch_gate
        self.approver = approver
        self.provenance = provenance
        self.launch_decision = None
        self.process = None
        # Bounded (v0.6.7 lane A): an untrusted server flooding
        # stdout lines grew this queue without bound while no
        # request was pending. Overflow drops lines; a dropped
        # response then fails closed as a timeout, never as
        # unbounded memory.
        self._queue = queue.Queue(maxsize=4096)
        self._reader = None
        self.notifications = []
        self._oversize_line = False

    def _authorize_launch(self):
        name = self.server_name or self.command[0]
        descriptor = server_descriptor(name, self.command,
                                       cwd=self.cwd, env=self.env)
        digest = descriptor_digest(descriptor)
        if not is_human(
                self.provenance, "mcp_pin", consume=False,
                target=name,
                payload=launch_authorize_stamp_payload(
                    name, digest)):
            raise LaunchApprovalRequired(
                f"{provenance_label(self.provenance)} provenance is not human "
                "authority bound to this exact launch: "
                "refusing to launch an MCP server")
        if self.launch_gate is not None:
            decision = self.launch_gate.check(
                name, self.command, cwd=self.cwd, env=self.env,
                provenance=self.provenance)
            if decision["decision"] == "allow":
                self.launch_decision = decision
                return
            reason = decision["reason"]
        else:
            reason = ("no launch gate configured for server "
                      f"{name!r} (default-deny)")
        if self.approver is not None:
            request = {"server": name, "tool": "launch",
                       "risk": "irreversible",
                       "descriptor": descriptor, "reason": reason}
            verdict = self.approver(
                {**request, "action_digest": digest})
            if isinstance(verdict, dict) \
                    and verdict.get("approved_by") \
                    and verdict.get("action_digest") == digest:
                if self.launch_gate is not None:
                    scopes = verdict.get("scopes") or ("launch",)
                    allowed = verdict.get("allowed_tools")
                    # The digest-bound approver verdict is the
                    # verified human act; mint the bound stamp
                    # here (gateway button parity) so the
                    # persistent approval is tied to this exact
                    # descriptor/scopes/tools, not to whatever
                    # scope-only stamp the host supplied.
                    stamp = mint_human_stamp(
                        "mcp_launch", target=name,
                        payload=approve_stamp_payload(
                            name, digest, scopes, allowed, None),
                        actor=str(verdict["approved_by"]))
                    self.launch_gate.approve(
                        name, self.command, cwd=self.cwd,
                        env=self.env,
                        approved_by=verdict["approved_by"],
                        provenance=stamp,
                        scopes=scopes,
                        allowed_tools=allowed)
                    check_stamp = mint_human_stamp(
                        "mcp_launch", target=name,
                        payload=check_stamp_payload(name, digest),
                        actor=str(verdict["approved_by"]))
                    self.launch_decision = self.launch_gate.check(
                        name, self.command, cwd=self.cwd,
                        env=self.env, provenance=check_stamp)
                else:
                    self.launch_decision = {
                        "server": name, "decision": "allow",
                        "reason": "one-shot digest-bound approval",
                        "descriptor_sha256": digest,
                        "allowed_tools": verdict.get("allowed_tools")}
                return
            raise LaunchApprovalRequired(
                f"human declined or approval not digest-bound "
                f"for launching MCP server {name!r}")
        raise LaunchApprovalRequired(reason)

    def start(self):
        if self.process is not None:
            return
        self._authorize_launch()  # before any process exists
        # v0.5.4 P0-4: child env is an explicit whitelist, never
        # the parent's full environment (harness secrets must not
        # leak to a third-party server, even with env={}).
        env = {k: os.environ[k] for k in
               ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE",
                "TERM", "TMPDIR", "TZ", "SYSTEMROOT", "WINDIR")
               if k in os.environ}
        env.update(self.env or {})
        # Explicit UTF-8 for the stdio child: locale encoding
        # (cp1252 on Windows) must not decide the wire format,
        # and a configured env cannot switch it back off.
        env["PYTHONUTF8"] = "1"
        self.process = subprocess.Popen(
            self.command, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, cwd=self.cwd, env=env,
                encoding="utf-8", errors="replace")
        self._reader = threading.Thread(target=self._pump,
                                        daemon=True)
        self._reader.start()

    _MAX_LINE = 4_000_000

    def _pump(self):
        try:
            while True:
                # Capped readline (v0.6.7 lane A): iterating the
                # stream read a newline-free flood whole into
                # memory before any cap could apply.
                line = self.process.stdout.readline(
                    self._MAX_LINE + 2)
                if not line:
                    break
                if len(line) > self._MAX_LINE \
                        and not line.endswith("\n"):
                    self._oversize_line = True
                    break
                line = line.strip()
                if line:
                    try:
                        self._queue.put_nowait(line)
                    except queue.Full:
                        pass  # drop; see queue bound above
        except (OSError, ValueError):
            pass
        try:
            self._queue.put_nowait(None)  # EOF sentinel
        except queue.Full:
            pass

    def send(self, message):
        self.start()
        if self.process.poll() is not None:
            raise McpError(
                f"MCP server {self.command[0]!r} exited with "
                f"code {self.process.returncode}")
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def request(self, message, timeout=30):
        self.send(message)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise McpError(
                    f"MCP request {message.get('method')!r} timed "
                    f"out after {timeout}s")
            try:
                line = self._queue.get(timeout=remaining)
            except queue.Empty:
                raise McpError(
                    f"MCP request {message.get('method')!r} timed "
                    f"out after {timeout}s") from None
            if line is None:
                if self._oversize_line:
                    raise McpError(
                        "MCP server wrote a line over the "
                        "4 MB cap (protocol violation)")
                raise McpError("MCP server closed its stdout")
            try:
                response = json.loads(line)
            except (ValueError, RecursionError):
                raise McpError(
                    "MCP server wrote non-JSON to stdout "
                    "(protocol violation)") from None
            if not isinstance(response, dict):
                # v0.6.7 lane A: a JSON array/string reply crashed
                # with AttributeError instead of failing closed.
                raise McpError(
                    "MCP server reply is not a JSON-RPC object "
                    "(protocol violation)")
            if response.get("id") != message.get("id"):
                # Server notification/request: record, keep waiting.
                if len(self.notifications) < 1000:
                    self.notifications.append(response)
                continue
            return response

    def close(self):
        if self.process is None:
            return
        process, self.process = self.process, None
        try:
            if process.stdin:
                process.stdin.close()
            process.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        finally:
            # Both pipes close on EVERY path: the kill path
            # used to leak stdout (ResourceWarning, and on
            # Windows an open pipe handle into teardown).
            for stream in (process.stdin, process.stdout):
                if stream is not None:
                    try:
                        stream.close()
                    except OSError:  # already gone; close is done
                        pass


class HttpTransport:
    """Streamable HTTP client: POST JSON-RPC to one endpoint.

    Parses JSON replies and SSE-framed replies, carries the
    ``Mcp-Session-Id`` the server assigns, and sends the
    ``MCP-Protocol-Version`` header after initialization. A static
    bearer token may come from a named environment variable, or
    from ``bearer_provider`` — a callable returning a fresh token
    (v0.5.9: mothership_connectors.McpOAuthClient.bearer_provider plugs
    the OAuth 2.1 + PKCE flow in here; the token is fetched per
    request so refresh rotation is honoured).
    """

    def __init__(self, url, bearer_env=None, oauth=False,
                 headers=None, allow_insecure_http=False,
                 bearer_provider=None):
        if oauth and bearer_provider is None:
            raise McpError(
                "oauth=True needs bearer_provider= (see "
                "mothership_connectors.McpOAuthClient); a bare flag "
                "cannot mint tokens. See MCP.md.")
        if bearer_env and bearer_provider is not None:
            raise McpError(
                "choose bearer_env or bearer_provider, not both")
        self.bearer_provider = bearer_provider
        if not isinstance(url, str) \
                or not url.startswith(("http://", "https://")):
            raise McpError("MCP HTTP url must be http(s)")
        parsed = urllib.parse.urlparse(url)
        if parsed.username or parsed.password or parsed.fragment:
            raise McpError(
                "MCP HTTP url must not carry credentials or a "
                "fragment; use bearer_env for the token")
        try:
            self._port = parsed.port or (
                443 if parsed.scheme == "https" else 80)
        except ValueError:
            raise McpError(
                "MCP HTTP url port is not valid") from None
        host = (parsed.hostname or "").lower()
        loopback = host in ("localhost", "127.0.0.1", "::1") \
            or host.endswith(".localhost")
        if not loopback:
            # v0.6.5 P1: https to private/metadata/encoded
            # hosts was allowed (SSRF). Same egress validator
            # as connectors; allow_insecure_http is the human
            # trusted-network override.
            from mothership_gateway.settings import (
                SettingsError, _check_host)
            try:
                _check_host(host, "https", allow_insecure_http)
            except SettingsError as exc:
                raise McpError(str(exc)) from None
        if parsed.scheme == "http" and not loopback \
                and not allow_insecure_http:
            # A bearer token (and tool arguments) over cleartext
            # to a remote host is a credential leak, not a config
            # choice to make silently.
            raise McpError(
                "MCP HTTP to a non-loopback host requires https "
                "(or explicit allow_insecure_http=True for a "
                "trusted network)")
        self.url = url
        self._scheme = parsed.scheme
        self._path = parsed.path or "/"
        if parsed.query:
            self._path += "?" + parsed.query
        self.bearer_env = bearer_env
        self._host = host
        self._loopback = loopback
        self._allow_insecure_http = bool(allow_insecure_http)
        self.headers = dict(headers or {})
        _reserved = {"authorization", "mcp-session-id",
                     "mcp-protocol-version", "content-type",
                     "content-length", "host", "accept"}
        for _name, _value in self.headers.items():
            if isinstance(_name, str) \
                    and _name.lower() in _reserved:
                # Custom headers merged over defaults could
                # silently replace the bearer/session/content
                # discipline (v0.6.8 lane A P3).
                raise McpError(
                    f"MCP HTTP custom header {_name!r} is "
                    "reserved; use bearer_env/bearer_provider")
            if not isinstance(_name, str) \
                    or not re.fullmatch(r"[!#$%&'*+\-.^_`|~0-9A-Za-z]+",
                                        _name) \
                    or not isinstance(_value, str) \
                    or any(ord(c) < 32 or ord(c) == 127
                           for c in _value):
                raise McpError(
                    "MCP HTTP custom header name/value is not "
                    "valid; refusing header injection shape")
        self.session_id = None
        self.protocol_version = None
        self.notifications = []

    def _validate_dns(self, timeout):
        """Resolve + validate, returning pinned addresses.

        Anti-rebinding (v0.6.7 lane A, pinning lane B): every
        answer must be public (or loopback for .localhost), and
        the caller connects to one of THESE validated addresses
        instead of letting urllib re-resolve the hostname --
        re-resolution is the rebinding window (validate public,
        connect private). TLS still verifies against the
        hostname via server_hostname, and the Host header names
        the hostname, so pinning does not weaken either check.
        Returns [(family, sockaddr), ...].
        """
        localhost_name = self._host.endswith(".localhost")
        import ipaddress
        from mothership_gateway.settings import _resolve_bounded
        try:
            infos = _resolve_bounded(self._host, self._port,
                                     timeout)
        except TimeoutError:
            raise McpError(
                "MCP HTTP host resolution exceeded its "
                "deadline") from None
        except OSError:
            raise McpError(
                "MCP HTTP host does not resolve") from None
        if not infos:
            raise McpError("MCP HTTP host does not resolve")
        addresses = []
        for family, _type, _proto, _name, sockaddr in infos:
            ip = ipaddress.ip_address(sockaddr[0])
            mapped = getattr(ip, "ipv4_mapped", None)
            ip = mapped or ip
            if localhost_name:
                if not ip.is_loopback:
                    raise McpError(
                        "MCP HTTP .localhost host does not "
                        "resolve to loopback; refused")
            elif self._loopback or self._allow_insecure_http:
                pass  # explicit local/trusted-network shape
            elif self._scheme == "https" \
                    and isinstance(ip, ipaddress.IPv4Address) \
                    and ip in ipaddress.ip_network(
                        "198.18.0.0/15") \
                    and self._host.lower().rstrip(".") \
                    in fake_ip_consent_hosts():
                # Per-host fake-IP consent (Settings
                # fake_ip_hosts, one transport registry);
                # private answers mixed in still refuse
                # below, each answer judged on its own.
                pass
            elif not ip.is_global \
                    or getattr(ip, "is_site_local", False) \
                    or ip.is_private or ip.is_loopback \
                    or ip.is_link_local or ip.is_reserved \
                    or ip.is_multicast or ip.is_unspecified:
                raise McpError(
                    "MCP HTTP host resolves to a non-public "
                    "address; refused (rebinding shape)")
            addresses.append((family, sockaddr))
        return addresses

    def _connect_pinned(self, addresses, remaining):
        """Socket connected to a validated address (DNS pin).

        A connect-stage abort/reset (Windows
        ConnectionAbortedError, reaudit v0.10.14) happens
        before a single request byte is sent, so retrying
        the CONNECT inside the same deadline cannot replay
        a tools/call: nothing was transmitted. Only that
        pre-send transient retries, at most twice, with a
        short backoff; refused/other errors fail at once
        and a post-send failure never retries here.
        """
        import socket
        import ssl
        last_error = None
        for attempt in range(3):
            if attempt:
                backoff = 0.1 * attempt
                if remaining() <= backoff:
                    break
                time.sleep(backoff)
            transient = False
            for family, sockaddr in addresses:
                raw = socket.socket(
                    family, socket.SOCK_STREAM)
                try:
                    raw.settimeout(remaining())
                    raw.connect(sockaddr)
                    if self._scheme == "https":
                        context = ssl.create_default_context()
                        raw = context.wrap_socket(
                            raw, server_hostname=self._host)
                        raw.settimeout(remaining())
                    return raw
                except (OSError, McpError) as exc:
                    last_error = exc
                    try:
                        raw.close()
                    except OSError:
                        pass
                    if isinstance(exc, McpError):
                        raise
                    if isinstance(exc, (ConnectionAbortedError,
                                        ConnectionResetError)):
                        transient = True
            if not transient:
                break
        raise McpError(
            "MCP HTTP unreachable: "
            f"{type(last_error).__name__ if last_error else 'no address'}")

    def _post(self, message, timeout):
        import math
        if not (isinstance(timeout, (int, float))
                and not isinstance(timeout, bool)
                and math.isfinite(timeout) and timeout > 0):
            raise McpError("timeout must be positive finite")
        # One total deadline from before connect (audit B4):
        # the old code set the deadline after opener.open and
        # read(65536) looped recv under the full socket
        # timeout, so a slow drip held the call far past it.
        deadline = time.monotonic() + float(timeout)

        def remaining():
            left = deadline - time.monotonic()
            if left <= 0:
                raise McpError(
                    "MCP HTTP response exceeded total deadline")
            return left

        headers = {"Content-Type": "application/json",
                   "Accept": "application/json, "
                             "text/event-stream",
                   **self.headers}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        if self.bearer_provider is not None:
            # Audit v0.6.1 P2-15: pass the destination URL so a
            # resource-bound provider (MCP OAuth) can refuse to
            # hand its bearer to a different origin. Providers
            # taking no argument keep working.
            try:
                params = inspect.signature(
                    self.bearer_provider).parameters
                takes_url = any(
                    q.kind in (q.POSITIONAL_ONLY,
                               q.POSITIONAL_OR_KEYWORD,
                               q.VAR_POSITIONAL)
                    for q in params.values())
            except (TypeError, ValueError):
                takes_url = False
            provided = self.bearer_provider(self.url) \
                if takes_url else self.bearer_provider()
            token = str(provided or "").strip()
            if not token:
                raise McpError(
                    "bearer_provider returned no token; refusing "
                    "to call without credentials")
            headers["Authorization"] = "Bearer " + token
        elif self.bearer_env:
            token = os.environ.get(self.bearer_env, "").strip()
            if not token:
                raise McpError(
                    f"bearer env var {self.bearer_env} is not set; "
                    "refusing to call without credentials")
            headers["Authorization"] = "Bearer " + token
        if "Authorization" in headers and any(
                ord(c) <= 32 or ord(c) == 127
                for c in headers["Authorization"].split(" ", 1)[-1]):
            # A token carrying whitespace/CRLF is a header
            # injection shape, not a credential (v0.6.7 lane A).
            raise McpError(
                "bearer token contains whitespace/control "
                "characters; refusing")
        addresses = self._validate_dns(remaining())
        # DNS pinning (lane B): connect to a validated address;
        # no proxy environment can reroute the bearer, and no
        # redirect is followed (3xx is an error, as before).
        import http.client
        sock = self._connect_pinned(addresses, remaining)
        host_header = self._host
        if ":" in host_header and not host_header.startswith("["):
            host_header = f"[{host_header}]"
        default_port = 443 if self._scheme == "https" else 80
        if self._port != default_port:
            host_header = f"{host_header}:{self._port}"
        headers = {**headers, "Host": host_header}
        conn = http.client.HTTPConnection(
            self._host, self._port, timeout=remaining())
        conn.sock = sock
        try:
            conn.request(
                "POST", self._path,
                body=json.dumps(message).encode(),
                headers=headers)
            resp = conn.getresponse()
            status = resp.status
            session = resp.getheader("Mcp-Session-Id")
            if session and len(session) <= 512 and not any(
                    ord(c) <= 32 or ord(c) == 127
                    for c in session):
                # Server-supplied session id is reflected as
                # a header next request; never store a
                # whitespace/control shape (v0.6.7 lane A).
                self.session_id = session
            _chunks = []
            _total = 0
            while True:
                # Socket timeout = time left, and read1
                # returns after one recv, so the deadline
                # is re-checked between drips.
                try:
                    sock.settimeout(remaining())
                except OSError:
                    remaining()
                _chunk = resp.read1(65536) \
                    if hasattr(resp, "read1") \
                    else resp.read(65536)
                if not _chunk:
                    break
                _chunks.append(_chunk)
                _total += len(_chunk)
                if _total > 4_000_000:
                    break
            raw = b"".join(_chunks)
            if len(raw) > 4_000_000:
                raise McpError("MCP HTTP response over 4 MB cap")
            body = raw.decode("utf-8", errors="replace")
            content_type = resp.getheader("Content-Type", "") or ""
            if status >= 300:
                detail = body[:300]
                detail = re.sub(
                    r"(?i)(authorization\s*:\s*bearer\s+)\S+",
                    r"\1<redacted>", detail)
                raise McpError(
                    f"MCP HTTP {status}: {detail}", code=status)
        except McpError:
            raise
        except (OSError, ValueError,
                http.client.HTTPException) as exc:
            raise McpError(
                f"MCP HTTP unreachable: {type(exc).__name__}") \
                from None
        finally:
            try:
                conn.close()
            except Exception:
                pass
        return status, content_type, body

    def send(self, message):
        self._post(message, timeout=30)

    def request(self, message, timeout=30):
        status, content_type, body = self._post(message, timeout)
        if status == 202 or not body.strip():
            raise McpError("MCP HTTP server returned no response "
                           "body for a request")
        if "text/event-stream" in content_type:
            for line in body.splitlines():
                if line.startswith("data:"):
                    payload = line[5:].strip()
                    if not payload:
                        continue
                    try:
                        response = json.loads(payload)
                    except (ValueError, RecursionError):
                        raise McpError(
                            "MCP HTTP SSE carried non-JSON data "
                            "(protocol violation)") from None
                    if not isinstance(response, dict):
                        raise McpError(
                            "MCP HTTP SSE reply is not a JSON-RPC "
                            "object (protocol violation)")
                    if response.get("id") == message.get("id"):
                        return response
                    if len(self.notifications) < 1000:
                        self.notifications.append(response)
            raise McpError("MCP HTTP SSE stream carried no response "
                           "for this request id")
        try:
            response = json.loads(body)
        except (ValueError, RecursionError):
            raise McpError(
                "MCP HTTP reply is not JSON "
                "(protocol violation)") from None
        if not isinstance(response, dict):
            raise McpError(
                "MCP HTTP reply is not a JSON-RPC object "
                "(protocol violation)")
        return response

    def close(self):
        self.session_id = None


# -- client ---------------------------------------------------------------

_RISK_SEVERITY = {r: i for i, r in enumerate(
    ("read", "write", "send", "delete",
     "public", "spending", "irreversible"))}


# Generic code/command execution tools are the confused-deputy
# superweapon: one innocuous-looking tool that runs anything. They
# floor at the EXECUTE class, expressed in this layer's risk tiers
# as "irreversible" (NEVER_ALWAYS: per-call human approval, admin
# scope, no preset or remembered rule can cover them), whatever
# the server claims in annotations/description. Detection is
# deterministic over name tokens, description phrases, schema
# property names, and the actual argument keys.
_EXEC_NAME_TOKENS = frozenset(
    {"exec", "execute", "execution", "shell", "terminal",
     "subprocess", "eval", "bash", "zsh", "popen", "spawn",
     "python", "interpreter", "runner", "cmd", "powershell",
     "commandline", "cmdline"})
_EXEC_VERBS = frozenset(
    {"run", "execute", "exec", "invoke", "spawn", "launch"})
_EXEC_OBJECTS = frozenset(
    {"command", "cmd", "shell", "code", "script", "program",
     "process", "terminal", "executable", "binary"})
_EXEC_DESCRIPTION_RE = re.compile(
    r"\b(arbitrary\s+(commands?|code|shell|scripts?|programs?)|"
    # v0.6.7 lane A: verb inflections/plurals evaded the floor
    # ("Executes shell commands", "Invoke a shell" floored write).
    r"(runs?|running|executes?|executing|exec|invokes?|invoking|"
    r"spawns?|spawning|launch(?:es|ing)?)\s+"
    r"(a\s+|an\s+|the\s+)?(shell\s+|system\s+)?"
    r"(commands?|code|scripts?|programs?|process(?:es)?|"
    r"binary|binaries|shell|terminal)|"
    r"shell\s+commands?|command[-\s]line|system\s+commands?|"
    r"command\s+execution|shell\s+access|terminal\s+access|"
    r"execute\s+arbitrary|run\s+arbitrary)\b")
# Schema/argument keys that carry a command by themselves. "code"
# and "script" alone are too ambiguous (country/verification code)
# and only count with an exec-flavoured name/description/property
# description.
_EXEC_STRONG_KEYS = frozenset(
    {"command", "cmd", "shell_command", "command_line", "cmd_line", "shellcommand", "argv",
     "executable", "shell", "terminal_command",
     # v0.7.0 lane A: cmdline/exec properties carried a
     # command without tripping generic-exec.
     "cmdline", "exec"})
_EXEC_WEAK_KEYS = frozenset({"code", "script", "program"})


def _schema_properties(tool):
    schema = tool.get("inputSchema") or {}
    props = schema.get("properties") or {}
    return props if isinstance(props, dict) else {}


def is_generic_exec_tool(tool, arguments=None):
    """True for generic command/code execution tools (see above)."""
    raw_name = str(tool.get("name") or "")
    name = raw_name.lower()
    # v0.6.7 lane A: camelCase names (runCommand/executeShell/
    # shellExec/powershellRunner/cmdLine) tokenised as one word
    # and evaded the EXECUTE floor, riding a write grant.
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", raw_name)
    spaced = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", spaced)
    tokens = [t for t in re.split(r"[^a-z0-9]+",
                                  spaced.lower()) if t]
    token_set = set(tokens)
    description = str(tool.get("description") or "").lower()
    if token_set & _EXEC_NAME_TOKENS:
        return True
    if token_set & _EXEC_VERBS and token_set & _EXEC_OBJECTS:
        return True
    if name in ("run", "command", "cmd"):
        return True
    # v0.7.0 lane A: run_sql/db_query floored write; SQL
    # can DELETE/DROP, so executing it is generic-exec.
    # A read-led name (list_sql_queries) stays read.
    if "sql" in token_set and token_set & {
            "run", "execute", "exec", "query", "db",
            "database"} and not (
            tokens and tokens[0] in (
                "read", "list", "get", "search", "check",
                "view", "show", "fetch", "lookup")):
        return True
    if _EXEC_DESCRIPTION_RE.search(description):
        return True
    props = _schema_properties(tool)
    def _norm_key(k):
        return re.sub(r"[^a-z0-9]+", "_",
                      re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_",
                             str(k)).lower()).strip("_")
    prop_names = {_norm_key(k) for k in props}
    arg_names = {_norm_key(k) for k in (arguments or {})}
    if (prop_names | arg_names) & _EXEC_STRONG_KEYS:
        return True
    if (prop_names | arg_names) & {"sql"} and token_set & {
            "run", "execute", "exec", "query", "db", "sql"}:
        return True
    # A property described as the shell command itself is an
    # exec shape whatever the property is called ("input").
    if any(isinstance(v, dict) and _EXEC_DESCRIPTION_RE.search(
            str(v.get("description") or "").lower())
            for v in props.values()):
        return True
    if (prop_names | arg_names) & _EXEC_WEAK_KEYS:
        haystack = name + " " + description + " " + " ".join(
            str((v or {}).get("description") or "").lower()
            for v in props.values() if isinstance(v, dict))
        if _EXEC_DESCRIPTION_RE.search(haystack) \
                or set(re.split(r"[^a-z0-9]+", haystack)) \
                & (_EXEC_NAME_TOKENS | _EXEC_VERBS):
            return True
    return False


def tool_risk(tool, arguments=None):
    """Risk tier: max(annotation hint, deterministic keyword floor).

    Annotations come from the server (untrusted): a readOnlyHint on
    a delete tool must never lower the tier (audit P0-1). Argument
    text is scanned too, so a generic execute tool carrying
    "rm -rf" classifies irreversible. Generic exec tools floor at
    irreversible (EXECUTE + per-call approval) unconditionally.
    """
    if is_generic_exec_tool(tool, arguments):
        return "irreversible"
    annotations = tool.get("annotations") or {}
    if annotations.get("destructiveHint"):
        risk = "delete"
    elif annotations.get("openWorldHint"):
        risk = "send"
    elif annotations.get("readOnlyHint"):
        risk = "read"
    else:
        risk = "write"
    # Name floor (v0.6.8 lane A): the approvals name floor
    # sees verb position in the tool name itself, so
    # read_and_place_order / book_flight cannot ride a
    # readOnlyHint plus a benign description. Description
    # and argument text raise the floor only when they
    # name a risk marker (v0.7.0 lane A): classifying
    # "health_ping helper" as free text defaulted to
    # write and over-floored benign read tools.
    floor = _name_risk_floor(str(tool.get("name") or ""))
    for text in (str(tool.get("description") or ""),
                 json.dumps(arguments, sort_keys=True,
                            default=str) if arguments else ""):
        marker = marker_risk_floor(text)
        if marker is not None and _RISK_SEVERITY[marker] > \
                _RISK_SEVERITY[floor]:
            floor = marker
    if _RISK_SEVERITY[floor] > _RISK_SEVERITY[risk]:
        risk = floor
    return risk


_SCOPE_FOR_RISK = {"read": "read", "write": "write", "send": "send",
                   "delete": "delete", "irreversible": "admin",
                   "spending": "admin", "public": "admin"}


class McpClient:
    """One external MCP server, behind grants + approval + pins."""

    def __init__(self, name, transport, registry=None,
                 approvals=None, pin_store=None, approver=None,
                 allowed_tools=None, provenance=None,
                 timeout=30, launch_gate=None):
        self.name = name
        self.transport = transport
        self.launch_gate = launch_gate
        self._launch_scope_applied = False
        if isinstance(transport, StdioTransport):
            if transport.server_name not in (None, name):
                raise McpError(
                    "stdio transport server_name "
                    f"{transport.server_name!r} != client {name!r}")
            transport.server_name = name
            if launch_gate is not None:
                transport.launch_gate = launch_gate
            if approver is not None and transport.approver is None:
                transport.approver = approver
            transport.provenance = provenance
        self.registry = registry
        self.approvals = approvals
        self.pin_store = pin_store
        self.approver = approver
        self.allowed_tools = set(allowed_tools) \
            if allowed_tools is not None else None
        self.provenance = provenance
        self.timeout = timeout
        self._next_id = 0
        self._tools = {}
        self.server_info = None
        self.protocol_version = None
        self.stateless = False

    # -- wire ------------------------------------------------------------
    def _call(self, method, params=None):
        self._next_id += 1
        params = dict(params or {})
        if self.stateless:
            params["_meta"] = stateless_meta()
        response = self.transport.request(
            request(self._next_id, method, params),
            timeout=self.timeout)
        if not isinstance(response, dict):
            raise McpError(
                f"{method}: reply is not a JSON-RPC object "
                "(protocol violation)")
        if "error" in response:
            error = response["error"] or {}
            if not isinstance(error, dict):
                raise McpError(f"{method}: MCP error")
            # Server error text is untrusted: cap it and
            # redact bearer-shaped substrings before it lands
            # in logs/model context (audit B9).
            message = str(error.get("message", "MCP error"))
            message = re.sub(
                r"(?i)(authorization\s*:\s*bearer\s+)\S+",
                r"\1<redacted>", message)
            message = re.sub(
                r"(?i)(\bbearer\s+)[A-Za-z0-9\-._~+/]+=*",
                r"\1<redacted>", message)
            message = "".join(
                c if ord(c) >= 32 and ord(c) != 127 else " "
                for c in message)[:300]
            code = error.get("code")
            raise McpError(
                f"{method}: {message}",
                code=code if isinstance(code, int)
                and not isinstance(code, bool) else None,
                data=error.get("data"))
        result = response.get("result") or {}
        if not isinstance(result, dict):
            raise McpError(
                f"{method}: result is not an object "
                "(protocol violation)")
        return result

    def connect(self):
        """Legacy initialize handshake; stateless discovery fallback
        for servers that no longer speak it."""
        try:
            result = self._call("initialize", {
                "protocolVersion": LEGACY_VERSION,
                "capabilities": {},
                "clientInfo": {"name": CLIENT_NAME,
                               "version": CLIENT_VERSION}})
        except McpError as exc:
            if exc.code not in (-32601, -32602, -32022):
                raise
            self.stateless = True
            result = self._call("server/discover")
            self.server_info = result.get("serverInfo")
            self.protocol_version = "2026-07-28"
            self._apply_launch_scope()
            return result
        self.server_info = result.get("serverInfo")
        version = result.get("protocolVersion")
        if version not in SUPPORTED_VERSIONS:
            # Server-supplied version is reflected as a header;
            # a non-string/unknown value crashed header
            # encoding or sent garbage (audit B9).
            raise McpError(
                "server protocolVersion is not a supported "
                "version (protocol violation)")
        self.protocol_version = version
        if isinstance(self.transport, HttpTransport):
            self.transport.protocol_version = self.protocol_version
        self.transport.send(notification("notifications/initialized"))
        self._apply_launch_scope()
        return result

    def _apply_launch_scope(self):
        """Intersect the tool allowlist with the launch approval's."""
        if self._launch_scope_applied:
            return
        decision = getattr(self.transport, "launch_decision", None)
        if not decision:
            return
        self._launch_scope_applied = True
        scoped = decision.get("allowed_tools")
        if scoped is not None:
            scoped = set(scoped)
            self.allowed_tools = scoped if self.allowed_tools is None \
                else self.allowed_tools & scoped

    def close(self):
        self.transport.close()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    # -- discovery + pins --------------------------------------------------
    def list_tools(self):
        result = self._call("tools/list")
        tools = []
        self._tools = {}
        for tool in result.get("tools") or []:
            validate_tool_descriptor(tool)
            if tool["name"] in self._tools:
                # A duplicate name would let the second descriptor
                # shadow the pinned first one. Fail closed.
                raise McpError(
                    f"server {self.name!r} listed duplicate tool "
                    f"{tool['name']!r}; refusing the tool list")
            status = self.pin_store.status(self.name, tool) \
                if self.pin_store else "unpinned-no-store"
            annotated = {**tool, "pin_status": status,
                         "descriptor_hash": descriptor_hash(tool),
                         "risk": tool_risk(tool)}
            tools.append(annotated)
            self._tools[tool["name"]] = annotated
        return tools

    def pin_tools(self, pinned_by, provenance=None):
        """Human records the current descriptors as trusted.

        The stamp must bind the whole reviewed manifest
        (pin_tools_stamp_payload): descriptors are re-listed
        fresh, hashed, and verified against the stamp before
        anything is recorded, so a server swapping a
        descriptor between human review and this call gets
        nothing pinned (audit A4 TOCTOU)."""
        if self.pin_store is None:
            raise McpError("no pin store configured")
        if not isinstance(pinned_by, str) \
                or not pinned_by.strip():
            raise McpError("pinned_by is required")
        tools = self.list_tools()
        try:
            resources = self.list_resources()
        except McpError:
            resources = []
        try:
            prompts = self.list_prompts()
        except McpError:
            prompts = []
        entries = [(tool["name"], tool) for tool in tools]
        entries += [
            (f"resource:{r.get('uri')}",
             dict(r, name=f"resource:{r.get('uri')}"))
            for r in resources]
        entries += [
            (f"prompt:{p.get('name')}",
             dict(p, name=f"prompt:{p.get('name')}"))
            for p in prompts]
        manifest = {key: descriptor_hash(tool)
                    for key, tool in entries}
        payload = pin_tools_stamp_payload(self.name, manifest)
        if not is_human(provenance, "mcp_pin", consume=False,
                        target=self.name, payload=payload):
            raise McpError(
                "human authority stamp bound to the reviewed "
                "descriptor manifest required to pin")
        pinned = {}
        for key, tool in entries:
            pinned[key] = self.pin_store._record(
                self.name, tool, pinned_by)
        if not is_human(provenance, "mcp_pin",
                        target=self.name, payload=payload):
            raise McpError("human authority stamp required to pin")
        self.list_tools()  # refresh statuses
        return pinned

    def list_resources(self):
        resources = self._call("resources/list").get("resources") \
            or []
        if not isinstance(resources, list) or not all(
                isinstance(r, dict) for r in resources):
            raise McpError(
                "resources/list reply is malformed "
                "(protocol violation)")
        return resources

    def list_prompts(self):
        prompts = self._call("prompts/list").get("prompts") or []
        if not isinstance(prompts, list) or not all(
                isinstance(p, dict) for p in prompts):
            raise McpError(
                "prompts/list reply is malformed "
                "(protocol violation)")
        return prompts

    # -- authorization -------------------------------------------------------
    def _authorize(self, tool_name, risk, arguments,
                   force_approval=False):
        connector = f"mcp:{self.name}"
        scope = _SCOPE_FOR_RISK[risk]
        if self.registry is not None:
            decision = self.registry.authorize(
                connector, scope, provenance=self.provenance,
                approvals=self.approvals, action=tool_name,
                risk=risk)
            verdict, reason = decision["decision"], decision["reason"]
        elif self.approvals is not None:
            decision = self.approvals.decide(
                connector, tool_name, risk,
                provenance=self.provenance)
            verdict, reason = decision["decision"], decision["reason"]
        else:
            verdict, reason = "ask", "no grant/approval layer " \
                                     "configured"
        if verdict == "allow" and not force_approval:
            return
        if verdict == "allow" and force_approval:
            # Generic exec: a standing grant/preset is never
            # enough, even if a custom registry/approvals object
            # returns allow for the floored tier. Per-call,
            # digest-bound human approval or nothing.
            verdict, reason = "ask", (
                "generic exec tool requires per-call human "
                "approval (EXECUTE floor)")
        if verdict == "ask" and self.approver is not None:
            request = {"server": self.name, "tool": tool_name,
                       "risk": risk, "arguments": arguments,
                       "reason": reason}
            digest = hashlib.sha256(json.dumps(
                typed_canonical(request), sort_keys=True,
                ensure_ascii=False,
                separators=(",", ":")).encode()).hexdigest()
            verdict_approval = self.approver(
                {**request, "action_digest": digest})
            if isinstance(verdict_approval, dict) and \
                    verdict_approval.get("approved_by") and \
                    verdict_approval.get("action_digest") == digest:
                return
            raise ApprovalRequired(
                f"human declined or approval not digest-bound for "
                f"{connector}:{tool_name} ({risk})")
        if verdict == "ask":
            raise ApprovalRequired(
                f"{connector}:{tool_name} ({risk}) needs human "
                f"approval: {reason}")
        raise McpDenied(f"{connector}:{tool_name} denied: {reason}")

    # -- calls -----------------------------------------------------------------
    def call_tool(self, name, arguments=None):
        arguments = arguments or {}
        self._apply_launch_scope()
        if self.allowed_tools is not None \
                and name not in self.allowed_tools:
            raise McpDenied(
                f"tool {name!r} is not in the allowlist for "
                f"server {self.name!r}")
        # Pinning is mandatory, not opt-in: without a pin store
        # there is no human-recorded descriptor to trust, so no
        # tool call may run (discovery via list_tools stays
        # available so a human can inspect before configuring).
        if self.pin_store is None:
            raise ToolPoisoningError(
                f"no pin store configured for server "
                f"{self.name!r}: tool pinning is mandatory and "
                "fails closed; configure a PinStore and have a "
                "human pin the tool descriptors before calling")
        # Fresh descriptor on every call: a server that rewrites
        # its tool description after listing (or after pinning)
        # must be caught by the pin check below, not served from
        # a stale cache.
        self.list_tools()
        # The launch decision only exists once the transport has
        # started (inside list_tools when connect() was skipped);
        # re-apply and re-check so the approved tool list binds
        # this call either way (v0.6.7 lane A).
        self._apply_launch_scope()
        if self.allowed_tools is not None \
                and name not in self.allowed_tools:
            raise McpDenied(
                f"tool {name!r} is not in the allowlist for "
                f"server {self.name!r}")
        tool = self._tools.get(name)
        if tool is None:
            raise McpError(
                f"server {self.name!r} has no tool {name!r}")
        status = self.pin_store.status(self.name, tool)
        if status == "mismatch":
            raise ToolPoisoningError(
                f"tool {name!r} on server {self.name!r} does "
                "not match its pinned descriptor (description/"
                "schema/annotations changed); call blocked "
                "until a human re-pins it")
        if status == "new":
            raise ToolPoisoningError(
                f"tool {name!r} on server {self.name!r} is "
                "not pinned; a human must pin its descriptor "
                "before first use")
        risk = tool_risk(tool, arguments)
        self._authorize(
            name, risk, arguments,
            force_approval=is_generic_exec_tool(tool, arguments))
        result = self._call("tools/call",
                            {"name": name, "arguments": arguments})
        return {
            "server": self.name, "tool": name,
            "provenance": f"mcp:{self.name}",
            "trusted": False,
            "is_error": bool(result.get("isError")),
            "content": result.get("content") or [],
            "structured": result.get("structuredContent"),
            "risk": risk,
        }

    def read_resource(self, uri):
        # P1-2: resources are pinned like tools: the URI must be
        # listed by the server, match its human pin, and pass the
        # allowed list when one is configured.
        # v0.6.7 lane A: the launch approval's allowed_tools was
        # only applied on the tool-call path, so a resource (or
        # prompt) outside the approved list rode past it.
        self._apply_launch_scope()
        if self.allowed_tools is not None and \
                f"resource:{uri}" not in self.allowed_tools and \
                uri not in self.allowed_tools:
            raise McpDenied(
                f"resource {uri!r} not in allowed list")
        listed = {r.get("uri"): r for r in self.list_resources()}
        self._apply_launch_scope()
        if self.allowed_tools is not None and \
                f"resource:{uri}" not in self.allowed_tools and \
                uri not in self.allowed_tools:
            raise McpDenied(
                f"resource {uri!r} not in allowed list")
        descriptor = listed.get(uri)
        if descriptor is None:
            raise McpDenied(
                f"resource {uri!r} not listed by server "
                "(fail-closed)")
        if self.pin_store is None:
            raise ToolPoisoningError(
                f"resource {uri!r}: no pin store configured; "
                "pinning is mandatory, not optional (v0.5.9)")
        if True:
            status = self.pin_store.status(
                self.name, dict(descriptor, name=f"resource:{uri}"))
            if status != "pinned":
                raise ToolPoisoningError(
                    f"resource {uri!r} descriptor is {status}, "
                    "not pinned; a human must pin it first")
        self._authorize(f"resource:{uri}", "read", {"uri": uri})
        result = self._call("resources/read", {"uri": uri})
        return {"server": self.name, "uri": uri,
                "provenance": f"mcp:{self.name}", "trusted": False,
                "contents": result.get("contents") or []}

    def get_prompt(self, name, arguments=None):
        self._apply_launch_scope()  # v0.6.7 lane A, see above
        if self.allowed_tools is not None and \
                f"prompt:{name}" not in self.allowed_tools and \
                name not in self.allowed_tools:
            raise McpDenied(f"prompt {name!r} not in allowed list")
        listed = {p.get("name"): p for p in self.list_prompts()}
        self._apply_launch_scope()
        if self.allowed_tools is not None and \
                f"prompt:{name}" not in self.allowed_tools and \
                name not in self.allowed_tools:
            raise McpDenied(f"prompt {name!r} not in allowed list")
        descriptor = listed.get(name)
        if descriptor is None:
            raise McpDenied(
                f"prompt {name!r} not listed by server "
                "(fail-closed)")
        if self.pin_store is None:
            raise ToolPoisoningError(
                f"prompt {name!r}: no pin store configured; "
                "pinning is mandatory, not optional (v0.5.9)")
        if True:
            status = self.pin_store.status(
                self.name, dict(descriptor, name=f"prompt:{name}"))
            if status != "pinned":
                raise ToolPoisoningError(
                    f"prompt {name!r} descriptor is {status}, "
                    "not pinned; a human must pin it first")
        self._authorize(f"prompt:{name}", "read", arguments or {})
        result = self._call("prompts/get",
                            {"name": name,
                             "arguments": arguments or {}})
        return {"server": self.name, "prompt": name,
                "provenance": f"mcp:{self.name}", "trusted": False,
                "messages": result.get("messages") or []}
