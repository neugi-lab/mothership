"""Chat companion -> real MotherShip actions (v0.10.5 lane B).

The live failure this closes: the chat chip "Run it as a
Drone" only filled the composer with a sentence, the model
then truthfully (per its system prompt) denied having any
background tool, and a coding request ended with "I cannot
write files in chat" even though the workspace file API,
the Fleet Drone dispatcher, the Discuss Gas flow and the
approval-card store all existed. The machinery was real;
the chat companion was never wired to it.

This module is only the parsing half of that wiring. It
executes nothing and owns no store:

- ``drone_command`` recognises an explicit Drone / Gas
  request typed (or chip-filled) in chat and turns it into
  the task prompt for the existing ``Fleet.dispatch`` (the
  one Drone owner, mothership_app/wingman.py).
- ``parse_file_proposals`` extracts ``mothership-file``
  proposal blocks the model was taught to emit (see
  ``chat_transport.build_messages``) so the app can turn
  each into an approval card on the existing decision
  store; approving writes through the existing workspace
  API owner (``ConfinedWorkspace.write_file`` via
  ``MotherShipApp.ws_write``). No second writer exists.

Honest bounds: a proposal is not a write. Nothing here
touches disk, spawns a thread, or calls a model. Secret-
shaped proposal content is refused by the caller before a
card is minted, and paths are confined by the workspace
owner, never trusted from the model.

Browser tools (lane F): the chat providers wired here are
text-streaming only, with no native function-calling
channel, so the model calls a browser tool by emitting one
structured ``mothership-tool`` JSON block. That block is
validated strictly against the one BROWSER_TOOL_SCHEMA the
caller passes in (owned by browser_control, also served by
/api/browser): unknown tool, unknown argument, wrong type,
out-of-range number, missing required argument or broken
JSON is refused whole and executes nothing. Execution
itself is the caller's existing browser_action path (one
BrowserController, one approval gate), never a second
browser here. ``proposal_diff`` renders the unified diff a
file-write approval card shows, so approving is approving
a visible change, not a byte count.
"""
import difflib
import hashlib
import json
import re

MAX_PROPOSALS = 3
MAX_PROPOSAL_CHARS = 256 * 1024

# ```mothership-file path=portfolio/index.html
# <full file content>
# ```
# The path is one whitespace-free token; confinement and
# secret-name checks belong to ConfinedWorkspace, not here.
_PROPOSAL = re.compile(
    r"```mothership-file[ \t]+path=([^\s`]+)[ \t]*\r?\n"
    r"(.*?)```",
    re.DOTALL)

# Explicit execution requests, English + Indonesian. Only a
# leading command counts: "explain what a drone is" or a
# mid-sentence mention stays a normal chat turn for the
# model, never a surprise dispatch.
_DRONE_PREFIX = re.compile(
    r"^\s*(?:"
    r"run\s+(?:it|this|that)\s+as\s+a\s+drone"
    r"|run\s+as\s+a\s+drone"
    r"|drone\s+this"
    r"|run\s+in\s+background\s*(?:\(gas\))?"
    r"|gas\s+this"
    r"|jalankan\s+(?:ini\s+|itu\s+)?sebagai\s+drone"
    r"|jalankan\s+di\s+background\s*(?:\(gas\))?"
    r")(?![a-z0-9])\s*(?:\(gas\))?\s*[:\-]?\s*",
    re.IGNORECASE)

_LAST_ANSWER = re.compile(
    r"(?:your\s+last\s+answer|the\s+last\s+answer|"
    r"jawaban\s+terakhir(?:mu)?|jawaban\s+di\s+atas)",
    re.IGNORECASE)


def _last_assistant(history):
    for turn in reversed(history or []):
        if isinstance(turn, dict) \
                and turn.get("role") == "assistant" \
                and isinstance(turn.get("content"), str) \
                and turn["content"].strip():
            return turn["content"].strip()
    return ""


def drone_command(text, history=None):
    """Task prompt for Fleet.dispatch, or None.

    Returns None for ordinary chat. For an explicit Drone /
    Gas command the remainder is the task; a remainder that
    points at the last answer (the follow-up chip wording)
    carries that answer into the task so the Drone works on
    the real text, not on a reference it cannot see. An
    empty remainder falls back to the last answer, and to
    None when there is nothing to work on (the caller then
    lets the model explain instead of dispatching air).
    """
    if not isinstance(text, str):
        return None
    match = _DRONE_PREFIX.match(text)
    if not match:
        return None
    rest = " ".join(text[match.end():].split())
    last = _last_assistant(history)
    if _LAST_ANSWER.search(rest):
        if not last:
            return None
        task = (f"{rest}\n\nLast answer to work on:\n"
                f"{last[:3000]}")
    elif rest:
        task = rest
    elif last:
        task = (f"Work on this in the background and report "
                f"back concretely:\n{last[:3000]}")
    else:
        return None
    # Fleet.dispatch caps prompts at 4000 chars; stay inside.
    return task[:4000]


def parse_file_proposals(answer):
    """File-write proposals in one assistant answer.

    Each item: {"path", "content", "sha256", "bytes"}.
    At most MAX_PROPOSALS, each at most MAX_PROPOSAL_CHARS;
    oversized or empty blocks are dropped here and reported
    by the caller as refused, never truncated into a write
    the user did not see whole.
    """
    proposals, refused = [], []
    for match in _PROPOSAL.finditer(answer or ""):
        path, content = match.group(1).strip(), match.group(2)
        if len(proposals) >= MAX_PROPOSALS:
            refused.append({"path": path,
                            "reason": "too many file proposals "
                                      "in one answer "
                                      f"(max {MAX_PROPOSALS})"})
            continue
        if not content.strip():
            refused.append({"path": path,
                            "reason": "proposal content is empty"})
            continue
        if len(content) > MAX_PROPOSAL_CHARS:
            refused.append({"path": path,
                            "reason": "proposal exceeds "
                                      f"{MAX_PROPOSAL_CHARS} chars"})
            continue
        raw = content.encode("utf-8")
        proposals.append({
            "path": path, "content": content,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw)})
    return proposals, refused


# ```mothership-tool
# {"name": "browser_snapshot", "arguments": {}}
# ```
# Exactly one block per answer: dependent calls (snapshot,
# then click the ref it returned) must round-trip through a
# real tool result, never batch-guess refs in one answer.
_TOOL_BLOCK = re.compile(
    r"```mothership-tool[ \t]*\r?\n(.*?)```", re.DOTALL)
MAX_TOOL_ARGUMENT_CHARS = 10000
MAX_DIFF_CHARS = 20000


def validate_browser_tool_arguments(tool, arguments):
    """Error string, or None when arguments fit the schema.

    One owner for BROWSER_TOOL_SCHEMA argument validation:
    chat tool blocks and browser skill descriptors (M5) both
    validate through here."""
    if not isinstance(arguments, dict):
        return "arguments must be a JSON object"
    params = tool.get("parameters") or {}
    properties = params.get("properties") or {}
    unknown = sorted(set(arguments) - set(properties))
    if unknown:
        return ("unknown argument(s) for "
                f"{tool['name']}: {', '.join(unknown)}")
    for required in params.get("required") or []:
        if required not in arguments:
            return (f"{tool['name']} requires argument "
                    f"{required!r}")
    for key, value in arguments.items():
        spec = properties[key]
        kind = spec.get("type")
        if kind == "string":
            if not isinstance(value, str):
                return f"argument {key!r} must be a string"
            if len(value) > MAX_TOOL_ARGUMENT_CHARS:
                return (f"argument {key!r} exceeds "
                        f"{MAX_TOOL_ARGUMENT_CHARS} chars")
            # Empty text is a real fill (clear the field);
            # every other string argument is a target and an
            # empty target would only fail downstream.
            if key != "text" and not value.strip():
                return f"argument {key!r} must not be empty"
        elif kind == "integer":
            if isinstance(value, bool) \
                    or not isinstance(value, int):
                return f"argument {key!r} must be an integer"
        elif kind == "number":
            if isinstance(value, bool) or not isinstance(
                    value, (int, float)):
                return f"argument {key!r} must be a number"
        elif kind == "boolean":
            if not isinstance(value, bool):
                return f"argument {key!r} must be a boolean"
        if kind in ("integer", "number"):
            if "minimum" in spec and value < spec["minimum"]:
                return (f"argument {key!r} is below minimum "
                        f"{spec['minimum']}")
            if "maximum" in spec and value > spec["maximum"]:
                return (f"argument {key!r} exceeds maximum "
                        f"{spec['maximum']}")
        if "enum" in spec and value not in spec["enum"]:
            return (f"argument {key!r} must be one of "
                    f"{spec['enum']}")
    if tool["name"] == "browser_click":
        targets = [k for k in ("ref", "selector", "text")
                   if k in arguments]
        if not targets:
            return ("browser_click needs one of ref, "
                    "selector or text")
        if "ref" in targets and len(targets) > 1:
            return ("browser_click ref cannot be combined "
                    "with selector/text; the ref alone "
                    "identifies the element")
    return None


def parse_browser_tool_calls(answer, schema):
    """Validated browser tool call in one assistant answer.

    Returns (calls, refused): calls holds at most one
    {"name", "action", "arguments"} dict whose name and
    arguments were checked against ``schema`` (the caller's
    BROWSER_TOOL_SCHEMA, the one catalogue). Any malformed,
    unknown or extra block lands in refused with a reason
    and calls stays empty, so a broken block can never
    half-execute. No block at all is ([], []): an ordinary
    final answer.
    """
    blocks = _TOOL_BLOCK.findall(answer or "")
    if not blocks:
        return [], []
    if len(blocks) > 1:
        return [], [{"reason": "more than one mothership-"
                               "tool block in one answer; "
                               "emit one call, read its "
                               "result, then decide"}]
    raw = blocks[0].strip()
    if "[redacted]" in raw.lower():
        # The stream redactor already ate a secret-shaped
        # value inside the call; executing would type or
        # navigate to a placeholder the user never saw.
        return [], [{"reason": "the tool call contains a "
                               "redacted secret-shaped "
                               "value; secrets belong in "
                               "the vault, never in a "
                               "browser tool argument"}]
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        return [], [{"reason": "mothership-tool block is "
                               "not valid JSON"}]
    if not isinstance(payload, dict) \
            or not set(payload) <= {"name", "arguments"} \
            or "name" not in payload:
        return [], [{"reason": "mothership-tool block must "
                               "be a JSON object with "
                               "exactly name and arguments"}]
    tools = {tool["name"]: tool for tool in schema or []}
    tool = tools.get(payload["name"]) \
        if isinstance(payload["name"], str) else None
    if tool is None:
        return [], [{"reason": "unknown browser tool "
                               f"{payload['name']!r}; only "
                               "the documented browser "
                               "tools exist"}]
    arguments = payload.get("arguments", {})
    error = validate_browser_tool_arguments(tool, arguments)
    if error:
        return [], [{"reason": error}]
    return [{"name": tool["name"],
             "action": tool["action"],
             "arguments": dict(arguments)}], []


# ```mothership-mcp
# {"server": "<server_id>", "tool": "<tool>", "arguments": {}}
# ```
# Exactly one block per answer. Parsing only: the caller
# mints a hash-bound approval card through the MCP registry
# gate; nothing here executes a tool.
_MCP_BLOCK = re.compile(
    r"```mothership-mcp[ \t]*\r?\n(.*?)```", re.DOTALL)


def parse_mcp_tool_calls(answer):
    """MCP tool call proposed in one assistant answer.

    Returns (calls, refused): calls holds at most one
    {server, tool, arguments}. Server/tool validity, scope,
    pin, and quota belong to the registry gate at card
    mint; a malformed or secret-shaped block is refused
    whole here and mints nothing."""
    blocks = _MCP_BLOCK.findall(answer or "")
    if not blocks:
        return [], []
    if len(blocks) > 1:
        return [], [{"reason": "more than one mothership-"
                               "mcp block in one answer; "
                               "propose one call at a time"}]
    raw = blocks[0].strip()
    if "[redacted]" in raw.lower():
        return [], [{"reason": "the MCP call contains a "
                               "redacted secret-shaped "
                               "value; secrets belong in "
                               "the vault, never in a tool "
                               "argument"}]
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError):
        return [], [{"reason": "mothership-mcp block is "
                               "not valid JSON"}]
    if not isinstance(payload, dict) or \
            not set(payload) <= {"server", "tool",
                                 "arguments"} or \
            not isinstance(payload.get("server"), str) or \
            not payload["server"].strip() or \
            not isinstance(payload.get("tool"), str) or \
            not payload["tool"].strip():
        return [], [{"reason": "mothership-mcp block must "
                               "be a JSON object with "
                               "server, tool, and arguments"}]
    arguments = payload.get("arguments", {})
    if not isinstance(arguments, dict):
        return [], [{"reason": "MCP arguments must be a "
                               "JSON object"}]
    return [{"server": payload["server"].strip(),
             "tool": payload["tool"].strip(),
             "arguments": arguments}], []


def proposal_diff(path, existing_text, proposed_text):
    """Unified diff for one file-write proposal.

    ``existing_text`` None means the file does not exist yet
    (new-file diff against /dev/null). The diff is capped at
    MAX_DIFF_CHARS with an honest truncated flag and exact
    addition/deletion counts over the whole change, so a
    huge proposal cannot flood the approval card while the
    counts still state its real size. Identical content
    yields an empty diff and unchanged=True.
    """
    is_new = existing_text is None
    old_lines = [] if is_new else \
        existing_text.splitlines(keepends=True)
    new_lines = proposed_text.splitlines(keepends=True)
    # splitlines drops a final line without newline into the
    # list fine, but difflib needs each line terminated or
    # the last -/+ pair runs together in the rendered diff.
    # Normalise CRLF/CR to LF for the rendered diff: a file
    # written on Windows must not show every line changed
    # when only one line differs. Approve still writes the
    # exact proposed bytes; this is display/count only.
    old_lines = [line.replace("\r\n", "\n").replace("\r", "\n")
                 for line in old_lines]
    new_lines = [line.replace("\r\n", "\n").replace("\r", "\n")
                 for line in new_lines]
    old_lines = [line if line.endswith("\n") else line + "\n"
                 for line in old_lines]
    new_lines = [line if line.endswith("\n") else line + "\n"
                 for line in new_lines]
    diff_lines = list(difflib.unified_diff(
        old_lines, new_lines,
        fromfile="/dev/null" if is_new else f"a/{path}",
        tofile=f"b/{path}", lineterm="\n"))
    additions = sum(1 for line in diff_lines
                    if line.startswith("+")
                    and not line.startswith("+++"))
    deletions = sum(1 for line in diff_lines
                    if line.startswith("-")
                    and not line.startswith("---"))
    diff = "".join(diff_lines)
    if not diff and not is_new \
            and existing_text != proposed_text:
        # Only the final newline differs: line diff is empty
        # but the write is not a no-op, say so on the card.
        diff = "(only the final newline changes)\n"
    truncated = len(diff) > MAX_DIFF_CHARS
    if truncated:
        diff = diff[:MAX_DIFF_CHARS]
    return {"diff": diff, "is_new": is_new,
            "additions": additions, "deletions": deletions,
            "truncated": truncated,
            "unchanged": not is_new
            and existing_text == proposed_text}
