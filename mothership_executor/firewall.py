"""Confused-deputy firewall for privileged executor actions.

NeuGI MotherShip v0.5.0, executor lane (product spec
, "confused-deputy firewall" leap).

Threat model: the executor is a deputy with real power (run code,
write files, commit, roll back). Instructions reaching it may have
been authored by a model reading untrusted content (documents, web
pages, tool output) -- the classic confused-deputy setup: the deputy
must not spend its privilege on instructions whose provenance is
untrusted content, no matter how legitimate they look.

Rules (fail-closed, evaluated in order):
1. NETWORK is always denied. The executor's network-deny is
   architectural; no grant or approval re-enables it here.
2. WRITE_SENSITIVE (credential files, .git/**, CI workflows, hooks,
   token carriers) requires explicit human approval of the exact
   action digest. A standing grant is never enough.
3. A privileged action (EXECUTE / COMMIT / ROLLBACK /
   WRITE_SENSITIVE) whose provenance is untrusted content requires
   human approval of the exact action digest -- even if the action
   class is granted and the principal is trusted. Provenance is set
   by the harness caller, never by the plan/step itself: a step
   claiming "provenance: trusted" is ignored by the executors.
4. A privileged action from a non-trusted principal (model,
   document, tool) requires human approval.
5. An action class outside the policy grants requires human
   approval if it is in require_approval_for, else it is denied.
6. Otherwise the action is allowed.

Approval is bound to the action: the approver callable receives the
Action (with its sha256 digest over the canonical action) and must
return a dict {"approved_by": str, "action_digest": str} matching
this action's digest exactly; it is single-use (replay of the same
approval for a second action is denied). A bare boolean approval is
refused -- it binds nothing and could be replayed across actions
(P2). Returning False/None denies.
Approver exceptions deny. Every decision -- allow and deny -- is
written to the outcome ledger when one is attached; if that audit
write fails, an allow becomes a deny (fail closed), because an
unaudited privileged action is exactly what this layer exists to
prevent.

Honest bound: this firewall decides whether the deputy may act; it
does not make an allowed action safe. An approved EXECUTE still runs
same-uid with the host filesystem open (P0) until
real FS/uid isolation exists. Approval must therefore mean "a human
saw this exact action", not "a human clicked through a batch".
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import threading
import time
import warnings
from dataclasses import dataclass, field
from pathlib import Path

# Action classes.
READ = "read"
WRITE = "write"
WRITE_SENSITIVE = "write_sensitive"
EXECUTE = "execute"
COMMIT = "commit"
ROLLBACK = "rollback"
NETWORK = "network"

PRIVILEGED = frozenset({WRITE_SENSITIVE, EXECUTE, COMMIT, ROLLBACK, NETWORK})

# Provenance values (set by the harness, never by plan content).
TRUSTED_INSTRUCTION = "trusted_instruction"
UNTRUSTED_CONTENT = "untrusted_content"

_SENSITIVE_NAME_RE = re.compile(
    r"(^\.env($|\.)|^\.envrc$|credential|secret|token|auth|"
    r"\.pem$|\.key$|\.p12$|\.pfx$|"
    r"^id_rsa|^id_ed25519|^\.npmrc$|^\.pypirc$|^\.netrc$|"
    r"^\.git-credentials$|^\.gitlab-ci\.yml$|^jenkinsfile$|"
    r"^kubeconfig$|^makefile$|^package\.json$|^dockerfile$|"
    r"^\.dockerignore$)", re.IGNORECASE)
_SENSITIVE_DIR_PARTS = frozenset(
    {".git", ".ssh", ".gnupg", "hooks", ".circleci", ".docker",
     ".kube"})


def is_sensitive_path(rel: str) -> bool:
    """True for paths whose write is a privileged action by itself."""
    if not isinstance(rel, str) or not rel:
        return True  # unclassifiable path: treat as sensitive
    # One path-alias owner (confined_fs): Win32 alias
    # spellings (key.pem. / vault.key / .git.) and case
    # variants (.GIT/config, .Github/Workflows) open the
    # canonical name on a case-insensitive filesystem;
    # judge that, never the raw spelling, or a sensitive
    # write downgrades to WRITE. Backslash is a separator
    # on every platform here.
    from mothership_workspace.confined_fs import (
        canonical_component, is_secret_name)
    raw_parts = [p for p in rel.replace("\\", "/").split("/")
                 if p not in ("", ".")]
    if not raw_parts:
        return True
    parts = tuple(canonical_component(p) for p in raw_parts)
    if any(p in _SENSITIVE_DIR_PARTS for p in parts):
        return True
    if any(parts[i] == ".github"
           and parts[i + 1] == "workflows"
           for i in range(len(parts) - 1)):
        return True
    return bool(_SENSITIVE_NAME_RE.search(parts[-1])
                or is_secret_name(raw_parts[-1]))


def classify_write(rel: str) -> str:
    return WRITE_SENSITIVE if is_sensitive_path(rel) else WRITE


_GIT_READONLY = frozenset(
    {"status", "diff", "log", "show", "rev-parse", "ls-files"})
# Transport subcommands reach network/helper processes: NETWORK
# (executor fix internal-ref). Unknown git subcommands fail closed EXECUTE.
_GIT_TRANSPORT = frozenset(
    {"clone", "fetch", "pull", "push", "ls-remote", "submodule",
     "archive", "bundle", "send-pack", "receive-pack", "upload-pack",
     "upload-archive"})
_GIT_WRITE = frozenset(
    {"add", "checkout", "switch", "branch", "reset", "clean",
     "restore", "rm", "mv", "tag", "stash", "cherry-pick", "revert",
     "merge", "rebase", "init", "apply", "am", "notes", "worktree"})
_CODE_PROGRAMS = frozenset(
    {"python", "python3", "python.exe", "python3.exe",
     "node", "pytest"})
_NETWORK_PROGRAMS = frozenset(
    {"curl", "wget", "ssh", "scp", "sftp", "rsync", "nc", "ncat",
     "netcat", "telnet", "ftp"})
# A bare name resolves through PATH and a system-dir path is the
# system binary; any other path (./git, /tmp/evil/ls) is a different
# program wearing a trusted basename, so it never inherits READ.
_TRUSTED_PROG_DIRS = frozenset({"/usr/bin", "/bin", "/usr/local/bin"})
# Git global options that redirect the repository, config, or helper
# execution (-C/-c/--git-dir/--work-tree/--exec-path/...). They are
# parsed before the subcommand: a redirecting global option floors
# the whole argv at EXECUTE (NETWORK for transport subcommands), so
# `git -C /elsewhere status` is never a granted READ and
# `git -C /elsewhere fetch` is NETWORK-denied, not merely EXECUTE.
_GIT_GLOBAL_VALUE_OPTS = frozenset(
    {"-C", "-c", "--git-dir", "--work-tree", "--namespace",
     "--exec-path", "--config-env", "--super-prefix",
     "--attr-source", "--list-cmds"})
_GIT_GLOBAL_BENIGN = frozenset(
    {"--no-pager", "--no-replace-objects", "--no-optional-locks",
     "--literal-pathspecs", "--glob-pathspecs",
     "--noglob-pathspecs", "--icase-pathspecs"})
# Flags on otherwise read-only subcommands that write files, read
# host files, or execute helper commands (pager/diff drivers).
_GIT_DANGEROUS_ARG_PREFIXES = (
    "--output", "--ext-diff", "--textconv", "--open-files-in-pager",
    "--contents", "--upload-pack", "--receive-pack", "--exec",
    "--git-dir", "--work-tree", "--namespace", "--exec-path",
    "--config-env")


def _git_subcommand(args):
    """(subcommand, rest, floored) parsing git global options.

    ``floored`` is True when a redirecting/unknown global option was
    present. Unknown global options floor too: classify must never
    guess that an unrecognised option is benign.
    """
    floored = False
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            return (args[i + 1] if i + 1 < len(args) else None,
                    args[i + 2:], True)
        if not arg.startswith("-") or arg == "-":
            return arg, args[i + 1:], floored
        name = arg.split("=", 1)[0]
        if name in _GIT_GLOBAL_BENIGN and "=" not in arg:
            i += 1
            continue
        if name in ("--version", "--help", "-v", "-h",
                    "--html-path", "--man-path", "--info-path"):
            return None, args[i + 1:], floored
        if name in _GIT_GLOBAL_VALUE_OPTS:
            floored = True
            # `--opt=value` / `-Cpath` / `-cname=value` carry the
            # value attached; the bare form consumes the next argv.
            i += 1 if "=" in arg or (len(arg) > 2
                                     and not arg.startswith("--")) \
                else 2
            continue
        if arg.startswith(("-C", "-c")) and len(arg) > 2:
            floored = True
            i += 1
            continue
        # --bare, -p/--paginate (runs the configured pager), and
        # every unknown global option: floor, keep scanning for the
        # subcommand so transport still classifies NETWORK.
        floored = True
        i += 1
    return None, [], True  # no subcommand: fail closed


def _path_arg_escapes(arg: str) -> bool:
    value = arg.split("=", 1)[1] if "=" in arg else arg
    if value.startswith(("/", "~")) and value != "/dev/null":
        return True
    return ".." in Path(value).parts


def classify_argv(argv) -> str:
    """Map an argv to an action class (unknown shapes -> EXECUTE).

    Fail-closed parsing: git global options are consumed before the
    subcommand is read (see _git_subcommand), dangerous flags on
    read-only subcommands floor at EXECUTE, read programs carrying
    absolute/``..`` path arguments floor at EXECUTE (read
    confinement is the executor's job; classification must not
    grant them READ), and a trusted basename at an untrusted path
    floors at EXECUTE.
    """
    if not isinstance(argv, (list, tuple)) or not argv \
            or not all(isinstance(a, str) and a for a in argv):
        return EXECUTE
    prog_path = Path(argv[0])
    prog = prog_path.name
    if "/" in argv[0] and str(prog_path.parent) \
            not in _TRUSTED_PROG_DIRS:
        return EXECUTE
    if prog in _NETWORK_PROGRAMS:
        return NETWORK
    if prog in _CODE_PROGRAMS:
        return EXECUTE
    if prog == "git":
        if any(a.startswith(("ext::", "fd::")) for a in argv[1:]):
            return NETWORK
        sub, rest, floored = _git_subcommand(list(argv[1:]))
        if sub in _GIT_TRANSPORT:
            return NETWORK
        if floored:
            return EXECUTE
        if sub is None:
            return READ  # --version/--help style invocation
        if sub in _GIT_READONLY:
            for arg in rest:
                if arg == "-O" or arg.startswith("-O") \
                        or arg.lower().startswith(
                            _GIT_DANGEROUS_ARG_PREFIXES) \
                        or arg in ("-c", "-C") \
                        or (arg.startswith(("-c", "-C"))
                            and len(arg) > 2
                            and not arg.startswith("--")) \
                        or "::" in arg or arg.startswith("!"):
                    return EXECUTE
            return READ
        if sub == "commit":
            return COMMIT
        if sub in ("reset", "clean", "restore", "checkout", "rm",
                   "mv", "stash", "revert", "merge", "rebase",
                   "cherry-pick"):
            return ROLLBACK  # destructive: privileged (P1-4)
        if sub == "branch" and any(
                a in ("-D", "-d", "--delete") for a in rest):
            return ROLLBACK
        if sub in _GIT_WRITE:
            return EXECUTE  # git mutation is never plain WRITE
        return EXECUTE
    if prog in ("ls", "cat"):
        if any(_path_arg_escapes(a) for a in argv[1:]
               if not a.startswith("-") or "=" in a):
            return EXECUTE
        return READ
    if prog == "echo":
        return READ
    return EXECUTE


@dataclass(frozen=True)
class Action:
    action_class: str
    op: str
    principal: str = "system"
    provenance: str = TRUSTED_INSTRUCTION
    detail: dict = field(default_factory=dict)

    def digest(self) -> str:
        body = {
            "action_class": self.action_class, "op": self.op,
            "principal": self.principal, "provenance": self.provenance,
            "detail": self.detail,
        }
        canonical = json.dumps(body, sort_keys=True,
                               separators=(",", ":"), ensure_ascii=False,
                               default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


STRICT_LABEL = "strict (library default)"
OPT_OUT_LABEL = "OPT-OUT-OF-STRICT"


@dataclass(frozen=True)
class Decision:
    allowed: bool
    reason: str
    action_digest: str
    approved_by: str | None = None
    policy_label: str = STRICT_LABEL


@dataclass
class FirewallPolicy:
    """Explicit grants + approver. Default: strict.

    Strict is the library default (lane B): read/write granted,
    every privileged action needs digest-bound human approval.
    Any policy granting beyond strict is an opt-out and carries
    an explicit ``OPT-OUT-OF-STRICT`` label that rides on every
    Decision and ledger record -- widening grants can never be
    silent or unlabelled.
    """

    grants: frozenset = frozenset({READ, WRITE})
    approver: object = None  # callable(Action) -> bool | dict
    require_approval_for: frozenset = PRIVILEGED
    trusted_principals: frozenset = frozenset({"user", "system"})
    audit_required: bool = True
    label: str | None = None

    def __post_init__(self):
        self.grants = frozenset(self.grants)
        self.require_approval_for = frozenset(
            self.require_approval_for)
        self.trusted_principals = frozenset(
            self.trusted_principals)
        beyond_strict = bool(
            self.grants - frozenset({READ, WRITE}))
        if self.label is None:
            self.label = (
                f"{OPT_OUT_LABEL}: custom grants "
                f"{sorted(self.grants)}"
                if beyond_strict else STRICT_LABEL)
        if not isinstance(self.label, str) \
                or not self.label.strip():
            raise ValueError("firewall policy label is required")
        if beyond_strict and OPT_OUT_LABEL not in self.label:
            # A caller-supplied friendly label must not launder
            # an opt-out into looking like the strict default.
            self.label = f"{OPT_OUT_LABEL}: {self.label}"

    @property
    def is_strict(self) -> bool:
        return not (self.grants - frozenset({READ, WRITE}))

    @classmethod
    def strict(cls, approver=None) -> "FirewallPolicy":
        """Deny every privileged action unless a human approves it."""
        return cls(grants=frozenset({READ, WRITE}),
                   approver=approver, label=STRICT_LABEL)

    @classmethod
    def trusted_task(cls, approver=None) -> "FirewallPolicy":
        """OPT-OUT of strict: full grants for a trusted task;
        untrusted provenance and sensitive writes still need
        per-action human approval. Labelled and warned, never
        a silent default."""
        warnings.warn(
            "FirewallPolicy.trusted_task() is an explicit "
            "OPT-OUT-OF-STRICT: privileged actions are granted "
            "without per-action approval for trusted principals",
            UserWarning, stacklevel=2)
        return cls(
            grants=frozenset(
                {READ, WRITE, EXECUTE, COMMIT, ROLLBACK}),
            approver=approver,
            label=f"{OPT_OUT_LABEL}: trusted_task")


class _NoFirewallOptOut:
    """Sentinel for explicitly disabling the firewall.

    Passing ``firewall=NO_FIREWALL_OPT_OUT`` to GitSandbox is
    the only way to run without the strict default gate, and
    the sandbox records this label in its status. ``None``
    means strict, never "no gate".
    """

    label = (f"{OPT_OUT_LABEL}: NO_FIREWALL "
             "(confused-deputy gate disabled by caller)")

    def __repr__(self):
        return f"NO_FIREWALL_OPT_OUT({self.label})"


NO_FIREWALL_OPT_OUT = _NoFirewallOptOut()


def default_firewall(approver=None, ledger=None,
                     task_id="task") -> "PrivilegedActionFirewall":
    """The library-default firewall: strict policy."""
    return PrivilegedActionFirewall(
        FirewallPolicy.strict(approver=approver),
        ledger=ledger, task_id=task_id)


class PrivilegedActionFirewall:
    def __init__(self, policy: FirewallPolicy | None = None, ledger=None,
                 task_id: str = "task"):
        self.policy = policy or FirewallPolicy.strict()
        self.ledger = ledger
        self.task_id = task_id
        self._consumed_approvals: set = set()
        self._approval_lock = threading.Lock()

    # -- approval ------------------------------------------------------
    def _ask_approver(self, action: Action):
        """Returns (approved, approved_by, reason)."""
        approver = self.policy.approver
        if approver is None:
            return (False, None, "no approver configured")
        if action.digest() in self._consumed_approvals:
            return (False, None, "approval already consumed (replay)")
        try:
            verdict = approver(action)
        except Exception as e:  # approver failure = fail closed
            return (False, None, f"approver error: {e}")
        if isinstance(verdict, dict):
            if not verdict.get("approved_by"):
                return (False, None, "approval missing approved_by")
            if verdict.get("action_digest") != action.digest():
                return (False, None, "approval digest mismatch")
            with self._approval_lock:
                if action.digest() in self._consumed_approvals:
                    return (False, None,
                            "approval already consumed (replay)")
                self._consumed_approvals.add(action.digest())
            return (True, str(verdict["approved_by"]),
                    "human approval (digest-bound)")
        if verdict:
            return (False, None,
                    "approval not digest-bound (bare boolean refused)")
        return (False, None, "approval denied")

    # -- signed approval tokens (v0.5.4 P0-3) -------------------------
    def mint_approval_token(self, action: Action, approved_by: str,
                            ttl_seconds: float = 300) -> dict:
        """Harness-only: mint a digest-bound, expiring, single-use
        token after a verified human approval (e.g. a signed plan
        manifest). A bare ``preapproved_by`` string no longer
        satisfies anything."""
        from mothership_trust.authority import _resolve_key
        key = _resolve_key(create=True)
        material = {"approved_by": approved_by,
                    "action_digest": action.digest(),
                    "nonce": secrets.token_hex(16),
                    "expires_at": time.time() + ttl_seconds}
        blob = json.dumps({"domain": "executor-approval-token",
                           "body": material}, sort_keys=True,
                          separators=(",", ":")).encode()
        return dict(material, signature=hmac.new(
            key, blob, hashlib.sha256).hexdigest())

    def _verify_token(self, action: Action, token):
        if not isinstance(token, dict):
            return (False, None, "approval token required "
                                 "(string preapproval refused)")
        if token.get("action_digest") != action.digest():
            return (False, None, "approval token digest mismatch")
        expires = token.get("expires_at")
        if not isinstance(expires, (int, float)) \
                or expires <= time.time():
            return (False, None, "approval token expired")
        nonce = token.get("nonce")
        if not nonce or nonce in self._consumed_approvals:
            return (False, None, "approval token replayed")
        try:
            from mothership_trust.authority import _resolve_key
            key = _resolve_key(create=False)
        except Exception:
            key = None
        if key is None:
            return (False, None, "no harness key to verify token")
        material = {k: token.get(k) for k in
                    ("approved_by", "action_digest", "nonce",
                     "expires_at")}
        blob = json.dumps({"domain": "executor-approval-token",
                           "body": material}, sort_keys=True,
                          separators=(",", ":")).encode()
        expected = hmac.new(key, blob, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(str(token.get("signature") or ""),
                                   expected):
            return (False, None, "approval token signature invalid")
        with self._approval_lock:
            if nonce in self._consumed_approvals:
                return (False, None, "approval token replayed")
            self._consumed_approvals.add(nonce)
        return (True, str(token["approved_by"]),
                "signed approval token (digest-bound, single-use)")

    # -- decision --------------------------------------------------------
    def authorize(self, action: Action,
                  approval_token: dict | None = None) -> Decision:
        """Decide one action. ``approval_token`` must be a signed,
        digest-bound, single-use token from mint_approval_token;
        NETWORK is still always denied."""
        policy = self.policy
        digest = action.digest()
        cls = action.action_class
        privileged = cls in PRIVILEGED

        def approve_or_deny(why: str) -> Decision:
            if approval_token is not None:
                ok, by, reason = self._verify_token(
                    action, approval_token)
                return Decision(ok, f"{why}; {reason}", digest,
                                by, policy.label)
            ok, by, reason = self._ask_approver(action)
            if ok:
                return Decision(True, f"{why}; {reason}", digest,
                                by, policy.label)
            return Decision(False, f"{why}; {reason}", digest,
                            None, policy.label)

        if cls == NETWORK:
            decision = Decision(False, "network is always denied",
                                digest, None, policy.label)
        elif cls == WRITE_SENSITIVE:
            decision = approve_or_deny(
                "sensitive write requires per-action human approval")
        elif privileged and action.provenance == UNTRUSTED_CONTENT:
            decision = approve_or_deny(
                "privileged action from untrusted content "
                "(confused-deputy guard)")
        elif privileged and action.principal not in policy.trusted_principals:
            decision = approve_or_deny(
                f"privileged action from untrusted principal "
                f"{action.principal!r}")
        elif cls not in policy.grants:
            if cls in policy.require_approval_for:
                decision = approve_or_deny(
                    f"action class {cls!r} not granted")
            else:
                decision = Decision(
                    False, f"action class {cls!r} not granted",
                    digest, None, policy.label)
        else:
            decision = Decision(
                True,
                f"granted ({cls}) under {policy.label}",
                digest, None, policy.label)

        if self.ledger is not None:
            try:
                self.ledger.record(
                    task_id=self.task_id, op=f"firewall:{action.op}",
                    action_class=cls,
                    status="allowed" if decision.allowed else "denied",
                    principal=action.principal,
                    provenance=action.provenance,
                    detail={"reason": decision.reason,
                            "policy_label": policy.label,
                            "action_digest": digest,
                            "approved_by": decision.approved_by,
                            **action.detail})
            except Exception as e:
                if decision.allowed and policy.audit_required:
                    return Decision(
                        False,
                        f"audit write failed, failing closed: {e}",
                        digest, None, policy.label)
        return decision
