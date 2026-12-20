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
"""
import hashlib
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
