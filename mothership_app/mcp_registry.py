"""MCP server registry for the local app (one owner, one file).

This is the app's single owner of "which MCP servers exist":
the built-in read-only MotherShip evidence server plus custom
servers the human added from the local, token-authenticated UI.
It reuses the existing mothership_mcp machinery instead of
growing a second client: McpClient for initialize + tools/list,
StdioTransport/HttpTransport for the wire, tool_risk for the
risk tier, and PinStore/descriptor_hash for anti-poisoning pins.

Flow is deliberately staged so no step silently grants the next:

- add: a custom server is born disabled and untested. No secret
  value, header, or env-value field is accepted at all, and a
  target that carries a secret shape (URL credentials/query,
  --api-key style argv) is refused, so the registry file and the
  API view never hold a secret. An HTTP server may name one
  ``bearer_env``: the NAME of an environment variable holding
  its bearer token. Only the name is stored; the value is read
  from the process environment at connect time by the existing
  HttpTransport (which refuses to call when it is unset, sends
  it only as the Authorization header to that server's URL, and
  keeps the existing https/egress/DNS-pin policy).
- test: initialize + tools/list only, never tools/call. A stdio
  test spawns exactly the command the human typed, one shot:
  the launch needs a human stamp bound to the exact launch
  descriptor plus a digest-bound approver verdict, and no
  persistent launch approval is recorded. Descriptors are
  stored for review; a descriptor that no longer matches its
  pin is reported, never silently re-pinned.
- toggle on: the human act after reviewing the tested tools.
  That is when unpinned descriptors are pinned into PinStore
  (one bound human stamp per descriptor). Toggling on before
  any test is allowed but pins nothing; a future tool-call lane
  still fails closed on the mandatory PinStore check.
- needs_reapprove: a descriptor that no longer matches its pin
  is never re-pinned by test or toggle. The server is
  auto-disabled, its tool scopes are cleared, toggle-on and
  tool-call authorization refuse with needs_reapprove, and
  only the explicit reapprove act (after reviewing the new
  descriptor hash shown per tool) records the new pin. The
  server stays disabled until a separate toggle-on.
- per-tool scope: persisted least-privilege enablement per
  tool. Read-risk tools default on, every other risk defaults
  off until the human enables that tool, and enabling a scope
  requires a pinned descriptor. A descriptor change resets
  scopes to the defaults (all off while needs_reapprove).
- call: tools/call runs only through ``call_tool`` here, which
  re-checks enabled/scope/pin/quota (``authorize_tool_call``),
  builds the client through the same transport owner as test,
  and requires a digest-bound approver verdict from the app
  layer (the hash-bound approval card) before the client will
  issue the call. The registry itself never approves: no
  approver, no call. Result receipts are audited secret-free.
- quota + audit: tests and tool-call authorizations are
  rate-limited per server over a rolling window (persisted
  event stamps, bounded), and every registry act appends one
  secret-free line to mcp-audit.jsonl under the home (bounded:
  one rotated generation). Targets, commands, URLs, and tool
  descriptions never enter the audit log.
- remove: custom servers only. The default evidence server can
  be toggled but never removed.

Persistence: one JSON file under the MotherShip home, written
atomically (same-dir temp + fsync + os.replace) under an
in-process lock plus the portable cross-process file lock, so
there is exactly one writer at a time. A corrupt registry file
fails closed with an honest error instead of being overwritten.

Honest residuals: the registry file itself is plain JSON in the
user's own home (it holds no secrets by construction); pins of
a removed server stay orphaned in PinStore keyed by its unique
id, so they can never bless a different server; the stdio
launch-descriptor hash (existing launch.py) runs before spawn
and is not bounded by the per-request timeout.
"""
import hashlib
import json
import os
import pathlib
import re
import secrets
import shlex
import threading
import time
import urllib.parse

from mothership_mcp.client import (
    ApprovalRequired, HttpTransport, McpClient, McpError,
    PinStore, StdioTransport, ToolPoisoningError,
    launch_authorize_stamp_payload, pin_stamp_payload, tool_risk)
from mothership_mcp.evidence import (
    build_evidence_server, evidence_paths_from_home)
from mothership_mcp.launch import descriptor_digest, server_descriptor
from mothership_mcp.protocol import descriptor_hash
from mothership_portable_lock import flock_exclusive

DEFAULT_ID = "mothership-evidence"
DEFAULT_NAME = "MotherShip Evidence"
REGISTRY_FILE = "mcp-servers.json"
PIN_FILE = "mcp-pins.json"
MAX_SERVERS = 50
MAX_NAME = 80
MAX_TARGET = 2000
MAX_TOOLS = 200
MAX_DESCRIPTION = 500
MAX_DESCRIPTOR_BYTES = 64 * 1024
# Per JSON-RPC request; initialize + list only. 10 s, not 5:
# initialize includes the cold spawn, and on a slow Windows
# box a Python MCP server can need >5 s to first answer
# (reaudit v0.10.14: probe timed out, tools stayed empty,
# and the next scope toggle masked it as unknown tool).
TEST_TIMEOUT = 10
CALL_TIMEOUT = 15  # per JSON-RPC request on a tools/call
MAX_CALL_ARGUMENT_BYTES = 64 * 1024
MAX_CATALOGUE_TOOLS = 50
AUDIT_FILE = "mcp-audit.jsonl"
AUDIT_MAX_BYTES = 256 * 1024  # plus one rotated generation
TEST_QUOTA = 10   # tests per server per TEST_WINDOW seconds
TEST_WINDOW = 60
CALL_QUOTA = 60   # authorized calls per server per window
CALL_WINDOW = 60

_CREATE_FIELDS = {"name", "transport", "command", "url",
                  "bearer_env"}
# An env-var NAME only (never a value): letters/digits/underscore.
_BEARER_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
# argv shapes that would smuggle a secret into the stored target.
_SECRET_ARGV = re.compile(
    r"(?i)^--?(api[-_]?key|token|secret|password|passwd|auth|"
    r"credential|access[-_]?key|private[-_]?key)(=|$)")
_SECRET_ASSIGN = re.compile(
    r"(?i)^[A-Za-z_][A-Za-z0-9_]*"
    r"(token|secret|password|passwd|api[-_]?key|credential)"
    r"[A-Za-z0-9_]*=")
_BEARER_SHAPE = re.compile(
    r"(?i)(authorization\s*:\s*bearer\s+|\bbearer\s+)"
    r"[A-Za-z0-9\-._~+/]+=*")
# Audit v0.10.23 #11: segment-aware names. --auth-token,
# --client-secret, TOKEN=, API_KEY= slipped the exact-name
# regexes; --tokenizer / MONKEY= / --token-file must not.
_SECRET_FLAG_TAIL = {"token", "secret", "password", "passwd",
                     "credential", "credentials", "auth",
                     "bearer", "key"}
_SECRET_ASSIGN_SEG = {"TOKEN", "SECRET", "PASSWORD", "PASSWD",
                      "CREDENTIAL", "CREDENTIALS", "AUTH",
                      "BEARER", "APIKEY"}
_PROVIDER_SECRET = re.compile(
    r"(sk-[A-Za-z0-9_-]{8,}|ghp_[A-Za-z0-9]{8,}|"
    r"AKIA[A-Z0-9]{12,}|xox[baprs]-[A-Za-z0-9-]{8,}|"
    r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\."
    r"[A-Za-z0-9_-]{4,})")
_AUTH_HEADER = re.compile(r"(?i)authorization\s*[:=]")


def _secret_argv_token(tok):
    if _AUTH_HEADER.search(tok) or _BEARER_SHAPE.search(tok) \
            or _PROVIDER_SECRET.search(tok):
        return True
    if tok.startswith("-"):
        name = tok.lstrip("-").split("=", 1)[0].lower()
        segs = [s for s in re.split(r"[-_]", name) if s]
        if segs and segs[-1] in _SECRET_FLAG_TAIL:
            return True
        return any(segs[i:i + 2] in (["api", "key"],
                                     ["access", "key"],
                                     ["private", "key"])
                   for i in range(len(segs) - 1))
    if "=" in tok:
        name = tok.split("=", 1)[0]
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name):
            segs = name.upper().split("_")
            if any(s in _SECRET_ASSIGN_SEG for s in segs):
                return True
            return any(segs[i:i + 2] == ["API", "KEY"]
                       for i in range(len(segs) - 1))
    return False


class McpRegistryError(ValueError):
    """Registry refusal with an HTTP status for the app layer."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def split_command(command):
    """Split a user command line into argv, never a shell line.

    POSIX shlex eats backslashes, mangling Windows paths
    (C:\\Users\\me\\python.exe); on nt split non-POSIX and strip
    one layer of surrounding quotes, the same fix the workspace
    terminal and CLI parsers already use.
    """
    try:
        if os.name == "nt":
            return [tok[1:-1] if len(tok) >= 2
                    and tok[0] == tok[-1] and tok[0] in "\"'"
                    else tok
                    for tok in shlex.split(command, posix=False)]
        return shlex.split(command)
    except ValueError as exc:
        raise McpRegistryError(
            f"cannot parse command: {exc}; quote paths that "
            "contain spaces") from None


def _clean_error(exc):
    """Honest, bounded error text: no traceback, no secret shape."""
    text = str(exc) or type(exc).__name__
    text = _BEARER_SHAPE.sub(r"\1<redacted>", text)
    text = "".join(c if ord(c) >= 32 and ord(c) != 127 else " "
                   for c in text).strip()
    return text[:240] or type(exc).__name__


def arguments_hash(arguments):
    """Canonical sha256 of one tools/call argument object.

    The one owner of this hash: the approval card binds it,
    the approver verdict re-checks it, and the Proof receipt
    records it, so all three name the exact same call."""
    return hashlib.sha256(json.dumps(
        arguments, sort_keys=True, ensure_ascii=False,
        separators=(",", ":")).encode()).hexdigest()


def _validate_name(name):
    if not isinstance(name, str) or not name.strip():
        raise McpRegistryError("server name is required")
    name = name.strip()
    if len(name) > MAX_NAME or any(
            ord(c) < 32 or ord(c) == 127 for c in name):
        raise McpRegistryError(
            f"server name must be 1..{MAX_NAME} printable chars")
    return name


def _validate_command(command):
    if not isinstance(command, str) or not command.strip():
        raise McpRegistryError(
            "stdio transport needs a non-empty command")
    command = command.strip()
    if len(command) > MAX_TARGET or "\x00" in command:
        raise McpRegistryError("command is too long")
    argv = split_command(command)
    if not argv or not argv[0]:
        raise McpRegistryError(
            "stdio transport needs a non-empty command")
    for tok in argv:
        if _secret_argv_token(tok):
            raise McpRegistryError(
                "command must not carry a secret argument; "
                "secrets are not stored in the MCP registry")
    return command


def _validate_url(url):
    if not isinstance(url, str) or not url.strip():
        raise McpRegistryError("http transport needs a url")
    url = url.strip()
    if len(url) > MAX_TARGET or any(
            ord(c) <= 32 or ord(c) == 127 for c in url):
        raise McpRegistryError("url is not valid")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") \
            or not parsed.hostname:
        raise McpRegistryError("url must be http(s) with a host")
    if _PROVIDER_SECRET.search(parsed.path or ""):
        raise McpRegistryError(
            "url path carries a secret-shaped value; secrets "
            "are not stored in the MCP registry")
    if parsed.username or parsed.password or parsed.query \
            or parsed.fragment:
        raise McpRegistryError(
            "url must not carry credentials, a query string, or "
            "a fragment; secrets are not stored in the MCP "
            "registry")
    try:
        parsed.port
    except ValueError:
        raise McpRegistryError("url port is not valid") from None
    return url


class _InProcessTransport:
    """McpClient transport over McpServer.handle: the default
    evidence server is tested in-process, no new process."""

    def __init__(self, server):
        self._server = server
        self.notifications = []

    def request(self, message, timeout=TEST_TIMEOUT):
        return self._server.handle(message)

    def send(self, message):
        self._server.handle(message)

    def close(self):
        pass


class _BoundedHttpTransport(HttpTransport):
    """HttpTransport.send hardcodes a 30s notification post; the
    registry keeps every request (notification included) inside
    the caller's per-request timeout."""

    send_timeout = TEST_TIMEOUT

    def send(self, message):
        self._post(message, timeout=self.send_timeout)


class McpRegistry:
    """Persistent MCP server list; see module docstring.

    ``stamp_factory(scope, payload, target)`` mints the human
    stamps the launch/pin gates require. The app layer supplies
    it only after token auth (the token is the human-act
    evidence for this local surface); the registry never mints
    authority on its own.
    """

    def __init__(self, home):
        self.home = pathlib.Path(home).expanduser()
        self.path = self.home / REGISTRY_FILE
        self.pin_path = self.home / PIN_FILE
        self._lock = threading.RLock()
        self._testing = set()

    # -- persistence: one writer, atomic replace -------------------
    def _default_entry(self):
        return {
            "id": DEFAULT_ID, "name": DEFAULT_NAME,
            "kind": "default", "transport": "stdio",
            "target": "built-in evidence server "
                      "(in-process, read-only)",
            "enabled": True, "status": "untested",
            "tools": [], "descriptors": []}

    def _load(self):
        if not self.path.exists():
            return {"version": 1,
                    "servers": [self._default_entry()]}
        try:
            data = json.loads(
                self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise McpRegistryError(
                f"MCP registry file is unreadable ({_clean_error(exc)}); "
                "refusing to overwrite it", status=500) from None
        servers = data.get("servers") if isinstance(data, dict) \
            else None
        if not isinstance(servers, list) or not all(
                isinstance(s, dict)
                and isinstance(s.get("id"), str)
                and isinstance(s.get("name"), str)
                for s in servers):
            raise McpRegistryError(
                "MCP registry file has an unexpected shape; "
                "refusing to overwrite it", status=500)
        ids = [s["id"] for s in servers]
        names = [s["name"].lower() for s in servers]
        if len(set(ids)) != len(ids) \
                or len(set(names)) != len(names):
            raise McpRegistryError(
                "MCP registry file lists a server twice; "
                "refusing to guess", status=500)
        for entry in servers:
            for key in ("tools", "descriptors"):
                value = entry.get(key)
                if value is not None and (
                        not isinstance(value, list) or not all(
                            isinstance(item, dict)
                            and isinstance(item.get("name"), str)
                            for item in value)):
                    raise McpRegistryError(
                        "MCP registry file has malformed "
                        f"{key}; refusing to guess", status=500)
        for entry in servers:
            bearer_env = entry.get("bearer_env")
            if bearer_env is not None and (
                    entry.get("transport") != "http"
                    or not isinstance(bearer_env, str)
                    or not _BEARER_ENV_NAME.match(bearer_env)):
                raise McpRegistryError(
                    "MCP registry file has a malformed "
                    "bearer_env; refusing to guess", status=500)
        for entry in servers:
            scope = entry.get("tool_scope")
            if scope is not None and (
                    not isinstance(scope, dict) or not all(
                        isinstance(k, str)
                        and isinstance(v, bool)
                        for k, v in scope.items())):
                raise McpRegistryError(
                    "MCP registry file has malformed "
                    "tool_scope; refusing to guess", status=500)
            for key in ("test_events", "call_events"):
                value = entry.get(key)
                if value is not None and (
                        not isinstance(value, list) or not all(
                            isinstance(v, (int, float))
                            and not isinstance(v, bool)
                            for v in value)):
                    raise McpRegistryError(
                        "MCP registry file has malformed "
                        f"{key}; refusing to guess", status=500)
        if DEFAULT_ID not in ids:
            servers.insert(0, self._default_entry())
        return {"version": 1, "servers": servers}

    def _save(self, data):
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(
            f".mcp-servers-{os.getpid()}-"
            f"{secrets.token_hex(4)}.tmp")
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT
                         | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8",
                           newline="\n") as handle:
                json.dump(data, handle, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        if os.name != "nt":
            try:
                dir_fd = os.open(self.home, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass

    def _mutate(self, fn):
        """fn(data) -> result; reload + save under both locks."""
        with self._lock:
            self.home.mkdir(parents=True, exist_ok=True)
            lock_fd = os.open(
                self.home / ".mcp-servers.lock",
                os.O_CREAT | os.O_RDWR, 0o600)
            try:
                flock_exclusive(lock_fd)
                data = self._load()
                result = fn(data)
                self._save(data)
                return result
            except McpRegistryError:
                raise
            except OSError as exc:
                raise McpRegistryError(
                    f"MCP registry could not be written "
                    f"({_clean_error(exc)})",
                    status=500) from None
            finally:
                os.close(lock_fd)

    def _read(self):
        with self._lock:
            return self._load()

    # -- central audit log: append-only, bounded, secret-free ------
    def _audit(self, event, server_id=None, tool=None,
               descriptor=None, detail=None):
        """One JSON line per registry act. Only fixed-vocabulary
        fields: never target/command/url/description/secret."""
        record = {"ts": round(time.time(), 3), "event": event}
        if server_id is not None:
            record["server_id"] = str(server_id)[:80]
        if tool is not None:
            record["tool"] = str(tool)[:80]
        if descriptor:
            record["descriptor_hash"] = str(descriptor)[:16]
        if detail is not None:
            record["detail"] = str(detail)[:80]
        line = json.dumps(record, sort_keys=True) + "\n"
        path = self.home / AUDIT_FILE
        with self._lock:
            self.home.mkdir(parents=True, exist_ok=True)
            try:
                if path.exists() and path.stat().st_size \
                        > AUDIT_MAX_BYTES:
                    os.replace(path, path.with_name(
                        AUDIT_FILE + ".1"))
                fd = os.open(
                    path, os.O_WRONLY | os.O_CREAT | os.O_APPEND
                    | getattr(os, "O_NOFOLLOW", 0), 0o600)
                try:
                    os.write(fd, line.encode())
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError as exc:
                raise McpRegistryError(
                    f"MCP audit log could not be written "
                    f"({_clean_error(exc)})",
                    status=500) from None

    def _pin_status(self, server_id, descriptor):
        """pinned | unpinned | needs_reapprove for one descriptor.
        An unreadable pin store fails closed as needs_reapprove."""
        if descriptor is None:
            return "unpinned"
        try:
            state = PinStore(self.pin_path).status(
                server_id, descriptor)
        except Exception:
            return "needs_reapprove"
        return {"pinned": "pinned", "new": "unpinned"}.get(
            state, "needs_reapprove")

    @staticmethod
    def _default_scope(tool, pin_status):
        return pin_status != "needs_reapprove" \
            and tool.get("risk") == "read"

    # -- views ------------------------------------------------------
    def _view(self, entry):
        descriptors = {d["name"]: d for d in
                       entry.get("descriptors") or []}
        scope = entry.get("tool_scope") or {}
        tools = []
        for tool in entry.get("tools") or []:
            descriptor = descriptors.get(tool["name"])
            pin_status = self._pin_status(
                entry["id"], descriptor)
            tools.append({
                "name": tool["name"],
                "description": tool.get("description", ""),
                "risk": tool.get("risk", "write"),
                "descriptor_hash": descriptor_hash(descriptor)
                if descriptor is not None else None,
                "pin_status": pin_status,
                "scope_enabled": bool(scope[tool["name"]])
                if tool["name"] in scope
                else self._default_scope(tool, pin_status)})
        return {
            "id": entry["id"], "name": entry["name"],
            "kind": entry.get("kind", "custom"),
            "transport": entry.get("transport", "stdio"),
            "target": entry.get("target", ""),
            # Env-var NAME only, never a value (see add_server).
            "bearer_env": entry.get("bearer_env"),
            "enabled": bool(entry.get("enabled")),
            "status": entry.get("status", "untested"),
            "tools": tools}

    @staticmethod
    def _find(data, server_id):
        for entry in data["servers"]:
            if entry["id"] == server_id:
                return entry
        raise McpRegistryError(
            f"unknown MCP server {server_id!r}", status=404)

    def list_servers(self):
        data = self._read()
        return {"servers": [self._view(s)
                            for s in data["servers"]]}

    # -- add / toggle / remove --------------------------------------
    def add_server(self, body):
        if not isinstance(body, dict):
            raise McpRegistryError("server object required")
        unknown = sorted(set(body) - _CREATE_FIELDS)
        if unknown:
            raise McpRegistryError(
                "unsupported field(s): " + ", ".join(unknown)
                + "; secret values are never accepted "
                  "(bearer_env names an env var only)")
        name = _validate_name(body.get("name"))
        bearer_env = body.get("bearer_env")
        if bearer_env is not None and (
                not isinstance(bearer_env, str)
                or not _BEARER_ENV_NAME.match(bearer_env)):
            raise McpRegistryError(
                "bearer_env must be an environment variable "
                "NAME (letters, digits, underscore), never "
                "the token value itself")
        transport = body.get("transport")
        if transport not in ("stdio", "http"):
            raise McpRegistryError(
                "transport must be 'stdio' or 'http'")
        if transport == "stdio":
            if bearer_env is not None:
                raise McpRegistryError(
                    "bearer_env is for http transport only; "
                    "a stdio server reads its own environment")
            if body.get("url") is not None:
                raise McpRegistryError(
                    "stdio transport takes command, not url")
            target = _validate_command(body.get("command"))
        else:
            if body.get("command") is not None:
                raise McpRegistryError(
                    "http transport takes url, not command")
            target = _validate_url(body.get("url"))

        def fn(data):
            if len(data["servers"]) >= MAX_SERVERS:
                raise McpRegistryError(
                    f"MCP registry is full ({MAX_SERVERS} servers)",
                    status=409)
            if any(s["name"].lower() == name.lower()
                   for s in data["servers"]):
                raise McpRegistryError(
                    f"an MCP server named {name!r} already exists",
                    status=409)
            entry = {
                "id": "mcp_" + secrets.token_hex(6),
                "name": name, "kind": "custom",
                "transport": transport, "target": target,
                "bearer_env": bearer_env,
                "enabled": False, "status": "untested",
                "tools": [], "descriptors": []}
            data["servers"].append(entry)
            return self._view(entry)
        view = self._mutate(fn)
        self._audit("server_added", view["id"],
                    detail=view["transport"])
        return view

    def toggle_server(self, server_id, body, stamp_factory):
        if not isinstance(body, dict) \
                or set(body) != {"enabled"} \
                or not isinstance(body["enabled"], bool):
            raise McpRegistryError(
                "toggle needs exactly {enabled: true|false}")
        enabled = body["enabled"]
        entry = self._find(self._read(), server_id)
        if enabled:
            changed = [
                tool for tool in entry.get("descriptors") or []
                if self._pin_status(server_id, tool)
                == "needs_reapprove"]
            if changed:
                self._audit(
                    "toggle_blocked_needs_reapprove", server_id,
                    tool=changed[0]["name"],
                    descriptor=descriptor_hash(changed[0]))
                raise McpRegistryError(
                    "needs_reapprove: a tool descriptor "
                    "changed since its pin; review the new "
                    "descriptor hash and re-approve explicitly "
                    "before enabling", status=409)
        manifest = None
        if enabled and entry.get("descriptors"):
            # Enabling after a test is the human review act:
            # pin exactly the descriptors that were listed.
            # A changed descriptor is re-pinned only here,
            # never by test itself.
            manifest = {tool["name"]: descriptor_hash(tool)
                        for tool in entry["descriptors"]}
            pins = PinStore(self.pin_path)
            try:
                for tool in entry["descriptors"]:
                    pins.pin(
                        server_id, tool, pinned_by="local-ui",
                        provenance=stamp_factory(
                            "mcp_pin",
                            pin_stamp_payload(
                                server_id, tool["name"],
                                descriptor_hash(tool)),
                            f"{server_id}::{tool['name']}"))
            except McpRegistryError:
                raise
            except Exception as exc:
                raise McpRegistryError(
                    f"could not pin tool descriptors: "
                    f"{_clean_error(exc)}",
                    status=409) from None

        def fn(data):
            current = self._find(data, server_id)
            if manifest is not None and manifest != {
                    tool["name"]: descriptor_hash(tool)
                    for tool in current.get("descriptors")
                    or []}:
                # A test landed new descriptors while pinning:
                # the human reviewed the old list, so enabling
                # now would bless an unreviewed one. Refuse.
                raise McpRegistryError(
                    "tools changed while enabling; review "
                    "the new list and toggle again", status=409)
            current["enabled"] = enabled
            if enabled and current.get("descriptors") \
                    and not str(current.get("status", "")
                                ).startswith("error"):
                current["status"] = "ok"
                # Persist least-privilege defaults for tools
                # the human has not scoped explicitly: read
                # on, write and above off.
                scope = dict(current.get("tool_scope") or {})
                for tool in current.get("tools") or []:
                    scope.setdefault(
                        tool["name"],
                        tool.get("risk") == "read")
                current["tool_scope"] = scope
            return self._view(current)
        view = self._mutate(fn)
        self._audit("server_toggled", server_id,
                    detail="enabled" if enabled else "disabled")
        return view

    def reapprove_server(self, server_id, stamp_factory):
        """Explicit human re-pin after descriptor review.

        The only path that replaces a pin. Resets tool scopes
        to least-privilege defaults and leaves the server
        disabled; enabling is a separate toggle act."""
        entry = self._find(self._read(), server_id)
        descriptors = entry.get("descriptors") or []
        if not descriptors:
            raise McpRegistryError(
                "nothing to re-approve: test the server first "
                "so its tools are listed", status=409)
        manifest = {tool["name"]: descriptor_hash(tool)
                    for tool in descriptors}
        pins = PinStore(self.pin_path)
        try:
            for tool in descriptors:
                pins.pin(
                    server_id, tool, pinned_by="local-ui",
                    provenance=stamp_factory(
                        "mcp_pin",
                        pin_stamp_payload(
                            server_id, tool["name"],
                            descriptor_hash(tool)),
                        f"{server_id}::{tool['name']}"))
        except McpRegistryError:
            raise
        except Exception as exc:
            raise McpRegistryError(
                f"could not re-pin tool descriptors: "
                f"{_clean_error(exc)}", status=409) from None

        def fn(data):
            current = self._find(data, server_id)
            if manifest != {
                    tool["name"]: descriptor_hash(tool)
                    for tool in current.get("descriptors")
                    or []}:
                raise McpRegistryError(
                    "tools changed while re-approving; review "
                    "the new list and re-approve again",
                    status=409)
            current["status"] = "ok"
            current["tool_scope"] = {
                tool["name"]: tool.get("risk") == "read"
                for tool in current.get("tools") or []}
            return self._view(current)
        view = self._mutate(fn)
        for tool in view["tools"]:
            self._audit("descriptor_reapproved", server_id,
                        tool=tool["name"],
                        descriptor=tool["descriptor_hash"])
        return view

    def set_tool_scope(self, server_id, body):
        """Persist one tool's scope. Enabling requires a pinned
        descriptor; disabling is always allowed."""
        if not isinstance(body, dict) \
                or set(body) != {"tool", "enabled"} \
                or not isinstance(body["tool"], str) \
                or not body["tool"] \
                or not isinstance(body["enabled"], bool):
            raise McpRegistryError(
                "tool scope needs exactly "
                "{tool: name, enabled: true|false}")
        tool_name, enabled = body["tool"], body["enabled"]

        def fn(data):
            current = self._find(data, server_id)
            tools = {t["name"]: t
                     for t in current.get("tools") or []}
            if tool_name not in tools:
                # Name the recorded status: after a failed
                # probe the tool list is empty because the
                # test errored, not because nobody tested,
                # and "test it first" alone hides that.
                raise McpRegistryError(
                    f"unknown tool {tool_name!r} on this "
                    "server; test it first (server status: "
                    f"{current.get('status') or 'untested'})",
                    status=404)
            descriptor = next(
                (d for d in current.get("descriptors") or []
                 if d["name"] == tool_name), None)
            pin_status = self._pin_status(
                server_id, descriptor)
            if enabled and pin_status != "pinned":
                raise McpRegistryError(
                    f"{pin_status}: tool {tool_name!r} cannot "
                    "be scoped on until its descriptor is "
                    "pinned by an explicit human act",
                    status=409)
            scope = dict(current.get("tool_scope") or {})
            scope[tool_name] = enabled
            current["tool_scope"] = scope
            return self._view(current), descriptor
        view, descriptor = self._mutate(fn)
        self._audit("tool_scope_changed", server_id,
                    tool=tool_name,
                    descriptor=descriptor_hash(descriptor)
                    if descriptor is not None else None,
                    detail="enabled" if enabled else "disabled")
        return view

    def _gate_tool_call(self, current, server_id, tool_name,
                        now, consume):
        """Enabled/scope/pin/quota gate over one entry.

        ``consume`` records the call against the quota (the
        execution path); without it this is a read-only check
        (the approval-card mint path), which still refuses
        when the quota is already full so a card is never
        minted for a call that cannot run."""
        if not current.get("enabled"):
            raise McpRegistryError(
                "server is disabled; tool calls are "
                "refused", status=409)
        tools = {t["name"]: t
                 for t in current.get("tools") or []}
        if tool_name not in tools:
            raise McpRegistryError(
                f"unknown tool {tool_name!r}", status=404)
        descriptor = next(
            (d for d in current.get("descriptors") or []
             if d["name"] == tool_name), None)
        pin_status = self._pin_status(server_id, descriptor)
        if pin_status != "pinned":
            raise McpRegistryError(
                f"{pin_status}: descriptor is not pinned "
                "as reviewed; tool call refused",
                status=409)
        scope = current.get("tool_scope") or {}
        scoped = bool(scope[tool_name]) \
            if tool_name in scope else \
            tools[tool_name].get("risk") == "read"
        if not scoped:
            raise McpRegistryError(
                f"tool {tool_name!r} is scoped off; a "
                "human must enable its scope first",
                status=409)
        events = [t for t in
                  current.get("call_events") or []
                  if now - t < CALL_WINDOW]
        if len(events) >= CALL_QUOTA:
            if consume:
                current["call_events"] = events
            raise McpRegistryError(
                f"call quota exceeded ({CALL_QUOTA} per "
                f"{CALL_WINDOW}s for this server)",
                status=429)
        if consume:
            events.append(now)
            current["call_events"] = events[-CALL_QUOTA:]
        return {
            "server_id": server_id, "tool": tool_name,
            "risk": tools[tool_name].get("risk", "write"),
            "descriptor_hash": descriptor_hash(descriptor),
            "pin_status": pin_status,
            "scope_enabled": True}

    def check_tool_call(self, server_id, tool_name):
        """Read-only gate for minting an approval card.

        Executes nothing, consumes no quota, writes no
        audit line: the card mint is not an authorization."""
        if not isinstance(tool_name, str) or not tool_name:
            raise McpRegistryError("tool name is required")
        current = self._find(self._read(), server_id)
        return self._gate_tool_call(
            current, server_id, tool_name, time.time(),
            consume=False)

    def authorize_tool_call(self, server_id, tool_name):
        """Gate the tools/call lane must pass: server
        enabled, tool known, scope on, descriptor pinned, and
        inside the per-server call quota. Consumes one quota
        slot; executes nothing by itself."""
        if not isinstance(tool_name, str) or not tool_name:
            raise McpRegistryError("tool name is required")
        now = time.time()

        def fn(data):
            current = self._find(data, server_id)
            return self._gate_tool_call(
                current, server_id, tool_name, now,
                consume=True)
        try:
            result = self._mutate(fn)
        except McpRegistryError as exc:
            try:
                self._audit("tool_call_denied", server_id,
                            tool=tool_name,
                            detail=f"status_{exc.status}")
            except McpRegistryError:
                pass  # denial stands even if the log failed
            raise
        self._audit("tool_call_authorized", server_id,
                    tool=tool_name,
                    descriptor=result["descriptor_hash"])
        return result

    def catalogue(self):
        """Callable tools for the chat prompt: enabled
        server, scope on, descriptor pinned. Descriptions
        and schemas are untrusted server text; the caller
        fences them as data. Capped, least-privilege only."""
        out = []
        for entry in self._read()["servers"]:
            if not entry.get("enabled"):
                continue
            view = self._view(entry)
            descriptors = {d["name"]: d for d in
                           entry.get("descriptors") or []}
            for tool in view["tools"]:
                if not tool["scope_enabled"] or \
                        tool["pin_status"] != "pinned":
                    continue
                schema = (descriptors.get(tool["name"])
                          or {}).get("inputSchema") or {}
                if len(json.dumps(schema).encode()) > 2000:
                    schema = {"type": "object",
                              "note": "schema too large to "
                                      "list; properties: "
                                      + ", ".join(sorted(
                                          (schema.get(
                                              "properties")
                                           or {}).keys())[:20])}
                out.append({
                    "server_id": entry["id"],
                    "server_name": entry["name"],
                    "tool": tool["name"],
                    "description": tool["description"],
                    "risk": tool["risk"],
                    "descriptor_hash":
                        tool["descriptor_hash"],
                    "input_schema": schema})
                if len(out) >= MAX_CATALOGUE_TOOLS:
                    return out
        return out

    def call_tool(self, server_id, tool_name, arguments,
                  stamp_factory, approver):
        """Run ONE tools/call behind every gate.

        Order: argument shape, registry gate (quota
        consumed), client through the same transport owner
        as test, fresh descriptor pin check inside the
        client, digest-bound approver verdict (the app's
        hash-bound approval card), then the wire call.
        ``approver`` is mandatory: without a human verdict
        bound to this exact call, nothing runs."""
        if not isinstance(arguments, dict):
            raise McpRegistryError(
                "tool arguments must be a JSON object")
        try:
            raw = json.dumps(arguments, ensure_ascii=False,
                             allow_nan=False).encode()
        except (TypeError, ValueError):
            raise McpRegistryError(
                "tool arguments must be JSON values") from None
        if len(raw) > MAX_CALL_ARGUMENT_BYTES:
            raise McpRegistryError(
                f"tool arguments exceed "
                f"{MAX_CALL_ARGUMENT_BYTES} bytes",
                status=413)
        if approver is None:
            raise McpRegistryError(
                "tools/call requires a hash-bound human "
                "approval verdict; none was supplied, "
                "nothing ran", status=403)
        gate = self.authorize_tool_call(server_id, tool_name)
        entry = dict(self._find(self._read(), server_id))
        client = self._client_for(
            entry, stamp_factory, approver=approver,
            timeout=CALL_TIMEOUT)
        try:
            client.connect()
            result = client.call_tool(tool_name, arguments)
        except ApprovalRequired as exc:
            self._audit("tool_call_denied", server_id,
                        tool=tool_name, detail="approval")
            raise McpRegistryError(
                _clean_error(exc), status=403) from None
        except ToolPoisoningError as exc:
            self._audit("tool_call_denied", server_id,
                        tool=tool_name, detail="pin")
            raise McpRegistryError(
                _clean_error(exc), status=409) from None
        except McpRegistryError:
            raise
        except Exception as exc:
            try:
                self._audit("tool_call_failed", server_id,
                            tool=tool_name, detail="error")
            except McpRegistryError:
                pass  # failure refusal stands if log failed
            raise McpRegistryError(
                f"tools/call failed: {_clean_error(exc)}",
                status=502) from None
        finally:
            client.close()
        result = dict(result)
        result["descriptor_hash"] = gate["descriptor_hash"]
        result["arguments_hash"] = arguments_hash(arguments)
        self._audit(
            "tool_called", server_id, tool=tool_name,
            descriptor=gate["descriptor_hash"],
            detail="is_error" if result.get("is_error")
            else "ok")
        return result

    def remove_server(self, server_id):
        def fn(data):
            entry = self._find(data, server_id)
            if entry.get("kind") == "default":
                raise McpRegistryError(
                    "the default MotherShip evidence server "
                    "cannot be removed (toggle it off instead)",
                    status=409)
            data["servers"] = [
                s for s in data["servers"]
                if s["id"] != server_id]
            return {"removed": server_id}
        result = self._mutate(fn)
        self._audit("server_removed", server_id)
        return result

    # -- test: initialize + tools/list only --------------------------
    def test_server(self, server_id, stamp_factory):
        snapshot = dict(self._find(self._read(), server_id))
        now = time.time()

        def quota_fn(data):
            current = self._find(data, server_id)
            events = [t for t in
                      current.get("test_events") or []
                      if now - t < TEST_WINDOW]
            if len(events) >= TEST_QUOTA:
                current["test_events"] = events
                raise McpRegistryError(
                    f"test quota exceeded ({TEST_QUOTA} per "
                    f"{TEST_WINDOW}s for this server)",
                    status=429)
            events.append(now)
            current["test_events"] = events[-TEST_QUOTA:]
        try:
            self._mutate(quota_fn)
        except McpRegistryError as exc:
            if exc.status == 429:
                try:
                    self._audit("test_quota_exceeded",
                                server_id)
                except McpRegistryError:
                    pass  # quota refusal stands even if log failed
            raise
        with self._lock:
            if server_id in self._testing:
                raise McpRegistryError(
                    "that server is already being tested",
                    status=409)
            self._testing.add(server_id)
        try:
            tools, descriptors, status = self._probe(
                snapshot, stamp_factory)
        except Exception as exc:  # honest status, no traceback
            tools = descriptors = None
            status = f"error: {_clean_error(exc)}"
        finally:
            with self._lock:
                self._testing.discard(server_id)

        def fn(data):
            current = self._find(data, server_id)
            if current.get("transport") != snapshot.get(
                    "transport") or current.get(
                    "target") != snapshot.get("target") \
                    or current.get("bearer_env") != snapshot.get(
                        "bearer_env"):
                raise McpRegistryError(
                    "server changed during the test; "
                    "test it again", status=409)
            current["status"] = status
            if tools is not None:
                prev_hashes = {
                    d["name"]: descriptor_hash(d)
                    for d in current.get("descriptors") or []}
                prev_scope = current.get("tool_scope") or {}
                scope = {}
                for tool, descriptor in zip(tools, descriptors):
                    pin_status = self._pin_status(
                        server_id, descriptor)
                    if pin_status == "needs_reapprove":
                        scope[tool["name"]] = False
                    elif prev_hashes.get(tool["name"]) == \
                            descriptor_hash(descriptor) \
                            and tool["name"] in prev_scope:
                        scope[tool["name"]] = bool(
                            prev_scope[tool["name"]])
                    else:
                        scope[tool["name"]] = \
                            tool.get("risk") == "read"
                current["tools"] = tools
                current["descriptors"] = descriptors
                current["tool_scope"] = scope
                current["tested_at"] = time.time()
                if status.startswith("needs_reapprove"):
                    # A changed descriptor revokes the enable
                    # until a human re-approves the new hash.
                    current["enabled"] = False
            return self._view(current)
        view = self._mutate(fn)
        detail = ("needs_reapprove"
                  if status.startswith("needs_reapprove")
                  else "error" if status.startswith("error")
                  else "ok")
        self._audit("server_tested", server_id, detail=detail)
        return view

    def _client_for(self, entry, stamp_factory,
                    approver=None, timeout=TEST_TIMEOUT):
        """The one transport/client owner for test and call.

        Stdio launch keeps its stamp-bound launch approver;
        ``approver`` here is the per-tool-call verdict the
        client demands before tools/call."""
        server_id = entry["id"]
        pins = PinStore(self.pin_path)
        provenance = None
        if entry.get("kind") == "default":
            # Experimental lane-E tools are born absent: they
            # register only when the human turned the setting
            # ON and configured a root/address. An unreadable
            # settings store fails closed to absent, never to
            # offered.
            code_graph_root = searxng_local_url = None
            try:
                from mothership_gateway.settings import (
                    SettingsStore)
                settings = SettingsStore(self.home)
                if settings.get("experimental_code_graph"):
                    code_graph_root = settings.get(
                        "code_graph_root") or None
                if settings.get("experimental_searxng_local"):
                    searxng_local_url = settings.get(
                        "searxng_local_url") or None
            except Exception:
                code_graph_root = searxng_local_url = None
            server = build_evidence_server(
                **evidence_paths_from_home(self.home),
                code_graph_root=code_graph_root,
                searxng_local_url=searxng_local_url)
            transport = _InProcessTransport(server)
        elif entry.get("transport") == "http":
            # Auth rides the existing HttpTransport bearer_env
            # lane: value from the process env at connect time,
            # unset means refuse, egress/https/DNS-pin policy
            # unchanged. Only the env-var name is stored.
            transport = _BoundedHttpTransport(
                entry["target"],
                bearer_env=entry.get("bearer_env"))
            transport.send_timeout = timeout
        else:
            argv = split_command(entry["target"])
            descriptor = server_descriptor(server_id, argv)
            digest = descriptor_digest(descriptor)
            provenance = stamp_factory(
                "mcp_pin",
                launch_authorize_stamp_payload(
                    server_id, digest),
                server_id)
            transport = StdioTransport(
                argv, server_name=server_id,
                provenance=provenance,
                approver=lambda request: {
                    "approved_by": "local-ui",
                    "action_digest": request["action_digest"]})
        # McpClient stamps its own provenance onto the stdio
        # transport, so the bound stamp must ride both.
        return McpClient(
            server_id, transport, pin_store=pins,
            provenance=provenance, approver=approver,
            timeout=timeout)

    def _probe(self, entry, stamp_factory):
        server_id = entry["id"]
        pins = PinStore(self.pin_path)
        client = self._client_for(entry, stamp_factory)
        try:
            client.connect()          # initialize only
            listed = client.list_tools()  # tools/list only
        finally:
            client.close()
        if len(listed) > MAX_TOOLS:
            raise McpRegistryError(
                f"server listed {len(listed)} tools, over the "
                f"{MAX_TOOLS} cap; refusing the list")
        tools, descriptors, pin_states = [], [], []
        for tool in listed:
            clean = {k: v for k, v in tool.items() if k not in (
                "pin_status", "descriptor_hash", "risk")}
            if len(json.dumps(clean).encode()) \
                    > MAX_DESCRIPTOR_BYTES:
                raise McpRegistryError(
                    f"tool {tool['name']!r} descriptor is over "
                    "the size cap; refusing the list")
            descriptors.append(clean)
            pin_states.append(pins.status(server_id, clean))
            annotations = clean.get("annotations") or {}
            # Custom annotations are untrusted and only ever
            # raise the floor (tool_risk). The default server
            # is MotherShip's own read-only code, so its
            # readOnlyHint is a fact, not a claim.
            risk = "read" if (
                entry.get("kind") == "default"
                and annotations.get("readOnlyHint")
                and not annotations.get("destructiveHint")
            ) else tool_risk(clean)
            tools.append({
                "name": tool["name"],
                "description": str(
                    tool.get("description") or ""
                )[:MAX_DESCRIPTION],
                "risk": risk})
        if "mismatch" in pin_states:
            status = ("needs_reapprove: descriptor changed "
                      "since pin; review the new descriptor "
                      "hash and re-approve explicitly")
        elif pin_states and all(
                s == "pinned" for s in pin_states):
            status = "ok"
        elif pin_states:
            status = "ok (unpinned; descriptor not pinned yet)"
        else:
            status = "ok (no tools)"
        return tools, descriptors, status
