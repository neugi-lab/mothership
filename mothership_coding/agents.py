"""Specialist subagent registry with permission scopes (Lane I).

Absorbed patterns: declarative subagent definitions with per-agent
tools/model/permission mode/max turns (Claude Code .claude/agents,
Cursor subagents, Gemini Codebase Investigator), read-only cheap
explorer (Claude Explore), plan/act separation (Cline), deny > ask
> allow rule precedence (Claude Code permissions), confirmation
tiers (OpenHands). MotherShip twist, fail-closed: a specialist can
never hold more permission than its parent, can never grant itself
anything, irreversible/spending/public are never auto-allowed for
any specialist, and nesting depth is capped. Registration of a
custom specialist is a human act (stamp required) because a role
definition is configuration = code.
"""
import dataclasses
import re

from ._common import CodingError, require_approval

__all__ = ["Specialist", "SpecialistRegistry", "BUILTIN_SPECIALISTS",
           "ACTIONS", "NEVER_AUTO"]

ACTIONS = ("read", "search", "edit", "test", "terminal", "browser",
           "delegate", "send", "delete", "irreversible", "spending",
           "public")
NEVER_AUTO = ("irreversible", "spending", "public")
MODES = ("allow", "ask", "deny")
_NAME = re.compile(r"^[a-z][a-z0-9-]{1,40}$")


@dataclasses.dataclass(frozen=True)
class Specialist:
    name: str
    description: str
    permissions: dict          # action -> allow|ask|deny
    model_tier: str = "standard"   # cheap|standard|strong (hint only)
    max_turns: int = 25
    read_only: bool = False

    def decide(self, action):
        if action not in ACTIONS:
            raise CodingError(f"unknown action: {action}")
        if action in NEVER_AUTO:
            return "ask"       # hard floor, not configurable
        return self.permissions.get(action, "deny")  # default deny


def _spec(name, desc, perms, tier="standard", turns=25, ro=False):
    base = {a: "deny" for a in ACTIONS}
    base.update(perms)
    return Specialist(name, desc, base, tier, turns, ro)


BUILTIN_SPECIALISTS = {
    "explorer": _spec(
        "explorer", "Read-only codebase exploration; returns cited "
        "locations, never edits.",
        {"read": "allow", "search": "allow"}, tier="cheap",
        turns=15, ro=True),
    "planner": _spec(
        "planner", "Read-only planning; produces a plan for human/"
        "consensus approval before any edit.",
        {"read": "allow", "search": "allow"}, tier="strong",
        turns=15, ro=True),
    "implementer": _spec(
        "implementer", "Applies approved patch sets and runs the "
        "test/lint loop within budget.",
        {"read": "allow", "search": "allow", "edit": "ask",
         "test": "allow", "terminal": "ask", "delegate": "ask"}),
    "reviewer": _spec(
        "reviewer", "Structured diff review; read-only, findings "
        "must quote the diff verbatim.",
        {"read": "allow", "search": "allow"}, tier="strong",
        turns=15, ro=True),
    "debugger": _spec(
        "debugger", "Hypothesis-evidence debugging; experiments via "
        "configured test labels only.",
        {"read": "allow", "search": "allow", "test": "allow",
         "edit": "ask", "terminal": "ask"}),
    "refactorer": _spec(
        "refactorer", "Verified rename/refactor with preview diff "
        "and parse verification.",
        {"read": "allow", "search": "allow", "edit": "ask",
         "test": "allow"}),
    "tester": _spec(
        "tester", "Runs configured test/lint labels, reports "
        "verbatim failures; never edits source.",
        {"read": "allow", "test": "allow"}, tier="cheap", turns=10),
}


class SpecialistRegistry:
    def __init__(self, max_depth=2, orchestrators=()):
        if max_depth < 0:
            raise CodingError("max_depth must be >= 0")
        self.max_depth = max_depth
        self._specs = dict(BUILTIN_SPECIALISTS)
        # Only an explicitly registered orchestrator may dispatch
        # a specialist whose permissions exceed its own (P1-8).
        # Depth is caller-supplied and grants nothing by itself.
        self.orchestrators = frozenset(orchestrators or ())

    def get(self, name):
        if name not in self._specs:
            raise CodingError(f"unknown specialist: {name}")
        return self._specs[name]

    def names(self):
        return sorted(self._specs)

    def register(self, spec, provenance):
        """Custom specialist = human-approved configuration. Its
        permissions are validated against the hard floor."""
        if not isinstance(spec, Specialist):
            raise CodingError("register needs a Specialist")
        if not _NAME.match(spec.name):
            raise CodingError(f"invalid specialist name: {spec.name}")
        if spec.name in BUILTIN_SPECIALISTS:
            raise CodingError("built-in specialists cannot be replaced")
        if spec.model_tier not in ("cheap", "standard", "strong"):
            raise CodingError("model_tier must be cheap|standard|strong")
        if not (1 <= spec.max_turns <= 200):
            raise CodingError("max_turns must be 1..200")
        for action, mode in spec.permissions.items():
            if action not in ACTIONS or mode not in MODES:
                raise CodingError(f"invalid permission {action}={mode}")
            if action in NEVER_AUTO and mode == "allow":
                raise CodingError(
                    f"{action} can never be auto-allowed for a "
                    "specialist (hard floor)")
        if spec.read_only and any(
                spec.permissions.get(a) not in (None, "deny")
                for a in ACTIONS if a not in ("read", "search")):
            # read_only means read/search only (P1-8): test,
            # browser and delegate are execution surfaces, not
            # reads, and "ask" is still a widening path.
            raise CodingError(
                "read_only specialist may only read/search; "
                "test/browser/delegate/edit/terminal/send/delete "
                "must all be deny")
        require_approval(provenance, "coding:register-specialist",
                         spec.name,
                         {"name": spec.name,
                          "permissions": dict(spec.permissions),
                          "model_tier": spec.model_tier,
                          "max_turns": spec.max_turns,
                          "read_only": spec.read_only},
                         "register a custom specialist")
        self._specs[spec.name] = spec
        return spec

    def delegate(self, parent_name, child_name, depth=0):
        """Check a delegation: depth cap + child permissions must be
        a subset of the parent's (allow<=ask<=deny ordering: child
        may be stricter, never looser). Returns the child spec."""
        if depth > self.max_depth:
            raise CodingError(
                f"delegation depth {depth} exceeds cap {self.max_depth}")
        parent, child = self.get(parent_name), self.get(child_name)
        if parent_name in self.orchestrators:
            return child
        if parent.decide("delegate") == "deny":
            raise CodingError(
                f"{parent_name} may not delegate "
                "(delegate=deny at every depth)")
        strictness = {"allow": 0, "ask": 1, "deny": 2}
        for action in ACTIONS:
            if action in NEVER_AUTO:
                continue
            if strictness[child.decide(action)] \
                    < strictness[parent.decide(action)]:
                raise CodingError(
                    f"delegation would widen permission: "
                    f"{parent_name} {action}="
                    f"{parent.decide(action)} -> {child_name} "
                    f"{action}={child.decide(action)} "
                    "(subset rule at every depth; only a "
                    "registered orchestrator may dispatch wider)")
        return child
