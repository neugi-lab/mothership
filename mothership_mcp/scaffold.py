"""MCP server scaffold generator with quarantine.

MotherShip can *make* MCP servers: from a declarative spec, a skill
record, or a connector description, generate a self-contained
stdlib MCP server (stdio JSON-RPC, legacy handshake + stateless
discovery), its own test suite, a README and a hash manifest.

Safety shape, same as skills in the organism layer:

- **Templates only, no arbitrary code.** A tool's handler is one
  of an allowlisted set of deterministic templates (echo, constant,
  sum, uppercase, word count). A spec carrying handler code is
  refused outright — generated code is never a laundering path for
  planted instructions.
- **Quarantine by default.** A fresh scaffold is
  ``status: quarantined`` in its manifest and is not registered
  anywhere. Promotion requires a named human presenting the
  manifest hash pinned outside the scaffold folder at generation
  time (re-hashing a tampered manifest inside the folder therefore
  fails), no extra files, and the generated tests passing in an
  isolated subprocess with a minimal environment (audit P0-4).
- The generated server has no network, no filesystem access beyond
  its own process streams, and read-only annotations unless the
  spec explicitly marks a tool otherwise (which raises its risk
  tier on the client side).
"""
import hashlib
import json
import pathlib
import re
import os
import shutil
import subprocess
import tempfile
import sys
import time

from .protocol import TOOL_NAME_RE, McpError
from mothership_trust.authority import is_human, provenance_label

HANDLER_TEMPLATES = ("echo", "constant", "sum_numbers", "uppercase",
                     "word_count")
_SERVER_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9\-]{0,63}$")


class ScaffoldError(McpError):
    """Spec refused or promotion gate failed (fail-closed)."""


def validate_spec(spec):
    if not isinstance(spec, dict):
        raise ScaffoldError("spec must be an object")
    name = spec.get("name") or ""
    if not _SERVER_NAME_RE.match(name):
        raise ScaffoldError(
            "server name must be lowercase slug [a-z0-9-]")
    tools = spec.get("tools")
    if not isinstance(tools, list) or not tools:
        raise ScaffoldError("spec needs at least one tool")
    seen = set()
    for tool in tools:
        if not isinstance(tool, dict):
            raise ScaffoldError("each tool must be an object")
        if "handler_code" in tool or "code" in tool:
            raise ScaffoldError(
                "arbitrary handler code is refused: use an "
                f"allowlisted template {HANDLER_TEMPLATES}")
        tool_name = tool.get("name") or ""
        if not TOOL_NAME_RE.match(tool_name):
            raise ScaffoldError(f"invalid tool name {tool_name!r}")
        if tool_name in seen:
            raise ScaffoldError(f"duplicate tool {tool_name!r}")
        seen.add(tool_name)
        handler = tool.get("handler", "echo")
        if handler not in HANDLER_TEMPLATES:
            raise ScaffoldError(
                f"handler {handler!r} not in allowlist "
                f"{HANDLER_TEMPLATES}")
        schema = tool.get("inputSchema") or {
            "type": "object", "properties": {}}
        if not isinstance(schema, dict):
            raise ScaffoldError(
                f"tool {tool_name!r}: inputSchema must be an object")
    return spec


def spec_from_skill(skill):
    """Scaffold spec from a skill record {name, description, tools?}.

    A skill without declared tools becomes one read-only tool that
    returns the skill's instructions as data — the receiving agent
    still treats it as data, not authority.
    """
    name = re.sub(r"[^a-z0-9\-]", "-",
                  str(skill.get("name") or "skill").lower())
    tools = skill.get("tools")
    if not tools:
        tools = [{
            "name": "skill_instructions",
            "description": skill.get("description")
            or f"Instructions for skill {name}",
            "handler": "constant",
            "constant": {"skill": name,
                         "instructions": skill.get("body")
                         or skill.get("description") or ""},
            "inputSchema": {"type": "object", "properties": {}},
        }]
    return validate_spec({"name": f"skill-{name}",
                          "description": skill.get("description"),
                          "tools": tools, "origin": "skill"})


def spec_from_connector(connector):
    """Scaffold spec from a connector description {name, actions}.

    Each action becomes an echo-template tool stub the owner then
    wires to the real connector behind the usual grants; the
    scaffold itself performs no external call.
    """
    name = re.sub(r"[^a-z0-9\-]", "-",
                  str(connector.get("name") or "connector").lower())
    tools = []
    for action in connector.get("actions") or []:
        if isinstance(action, str):
            action = {"name": action}
        tools.append({
            "name": action["name"],
            "description": action.get("description")
            or f"{name} action {action['name']} (stub: wire to "
               "the real connector behind scoped grants)",
            "handler": action.get("handler", "echo"),
            "inputSchema": action.get("inputSchema") or {
                "type": "object", "properties": {}},
            "annotations": action.get("annotations"),
        })
    return validate_spec({"name": f"connector-{name}",
                          "description": connector.get("description"),
                          "tools": tools, "origin": "connector"})


_SERVER_TEMPLATE = '''#!/usr/bin/env python3
"""Generated MCP server: {name} (quarantine scaffold).

Self-contained stdlib JSON-RPC over stdio. Tools use allowlisted
deterministic handler templates only. Generated by NeuGI MotherShip;
see manifest.json for provenance and status.
"""
import json
import sys

SERVER = json.loads({server_json!r})
TOOLS = json.loads({tools_json!r})


def run_tool(tool, arguments):
    handler = tool["handler"]
    if handler == "echo":
        return {{"echo": arguments}}
    if handler == "constant":
        return tool.get("constant")
    if handler == "sum_numbers":
        numbers = arguments.get("numbers") or []
        return {{"sum": sum(float(n) for n in numbers)}}
    if handler == "uppercase":
        return {{"text": str(arguments.get("text") or "").upper()}}
    if handler == "word_count":
        return {{"words": len(str(arguments.get("text") or "")
                              .split())}}
    raise ValueError("unknown handler template")


def descriptor(tool):
    out = {{"name": tool["name"],
            "description": tool.get("description") or "",
            "inputSchema": tool.get("inputSchema") or
            {{"type": "object", "properties": {{}}}}}}
    if tool.get("annotations"):
        out["annotations"] = tool["annotations"]
    return out


def handle(message):
    if not isinstance(message, dict) or \\
            message.get("jsonrpc") != "2.0":
        return {{"jsonrpc": "2.0", "id": None,
                 "error": {{"code": -32600,
                            "message": "invalid request"}}}}
    method = message.get("method")
    params = message.get("params") or {{}}
    if "id" not in message:
        return None
    request_id = message["id"]

    def result(value):
        return {{"jsonrpc": "2.0", "id": request_id,
                 "result": value}}

    def error(code, text):
        return {{"jsonrpc": "2.0", "id": request_id,
                 "error": {{"code": code, "message": text}}}}

    if method == "initialize":
        return result({{
            "protocolVersion": "2025-11-25",
            "capabilities": {{"tools": {{"listChanged": False}}}},
            "serverInfo": SERVER}})
    if method == "server/discover":
        return result({{
            "supportedVersions": ["2026-07-28", "2025-11-25"],
            "capabilities": {{"tools": {{"listChanged": False}}}},
            "serverInfo": SERVER}})
    if method == "ping":
        return result({{}})
    if method == "tools/list":
        return result({{"tools": [descriptor(t) for t in TOOLS]}})
    if method == "tools/call":
        name = params.get("name")
        tool = next((t for t in TOOLS if t["name"] == name), None)
        if tool is None:
            return error(-32602, "unknown tool %r" % (name,))
        try:
            outcome = run_tool(tool, params.get("arguments") or {{}})
        except Exception as exc:
            return result({{
                "content": [{{"type": "text",
                              "text": "tool failed: %s"
                              % type(exc).__name__}}],
                "isError": True}})
        return result({{
            "content": [{{"type": "text",
                          "text": json.dumps(outcome)}}],
            "structuredContent": outcome
            if isinstance(outcome, dict) else {{"value": outcome}},
            "isError": False}})
    return error(-32601, "method not found: %s" % (method,))


def main():
    # Bytes end to end, UTF-8 explicit: sys.stdin/stdout text
    # uses the locale encoding (cp1252 on Windows) and would
    # corrupt non-ASCII JSON-RPC. Capped readline: a
    # newline-free flood must not be read whole.
    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        raw = stdin.readline(1048576 + 2)
        if not raw:
            break
        if len(raw) > 1048576 and not raw.endswith(b"\\n"):
            while True:
                chunk = stdin.readline(65536)
                if not chunk or chunk.endswith(b"\\n"):
                    break
            response = {{"jsonrpc": "2.0", "id": None,
                         "error": {{"code": -32600,
                                    "message": "message exceeds "
                                    "1048576 byte cap"}}}}
            stdout.write((json.dumps(
                response, ensure_ascii=False) + "\\n"
            ).encode("utf-8"))
            stdout.flush()
            continue
        line = raw.strip()
        if not line:
            continue
        try:
            message = json.loads(line.decode("utf-8"))
        except ValueError:
            response = {{"jsonrpc": "2.0", "id": None,
                         "error": {{"code": -32700,
                                    "message": "parse error"}}}}
        else:
            response = handle(message)
        if response is not None:
            stdout.write((json.dumps(
                response, ensure_ascii=False) + "\\n"
            ).encode("utf-8"))
            stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''

_TEST_TEMPLATE = '''"""Generated tests for MCP scaffold {name}: real stdio JSON-RPC."""
import json
import pathlib
import os
import shutil
import subprocess
import tempfile
import sys
import unittest

HERE = pathlib.Path(__file__).parent


class ScaffoldTest(unittest.TestCase):
    def rpc(self, messages):
        proc = subprocess.run(
            [sys.executable, str(HERE / "server.py")],
            input="\\n".join(json.dumps(m) for m in messages) + "\\n",
            capture_output=True, text=True, timeout=20,
            encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return [json.loads(line) for line in
                proc.stdout.splitlines() if line.strip()]

    def test_initialize_list_call(self):
        responses = self.rpc([
            {{"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {{"protocolVersion": "2025-11-25",
                          "capabilities": {{}},
                          "clientInfo": {{"name": "test",
                                          "version": "0"}}}}}},
            {{"jsonrpc": "2.0",
              "method": "notifications/initialized"}},
            {{"jsonrpc": "2.0", "id": 2, "method": "tools/list"}},
            {{"jsonrpc": "2.0", "id": 3, "method": "tools/call",
              "params": {{"name": {first_tool!r},
                          "arguments": {sample_args}}}}},
        ])
        self.assertEqual(len(responses), 3)
        tools = responses[1]["result"]["tools"]
        self.assertTrue(tools)
        call = responses[2]["result"]
        self.assertFalse(call["isError"])


if __name__ == "__main__":
    unittest.main()
'''

_SAMPLE_ARGS = {"echo": {"ping": "pong"}, "constant": {},
                "sum_numbers": {"numbers": [1, 2, 3]},
                "uppercase": {"text": "hive"},
                "word_count": {"text": "proof carrying hive"}}


def _sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def generate(spec, out_dir, generated_by="neugi-mothership"):
    """Write a quarantined scaffold. Returns the manifest dict."""
    spec = validate_spec(spec)
    out = pathlib.Path(out_dir)
    if out.exists() and any(out.iterdir()):
        raise ScaffoldError(
            f"refusing to overwrite non-empty {out}")
    out.mkdir(parents=True, exist_ok=True)
    tools = []
    for tool in spec["tools"]:
        entry = {"name": tool["name"],
                 "description": tool.get("description") or "",
                 "handler": tool.get("handler", "echo"),
                 "inputSchema": tool.get("inputSchema") or
                 {"type": "object", "properties": {}},
                 "annotations": tool.get("annotations") or
                 {"readOnlyHint": True, "destructiveHint": False,
                  "openWorldHint": False}}
        if "constant" in tool:
            entry["constant"] = tool["constant"]
        tools.append(entry)
    server_py = _SERVER_TEMPLATE.format(
        name=spec["name"],
        server_json=json.dumps({"name": spec["name"],
                                "version": "0.1.0"}),
        tools_json=json.dumps(tools, indent=1))
    (out / "server.py").write_text(server_py, encoding="utf-8", newline="\n")
    first = tools[0]
    (out / "test_server.py").write_text(_TEST_TEMPLATE.format(
        name=spec["name"], first_tool=first["name"],
        sample_args=json.dumps(
            _SAMPLE_ARGS[first["handler"]])), encoding="utf-8", newline="\n")
    (out / "README.md").write_text(
        f"# MCP server scaffold: {spec['name']}\n\n"
        f"{spec.get('description') or ''}\n\n"
        "Generated by NeuGI MotherShip from a declarative spec "
        f"(origin: {spec.get('origin') or 'spec'}). Handler "
        "templates are allowlisted deterministic functions; no "
        "arbitrary code, no network.\n\n"
        "Run: `python3 server.py` (stdio JSON-RPC). "
        "Test: `python3 -m unittest test_server -v`.\n\n"
        "Status lives in `manifest.json`: quarantined until a "
        "human promotes it after tests pass and hashes verify.\n",
            encoding="utf-8", newline="\n")
    manifest = {
        "name": spec["name"], "origin": spec.get("origin") or "spec",
        "status": "quarantined", "generated_by": generated_by,
        "generated_at": time.time(),
        "tools": [t["name"] for t in tools],
        "files": {name: _sha256(out / name) for name in
                  ("server.py", "test_server.py", "README.md")},
    }
    manifest["manifest_sha256"] = manifest_digest(manifest)
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    return manifest


def manifest_digest(manifest):
    body = {k: v for k, v in manifest.items()
            if k not in ("manifest_sha256", "status", "promoted_by",
                         "promoted_at", "promotion_signature")}
    return hashlib.sha256(json.dumps(
        body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def verify_manifest(out_dir):
    out = pathlib.Path(out_dir)
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    mismatched = [name for name, digest in manifest["files"].items()
                  if not (out / name).exists()
                  or _sha256(out / name) != digest]
    expected = set(manifest["files"]) | {"manifest.json"}
    extra = sorted(p.name for p in out.iterdir()
                   if p.name not in expected
                   and p.name != "__pycache__")
    mismatched += [f"extra:{name}" for name in extra]
    if manifest.get("manifest_sha256") != manifest_digest(manifest):
        mismatched.append("manifest_sha256")
    if manifest.get("status") == "promoted":
        from mothership_trust.authority import _resolve_key
        from mothership_trust.firewall import hmac_verify
        try:
            key = _resolve_key(create=False)
        except Exception:
            key = None
        body = {k: manifest.get(k) for k in
                ("name", "status", "promoted_by", "promoted_at",
                 "manifest_sha256")}
        # Signature was sealed over the pre-promotion digest;
        # recompute that digest from current fields.
        if not key or not hmac_verify(
                key, "scaffold-promotion", body,
                manifest.get("promotion_signature")):
            mismatched.append("promotion_signature")
    return manifest, mismatched


def promote(out_dir, promoted_by, provenance=None, timeout=60,
            expected_manifest_sha256=None):
    """Human promotion gate: externally pinned manifest hash, no
    extra files, isolated tests pass -- or refused."""
    if not (promoted_by or "").strip():
        raise ScaffoldError("promoted_by is required")
    if not expected_manifest_sha256:
        raise ScaffoldError(
            "expected_manifest_sha256 is required: present the "
            "manifest hash pinned outside the scaffold folder")
    out = pathlib.Path(out_dir)
    try:
        manifest, mismatched = verify_manifest(out)
    except (OSError, ValueError) as exc:
        raise ScaffoldError(
            f"scaffold manifest unreadable: {exc}") from exc
    if manifest.get("manifest_sha256") != expected_manifest_sha256:
        raise ScaffoldError(
            "manifest hash != externally pinned hash; refusing "
            "to promote (re-hashed tampering cannot self-approve)")
    if mismatched:
        raise ScaffoldError(
            f"manifest hash mismatch for {mismatched}; refusing "
            "to promote changed files")
    if manifest["status"] == "promoted":
        raise ScaffoldError("scaffold already promoted")
    # Savant run1 P1: scope-only stamp authorized promoting
    # ANY scaffold. Bind the human authority to this exact
    # scaffold + externally pinned manifest hash + promoter,
    # verified after the manifest checks so a stamp is not
    # spent on a scaffold that was never promotable.
    if not is_human(
            provenance, "mcp_scaffold",
            target=f"scaffold:{manifest.get('name')}",
            payload={"action": "promote_scaffold",
                     "name": manifest.get("name"),
                     "manifest_sha256":
                         expected_manifest_sha256,
                     "promoted_by": promoted_by}):
        raise ScaffoldError(
            f"{provenance_label(provenance)} provenance is data, not authority: "
            "only a human can promote this exact scaffold "
            "(stamp bound to name + manifest hash)")
    # Isolated test run: copy only manifest files to a fresh dir,
    # python -I (no PYTHONPATH/user-site), minimal env -- a planted
    # unittest.py/sitecustomize.py can never be imported, and no
    # secret-bearing environment is inherited.
    with tempfile.TemporaryDirectory() as tmp:
        for name in manifest["files"]:
            shutil.copyfile(out / name, pathlib.Path(tmp) / name)
        env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG")
               if k in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"  # explicit: never locale/cp1252
        proc = subprocess.run(
            [sys.executable, "-I", "-m", "unittest", "discover",
             "-s", tmp, "-t", tmp, "-p", "test_server.py"],
            cwd=tmp, env=env, capture_output=True, text=True,
            timeout=timeout, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise ScaffoldError(
            "generated tests failed; scaffold stays quarantined: "
            + (proc.stderr or proc.stdout)[-500:])
    manifest.update(status="promoted", promoted_by=promoted_by,
                    promoted_at=time.time())
    # P1-9: status flip alone must not verify. Promotion is
    # HMAC-signed with the harness key; verify_manifest checks it.
    from mothership_trust.authority import _resolve_key
    from mothership_trust.firewall import hmac_seal
    manifest["promotion_signature"] = hmac_seal(
        _resolve_key(create=True), "scaffold-promotion",
        {k: manifest.get(k) for k in
         ("name", "status", "promoted_by", "promoted_at",
          "manifest_sha256")})
    manifest["manifest_sha256"] = manifest_digest(manifest)
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    return manifest


def manifest_digest(manifest):
    body = {k: v for k, v in manifest.items()
            if k not in ("manifest_sha256", "status", "promoted_by",
                         "promoted_at", "promotion_signature")}
    return hashlib.sha256(json.dumps(
        body, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
