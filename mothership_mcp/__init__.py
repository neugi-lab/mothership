"""NeuGI MotherShip MCP layer: client, evidence server, scaffold.

MotherShip can both *use* MCP servers (scoped approval per server,
tool-descriptor pinning against poisoning, results as untrusted
data) and *make* them (read-only proof-carrying evidence server for
other agents; quarantined scaffold generator from skills/connectors
with allowlisted handler templates). Deterministic stdlib JSON-RPC
over stdio and Streamable HTTP; OAuth 2.1 + PKCE via
mothership_connectors, loopback-proven, live held.
See MCP.md.
"""
from .client import (ApprovalRequired, HttpTransport, McpClient,
                     McpDenied, PinStore, StdioTransport,
                     ToolPoisoningError, is_generic_exec_tool,
                     tool_risk)
from .evidence import (DEFAULT_LIMITS, EvidenceLimits,
                       build_evidence_server,
                       evidence_paths_from_home)
from .launch import (LaunchApprovalRequired, LaunchGate,
                     descriptor_digest, server_descriptor)
from .protocol import (LEGACY_VERSION, SUPPORTED_VERSIONS, McpError,
                       McpToolError, descriptor_hash)
from .scaffold import (ScaffoldError, generate, promote,
                       spec_from_connector, spec_from_skill,
                       validate_spec, verify_manifest)
from .server import McpServer

__all__ = [
    "ApprovalRequired", "DEFAULT_LIMITS", "EvidenceLimits",
    "HttpTransport", "LEGACY_VERSION", "LaunchApprovalRequired",
    "LaunchGate",
    "McpClient", "McpDenied", "McpError", "McpServer",
    "McpToolError", "PinStore", "SUPPORTED_VERSIONS",
    "ScaffoldError", "StdioTransport", "ToolPoisoningError",
    "build_evidence_server", "descriptor_digest",
    "descriptor_hash",
    "evidence_paths_from_home", "generate",
    "is_generic_exec_tool", "promote",
    "server_descriptor",
    "spec_from_connector", "spec_from_skill", "tool_risk",
    "validate_spec", "verify_manifest",
]
