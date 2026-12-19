"""MCP server registry for the local app (one owner, one file).

This is the app's single owner of "which MCP servers exist":
the built-in read-only MotherShip evidence server plus custom
servers the human added from the local, token-authenticated UI.
It reuses the existing mothership_mcp machinery instead of
growing a second client: McpClient for initialize + tools/list,
StdioTransport/HttpTransport for the wire, tool_risk for the
risk tier, and PinStore/descriptor_hash for anti-poisoning pins.

Flow is deliberately staged so no step silently grants the next:

- add: a custom server is born disabled and untested. No env,
  header, or secret field is accepted at all, and a target that
  carries a secret shape (URL credentials/query, --api-key style
  argv) is refused, so the registry file and the API view never
  hold a secret.
- test: initialize + tools/list only, never tools/call. A stdio
  test spawns exactly the command the human typed, one shot:
  the launch needs a human stamp bound to the exact launch
  descriptor plus a digest-bound approver verdict, and no
  persistent launch approval is recorded. Descriptors are
  stored for review; a descriptor that no longer matches its
  pin is reported, never silently re-pinned.
- toggle on: the human act after reviewing the tested tools.
  That is when descriptors are pinned into PinStore (one bound
  human stamp per descriptor). Toggling on before any test is
  allowed but pins nothing; a future tool-call lane still fails
  closed on the mandatory PinStore check.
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
    HttpTransport, McpClient, PinStore, StdioTransport,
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
TEST_TIMEOUT = 5  # per JSON-RPC request; initialize + list only

_CREATE_FIELDS = {"name", "transport", "command", "url"}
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
        if _SECRET_ARGV.match(tok) or _SECRET_ASSIGN.match(tok):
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
    registry test keeps every request inside TEST_TIMEOUT."""

    def send(self, message):
        self._post(message, timeout=TEST_TIMEOUT)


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
        if DEFAULT_ID not in ids:
            servers.insert(0, self._default_entry())
        return {"version": 1, "servers": servers}

    def _save(self, data):
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(
            f".mcp-servers-{os.getpid()}-"
            f"{secrets.token_hex(4)}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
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

    # -- views ------------------------------------------------------
    @staticmethod
    def _view(entry):
        return {
            "id": entry["id"], "name": entry["name"],
            "kind": entry.get("kind", "custom"),
            "transport": entry.get("transport", "stdio"),
            "target": entry.get("target", ""),
            "enabled": bool(entry.get("enabled")),
            "status": entry.get("status", "untested"),
            "tools": [dict(t) for t in entry.get("tools") or []]}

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
                + "; env/secret fields are never accepted")
        name = _validate_name(body.get("name"))
        transport = body.get("transport")
        if transport not in ("stdio", "http"):
            raise McpRegistryError(
                "transport must be 'stdio' or 'http'")
        if transport == "stdio":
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
                "enabled": False, "status": "untested",
                "tools": [], "descriptors": []}
            data["servers"].append(entry)
            return self._view(entry)
        return self._mutate(fn)

    def toggle_server(self, server_id, body, stamp_factory):
        if not isinstance(body, dict) \
                or set(body) != {"enabled"} \
                or not isinstance(body["enabled"], bool):
            raise McpRegistryError(
                "toggle needs exactly {enabled: true|false}")
        enabled = body["enabled"]
        entry = self._find(self._read(), server_id)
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
            return self._view(current)
        return self._mutate(fn)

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
        return self._mutate(fn)

    # -- test: initialize + tools/list only --------------------------
    def test_server(self, server_id, stamp_factory):
        snapshot = dict(self._find(self._read(), server_id))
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
                    "target") != snapshot.get("target"):
                raise McpRegistryError(
                    "server changed during the test; "
                    "test it again", status=409)
            current["status"] = status
            if tools is not None:
                current["tools"] = tools
                current["descriptors"] = descriptors
                current["tested_at"] = time.time()
            return self._view(current)
        return self._mutate(fn)

    def _probe(self, entry, stamp_factory):
        server_id = entry["id"]
        pins = PinStore(self.pin_path)
        provenance = None
        if entry.get("kind") == "default":
            server = build_evidence_server(
                **evidence_paths_from_home(self.home))
            transport = _InProcessTransport(server)
        elif entry.get("transport") == "http":
            transport = _BoundedHttpTransport(entry["target"])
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
        client = McpClient(
            server_id, transport, pin_store=pins,
            provenance=provenance, timeout=TEST_TIMEOUT)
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
            status = ("descriptor changed since pin; "
                      "review the tools, then toggle off/on "
                      "to re-pin")
        elif pin_states and all(
                s == "pinned" for s in pin_states):
            status = "ok"
        elif pin_states:
            status = "ok (unpinned; enable to pin)"
        else:
            status = "ok (no tools)"
        return tools, descriptors, status
