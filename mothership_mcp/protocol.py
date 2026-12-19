"""MCP wire protocol helpers (JSON-RPC 2.0, stdlib only).

Model Context Protocol revisions are date-stamped. Revisions up to
2025-11-25 open with an ``initialize`` handshake followed by a
``notifications/initialized`` notification. Revision 2026-07-28 made
the protocol stateless: no handshake, every request carries
``params._meta`` with ``io.modelcontextprotocol/protocolVersion``
and ``io.modelcontextprotocol/clientCapabilities``, and servers
implement ``server/discover``. This package speaks both: the server
answers the legacy handshake *and* ``server/discover``/stateless
requests; the client defaults to the legacy handshake (what most
deployed servers expect) and falls back to stateless discovery.

Transports: stdio (newline-delimited JSON-RPC, stdout carries only
MCP messages) and Streamable HTTP (one endpoint, POST JSON-RPC,
JSON or SSE replies). See MCP.md for what is real here and what is
loopback-proven vs live held (OAuth 2.1 + PKCE via
mothership_connectors).
"""
import hashlib
import json
import re

SUPPORTED_VERSIONS = ("2026-07-28", "2025-11-25", "2025-06-18",
                      "2025-03-26", "2024-11-05")
LATEST_VERSION = SUPPORTED_VERSIONS[0]
LEGACY_VERSION = "2025-11-25"   # last handshake revision
CLIENT_NAME = "neugi-mothership"
try:
    from version import __version__ as CLIENT_VERSION
except ImportError:  # package copied without the product tree
    CLIENT_VERSION = "0.0.0+unknown"
TOOL_NAME_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]{0,127}$")

# JSON-RPC / MCP error codes used here.
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
UNSUPPORTED_VERSION = -32022    # 2026-07-28 stateless revision


class McpError(RuntimeError):
    """Protocol/transport failure. ``code`` is the JSON-RPC code
    when the peer sent one, else None."""

    def __init__(self, message, code=None, data=None):
        super().__init__(message)
        self.code = code
        self.data = data


class McpToolError(RuntimeError):
    """Tool-level failure the model could fix (bad argument, not
    configured): returned as a result with ``isError: true``, not a
    JSON-RPC error, per the MCP tool model."""


def request(request_id, method, params=None):
    message = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        message["params"] = params
    return message


def notification(method, params=None):
    message = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        message["params"] = params
    return message


def result_response(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error_response(request_id, code, message, data=None):
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def stateless_meta(version=LATEST_VERSION, client_name=CLIENT_NAME,
                   client_version=CLIENT_VERSION):
    """Per-request metadata for the 2026-07-28 stateless revision."""
    return {
        "io.modelcontextprotocol/protocolVersion": version,
        "io.modelcontextprotocol/clientCapabilities": {},
        "io.modelcontextprotocol/clientInfo": {
            "name": client_name, "version": client_version},
    }


def canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def descriptor_hash(tool):
    """Hash pin for one tool descriptor (anti tool-poisoning).

    Covers name, description, input/output schema and annotations:
    a server that silently rewrites what a tool claims to do — the
    classic tool-poisoning move — changes this hash, and the client
    refuses to call the tool until a human re-pins it.
    """
    # v0.5.4 P1-2: hash the WHOLE server descriptor (title/_meta/
    # icons included — anything the model/UI can see is poisoning
    # surface), excluding only the client's own annotations.
    pinned = {k: v for k, v in tool.items()
              if k not in ("pin_status", "descriptor_hash", "risk")}
    return hashlib.sha256(canonical_json(pinned).encode()).hexdigest()


def validate_tool_descriptor(tool):
    if not isinstance(tool, dict):
        raise McpError("tool descriptor is not an object")
    name = tool.get("name")
    if not isinstance(name, str) or not TOOL_NAME_RE.match(name):
        raise McpError(f"invalid tool name {name!r}")
    schema = tool.get("inputSchema")
    if schema is not None and not isinstance(schema, dict):
        raise McpError(f"tool {name!r}: inputSchema must be an object")
    if tool.get("description") is not None and not isinstance(
            tool["description"], str):
        raise McpError(f"tool {name!r}: description must be text")
    return tool


def text_result(text, structured=None, is_error=False):
    result = {"content": [{"type": "text", "text": str(text)}],
              "isError": bool(is_error)}
    if structured is not None:
        result["structuredContent"] = structured
    return result


def structured_result(data):
    """Tool result carrying machine-readable data plus a text view."""
    return text_result(json.dumps(data, indent=1, default=str),
                       structured=data)
