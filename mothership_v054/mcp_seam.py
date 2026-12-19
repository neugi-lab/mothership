"""MCP seam for proof certificates: verify-only, pinned-root bound.

The evidence MCP server lets other agents *check* claims. Until now
checking a citation there meant sending the full source text to the
server (size-capped). With proof certificates an external agent sends
only the certificate (~1 KB); the server verifies it against the root
a human pinned when the server was built. The caller cannot supply
its own root -- a caller-pinned root would prove nothing -- and there
is deliberately no issue/certify tool: issuance discloses corpus
lines, so it stays a local, human-governed act. Verification discloses
nothing beyond what the caller already sent.
"""
import json

from mothership_mcp.protocol import McpToolError

from .proofcert import ProofError, verify_bundle, verify_certificate

READ_ONLY = {"readOnlyHint": True, "destructiveHint": False,
             "openWorldHint": False}
MAX_CERT_BYTES = 65_536


def register_proof_tools(server, pinned):
    """Attach proof-certificate verification to an McpServer.

    ``pinned`` must come from ``pin_manifest(..., provenance=<human stamp>)``
    at server-build time; it is captured here and never taken from a
    tool call."""
    if not isinstance(pinned, dict) \
            or pinned.get("provenance") != "human" \
            or not pinned.get("root"):
        raise ProofError(
            "proof tools require a human-pinned corpus root")

    def verify(args):
        cert = (args or {}).get("certificate")
        if len(json.dumps(cert or {}).encode()) > MAX_CERT_BYTES:
            raise McpToolError("certificate exceeds size cap")
        try:
            return verify_certificate(cert, pinned)
        except ProofError as exc:
            raise McpToolError(str(exc))

    def verify_many(args):
        certs = (args or {}).get("certificates")
        if len(json.dumps(certs or []).encode()) > MAX_CERT_BYTES * 8:
            raise McpToolError("bundle exceeds size cap")
        try:
            return verify_bundle(certs, pinned)
        except ProofError as exc:
            raise McpToolError(str(exc))

    server.tool(
        "mothership_verify_proof_certificate",
        "Verify a portable proof certificate (Merkle inclusion proof "
        "for one verbatim citation) against this server's "
        "human-pinned corpus root. No corpus text is sent or needed; "
        "tampered or wrong-corpus certificates fail closed.",
        {"type": "object",
         "properties": {"certificate": {"type": "object"}},
         "required": ["certificate"]},
        verify, annotations=READ_ONLY)
    server.tool(
        "mothership_verify_proof_bundle",
        "Verify a bundle of proof certificates (e.g. planner + "
        "reviewer consensus evidence); every certificate must verify "
        "against the pinned root or the bundle fails.",
        {"type": "object",
         "properties": {"certificates": {"type": "array"}},
         "required": ["certificates"]},
        verify_many, annotations=READ_ONLY)
    server.resource(
        "neugi://proof/pinned-root",
        "Pinned corpus root",
        "The human-pinned Merkle root and leaf count that proof "
        "certificates are verified against on this server.",
        lambda: {"root": pinned["root"],
                 "leaf_count": pinned.get("leaf_count"),
                 "pinned_by": pinned.get("pinned_by")})
    return server
