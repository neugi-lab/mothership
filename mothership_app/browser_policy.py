"""Browser egress policy (M4) + browser skill registry (M5).

One owner for browser-lane policy state. This module is NOT a
second browser (BrowserController still drives CDP), NOT a
second sandbox/egress proxy (mothership_executor.isolation
still owns sandboxed-code egress; its host normalisation is
reused here), and NOT a second MCP registry (a browser skill
has no transport, no initialize/tools-list probe and no
server to launch, so forcing it into mcp-servers.json would
fake MCP semantics). What M5 reuses from the MCP registry is
the proven machinery: descriptor_hash + PinStore pins (same
mcp-pins.json, namespace "browser-skill"), bound human stamps
for pinning, born-disabled, needs_reapprove on descriptor
change, per-skill quota, atomic JSON persistence under the
portable file lock, and a bounded secret-free audit log.

M4 egress policy judges agent-initiated external browser
actions, per host and method class:

- method GET: navigate / tab_open / back / forward / reload
  (a navigation the agent starts);
- method INTERACT: click / type / fill / press on an external
  tab (may trigger any HTTP method, including a form POST;
  the class name says so instead of pretending it is POST).

Rules are explicit allow/deny per host pattern (exact host or
*.domain, subdomains only, same matching shape as the
executor allowlist) and method subset. Deny beats allow beats
default. The default is "approval" -- the pre-M4 behaviour,
external agent actions ask the human -- and the human may set
it to "deny". Default "allow" is refused: skipping approval
must be an explicit per-host rule, never a global switch.
An allow rule skips the approval card for exactly that
host/method; a deny rule refuses even with an approval card
minted before the rule existed. Loopback/non-external actions
are outside the policy (existing behaviour unchanged).

Human takeover is never blocked by this policy: manual
actions proceed and the decision is recorded as manual with
the would-be agent decision, so the record exists without
the human's hand being gated by a rule written for the agent.

Every decision is appended to browser-audit.jsonl (bounded,
one rotated generation): timestamp, event, action, method,
normalised host, decision, rule id, source, tab/skill ids.
Never the URL path/query, never typed text, selectors, refs
or any credential shape. If the audit cannot be written, an
agent external action fails closed; a manual action still
proceeds and the failure is surfaced to the caller instead
of being silent.

Honest residual: this is an action gate, not a network
proxy. Page-initiated egress (subresources, fetch/XHR, form
posts the page itself makes, redirects after an allowed
navigation) is not intercepted; the network ring buffer (M3)
observes it read-only. DNS answers are not pinned here --
the browser resolves, so a host that rebinds to a private
address is the browser's resolution, judged only by the
hostname the agent asked for. Numeric address spellings
(2130706433) can never match an allow rule.

M5 skills are declarative step lists over the one existing
BROWSER_TOOL_SCHEMA. A skill descriptor is pinned by hash;
editing it auto-disables the skill until a human re-approves
the new hash and toggles it on again. Scope is explicit:
scope.tools must equal the tools the steps use, scope.hosts
bounds every external host a step may touch (empty = no
external host), scope.max_steps caps the run. Steps carry
literal arguments only, validated against the tool schema;
secret-shaped values are refused so a descriptor never stores
a credential, and a literal snapshot ref is refused because
refs die with their document -- use "$snapshot:<element
name>" and the runner resolves it against a fresh snapshot,
requiring exactly one match. Execution lives in app_server
and re-enters the existing browser_action owner per step, so
takeover, approval and this egress policy apply to every
step exactly as to a direct agent action; a skill cannot
bypass any of them.
"""
import errno
import json
import os
import pathlib
import re
import secrets
import threading
import time
from urllib.parse import urlparse

from mothership_executor.isolation import normalise_egress_host
from mothership_mcp.client import PinStore, pin_stamp_payload
from mothership_mcp.protocol import descriptor_hash
from mothership_portable_lock import flock_exclusive

from .browser_control import (
    BROWSER_TOOL_SCHEMA, LOOPBACK_HOSTS, is_external_url,
    validate_navigate_url)
from .chat_actions import validate_browser_tool_arguments

EGRESS_FILE = "browser-egress.json"
SKILLS_FILE = "browser-skills.json"
PIN_FILE = "mcp-pins.json"  # shared with McpRegistry
AUDIT_FILE = "browser-audit.jsonl"
AUDIT_MAX_BYTES = 256 * 1024  # plus one rotated generation
MAX_RULES = 200
MAX_SKILLS = 50
MAX_STEPS = 20
MAX_DESCRIPTION = 500
RUN_QUOTA = 10    # skill runs per skill per RUN_WINDOW
RUN_WINDOW = 60
METHODS = ("GET", "INTERACT")
ACTION_METHOD = {
    "navigate": "GET", "tab_open": "GET", "back": "GET",
    "forward": "GET", "reload": "GET",
    "click": "INTERACT", "type": "INTERACT",
    "fill": "INTERACT", "press": "INTERACT",
    "human_click": "INTERACT", "human_type": "INTERACT",
    "human_key": "INTERACT",
}
_SKILL_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
_SNAPSHOT_REF_PREFIX = "$snapshot:"
_TOOLS = {tool["name"]: tool for tool in BROWSER_TOOL_SCHEMA}


class BrowserPolicyError(ValueError):
    """Policy/skill refusal with HTTP status + stable code."""

    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.status = status
        self.code = code or "browser.policy"


def _secret_shaped(text):
    """True when the canonical redactor would change text.
    Fail closed: no redactor, treat as shaped."""
    if not isinstance(text, str) or not text:
        return False
    if "[redacted]" in text.lower():
        return True
    try:
        from injection_defense import redact_secrets
    except Exception:
        return True
    return redact_secrets(text) != text


def validate_host_pattern(pattern):
    """Exact host or *.domain -> normalised pattern.

    Loopback patterns are refused: loopback actions are not
    external and never reach this policy, so a rule for them
    would silently do nothing."""
    if not isinstance(pattern, str) or not pattern.strip():
        raise BrowserPolicyError("host pattern is required")
    pattern = pattern.strip().lower()
    wildcard = pattern.startswith("*.")
    bare = normalise_egress_host(
        pattern[2:] if wildcard else pattern)
    if bare is None:
        raise BrowserPolicyError(
            f"host pattern {pattern!r} is not a valid host "
            "or *.domain (no scheme, port, path or other "
            "wildcards)")
    if bare in LOOPBACK_HOSTS:
        raise BrowserPolicyError(
            "loopback hosts are not external; egress rules "
            "and skill host scope cover external hosts only")
    return ("*." + bare) if wildcard else bare


def host_matches(pattern, host):
    """*.domain matches subdomains only, never the apex --
    same shape as the executor egress allowlist."""
    if pattern.startswith("*."):
        bare = pattern[2:]
        return host != bare and host.endswith("." + bare)
    return host == pattern


def _numeric_spelling(host):
    """2130706433 / 0x7f000001 style labels: browsers resolve
    these as addresses, so they must never match an allow."""
    return all(re.fullmatch(r"0[xX][0-9a-fA-F]+|[0-9]+", label)
               for label in host.split("."))


def action_host(url):
    """Normalised host of a URL, or None. Path/query/userinfo
    are dropped here and never reach policy or audit."""
    try:
        parsed = urlparse(url or "")
    except ValueError:
        return None
    if not parsed.hostname:
        return None
    return normalise_egress_host(parsed.hostname)


class BrowserPolicy:
    """Egress rules + skill registry + shared audit, one
    instance per app home. Persistence mirrors McpRegistry:
    atomic replace under in-process + portable file locks,
    corrupt files fail closed and are never overwritten."""

    def __init__(self, home):
        self.home = pathlib.Path(home).expanduser()
        self.egress_path = self.home / EGRESS_FILE
        self.skills_path = self.home / SKILLS_FILE
        self.pin_path = self.home / PIN_FILE
        self._lock = threading.RLock()

    # -- persistence ------------------------------------------
    def _load(self, path, empty, validate, label):
        if not path.exists():
            return empty()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise BrowserPolicyError(
                f"{label} file is unreadable "
                f"({type(exc).__name__}); refusing to "
                "overwrite it or guess a policy",
                status=500, code="browser.policy_corrupt"
            ) from None
        validate(data)
        return data

    def _save(self, path, data):
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(
            f".{path.name}-{os.getpid()}-"
            f"{secrets.token_hex(4)}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink()
        if os.name != "nt":
            # Directory fsync makes the replace durable;
            # filesystems that cannot fsync a directory say
            # EINVAL/ENOTSUP and the file fsync above stands.
            try:
                dir_fd = os.open(self.home, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError as exc:
                if exc.errno not in (errno.EINVAL,
                                     errno.ENOTSUP,
                                     errno.EOPNOTSUPP):
                    raise

    def _mutate(self, path, empty, validate, label, fn):
        with self._lock:
            self.home.mkdir(parents=True, exist_ok=True)
            lock_fd = os.open(
                self.home / f".{path.name}.lock",
                os.O_CREAT | os.O_RDWR, 0o600)
            try:
                flock_exclusive(lock_fd)
                data = self._load(path, empty, validate, label)
                result = fn(data)
                self._save(path, data)
                return result
            except BrowserPolicyError:
                raise
            except OSError as exc:
                raise BrowserPolicyError(
                    f"{label} could not be written "
                    f"({type(exc).__name__})", status=500,
                    code="browser.policy_corrupt") from None
            finally:
                os.close(lock_fd)

    def _read(self, path, empty, validate, label):
        with self._lock:
            return self._load(path, empty, validate, label)

    # -- audit: bounded, secret-free, fixed vocabulary --------
    def audit(self, event, **fields):
        """Append one decision/registry line. Only whitelisted
        fields, each capped; raises BrowserPolicyError when
        the line cannot be written so callers can fail closed
        (agent) or surface it (manual)."""
        record = {"ts": round(time.time(), 3), "event": event}
        for key in ("action", "method", "host", "decision",
                    "rule_id", "source", "tab_id", "skill_id",
                    "tool", "detail"):
            value = fields.get(key)
            if value is not None:
                record[key] = str(value)[:120]
        if fields.get("step") is not None:
            record["step"] = int(fields["step"])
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
                raise BrowserPolicyError(
                    "browser audit log could not be written "
                    f"({type(exc).__name__})", status=500,
                    code="browser.audit_failed") from None

    def audit_tail(self, limit=50):
        limit = max(1, min(int(limit), 200))
        path = self.home / AUDIT_FILE
        try:
            lines = path.read_text(
                encoding="utf-8", errors="replace"
            ).splitlines()
        except OSError:
            return []
        out = []
        for line in lines[-limit:]:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict):
                out.append(entry)
        return out

    # -- M4: egress policy -------------------------------------
    @staticmethod
    def _empty_egress():
        return {"version": 1, "default": "approval",
                "rules": []}

    @staticmethod
    def _validate_egress(data):
        if not isinstance(data, dict) \
                or data.get("default") not in (
                    "approval", "deny") \
                or not isinstance(data.get("rules"), list) \
                or not all(
                    isinstance(r, dict)
                    and isinstance(r.get("id"), str)
                    and r.get("effect") in ("allow", "deny")
                    and isinstance(r.get("host"), str)
                    and isinstance(r.get("methods"), list)
                    and r["methods"]
                    and all(m in METHODS
                            for m in r["methods"])
                    for r in data["rules"]):
            raise BrowserPolicyError(
                "browser egress policy file has an unexpected "
                "shape; refusing to guess a policy",
                status=500, code="browser.policy_corrupt")

    def _egress(self):
        return self._read(self.egress_path, self._empty_egress,
                          self._validate_egress,
                          "browser egress policy")

    def egress_view(self):
        data = self._egress()
        return {
            "default": data["default"],
            "rules": [dict(r) for r in data["rules"]],
            "methods": list(METHODS),
            "note": "allow skips the approval card for that "
                    "host/method, deny refuses even with a "
                    "card, default approval asks the human "
                    "(pre-M4 behaviour). Human takeover is "
                    "recorded, never blocked. Page-initiated "
                    "subresource egress is observed in the "
                    "network buffer, not intercepted.",
            "audit_tail": self.audit_tail(20),
        }

    def add_egress_rule(self, body):
        if not isinstance(body, dict) \
                or set(body) != {"effect", "host", "methods"}:
            raise BrowserPolicyError(
                "egress rule needs exactly "
                "{effect, host, methods}")
        effect = body["effect"]
        if effect not in ("allow", "deny"):
            raise BrowserPolicyError(
                "effect must be 'allow' or 'deny'")
        host = validate_host_pattern(body["host"])
        methods = body["methods"]
        if not isinstance(methods, list) or not methods \
                or not all(isinstance(m, str) for m in methods):
            raise BrowserPolicyError(
                "methods must be a non-empty list drawn from "
                "GET, INTERACT, or ['*'] for both")
        if methods == ["*"]:
            methods = list(METHODS)
        elif any(m not in METHODS for m in methods):
            raise BrowserPolicyError(
                "methods must be drawn from GET, INTERACT, "
                "or ['*'] for both")
        methods = [m for m in METHODS if m in methods]

        def fn(data):
            if len(data["rules"]) >= MAX_RULES:
                raise BrowserPolicyError(
                    f"egress policy is full ({MAX_RULES} "
                    "rules)", status=409)
            for rule in data["rules"]:
                if rule["effect"] == effect \
                        and rule["host"] == host \
                        and rule["methods"] == methods:
                    raise BrowserPolicyError(
                        "an identical egress rule already "
                        "exists", status=409)
            rule = {"id": "egr_" + secrets.token_hex(6),
                    "effect": effect, "host": host,
                    "methods": methods,
                    "created_at": int(time.time())}
            data["rules"].append(rule)
            return dict(rule)
        rule = self._mutate(
            self.egress_path, self._empty_egress,
            self._validate_egress, "browser egress policy", fn)
        self.audit("egress_rule_added", host=host,
                   rule_id=rule["id"],
                   detail=f"{effect}:{'/'.join(methods)}")
        return rule

    def remove_egress_rule(self, rule_id):
        def fn(data):
            kept = [r for r in data["rules"]
                    if r["id"] != rule_id]
            if len(kept) == len(data["rules"]):
                raise BrowserPolicyError(
                    f"unknown egress rule {rule_id!r}",
                    status=404)
            data["rules"] = kept
            return {"removed": rule_id}
        result = self._mutate(
            self.egress_path, self._empty_egress,
            self._validate_egress, "browser egress policy", fn)
        self.audit("egress_rule_removed", rule_id=rule_id)
        return result

    def set_egress_default(self, body):
        if not isinstance(body, dict) \
                or set(body) != {"default"}:
            raise BrowserPolicyError(
                "egress default needs exactly {default}")
        default = body["default"]
        if default == "allow":
            raise BrowserPolicyError(
                "default 'allow' is refused: skipping "
                "approval must be an explicit per-host allow "
                "rule, never a global switch")
        if default not in ("approval", "deny"):
            raise BrowserPolicyError(
                "default must be 'approval' or 'deny'")

        def fn(data):
            data["default"] = default
            return {"default": default}
        result = self._mutate(
            self.egress_path, self._empty_egress,
            self._validate_egress, "browser egress policy", fn)
        self.audit("egress_default_changed", detail=default)
        return result

    def egress_decide(self, url, action, source="agent"):
        """Decision dict for one action on url. Pure read of
        the policy; the caller records it via audit_decision
        and enforces it. Corrupt policy raises (fail closed
        for the agent; the caller still lets manual through).
        """
        method = ACTION_METHOD.get(action)
        if method is None or not is_external_url(url or ""):
            return {"external": False, "host": None,
                    "method": method, "decision": "not_external",
                    "rule_id": None, "would_be": None}
        host = action_host(url)
        if host is None:
            # External by scheme but unparseable host: never
            # allow-rule it; approval (or manual record) only.
            decision, rule_id = "approval", None
        else:
            data = self._egress()
            decision, rule_id = None, None
            for effect in ("deny", "allow"):
                for rule in data["rules"]:
                    if rule["effect"] != effect \
                            or method not in rule["methods"] \
                            or not host_matches(
                                rule["host"], host):
                        continue
                    if effect == "allow" \
                            and _numeric_spelling(host):
                        continue
                    decision, rule_id = effect, rule["id"]
                    break
                if decision:
                    break
            if decision is None:
                decision = data["default"]
        if source == "manual":
            return {"external": True, "host": host,
                    "method": method, "decision": "manual",
                    "rule_id": rule_id, "would_be": decision}
        return {"external": True, "host": host,
                "method": method, "decision": decision,
                "rule_id": rule_id, "would_be": None}

    def audit_decision(self, decision, action, source,
                       tab_id=None, skill_id=None):
        """Record one external decision. Raises on audit
        failure; not_external decisions are not recorded."""
        if not decision.get("external"):
            return
        self.audit(
            "egress_decision", action=action,
            method=decision.get("method"),
            host=decision.get("host") or "unparseable",
            decision=decision.get("decision"),
            rule_id=decision.get("rule_id"), source=source,
            tab_id=tab_id, skill_id=skill_id,
            detail=(f"would_be:{decision['would_be']}"
                    if decision.get("would_be") else None))

    # -- M5: skill registry ------------------------------------
    @staticmethod
    def _empty_skills():
        return {"version": 1, "skills": []}

    @staticmethod
    def _validate_skills(data):
        if not isinstance(data, dict) \
                or not isinstance(data.get("skills"), list) \
                or not all(
                    isinstance(s, dict)
                    and isinstance(s.get("id"), str)
                    and isinstance(s.get("descriptor"), dict)
                    and isinstance(s.get("enabled"), bool)
                    for s in data["skills"]):
            raise BrowserPolicyError(
                "browser skill registry file has an "
                "unexpected shape; refusing to guess",
                status=500, code="browser.policy_corrupt")
        ids = [s["id"] for s in data["skills"]]
        if len(set(ids)) != len(ids):
            raise BrowserPolicyError(
                "browser skill registry lists a skill twice; "
                "refusing to guess", status=500,
                code="browser.policy_corrupt")

    def _skills(self):
        return self._read(self.skills_path, self._empty_skills,
                          self._validate_skills,
                          "browser skill registry")

    @staticmethod
    def validate_descriptor(body):
        """Normalised descriptor, or BrowserPolicyError.
        Only BROWSER_TOOL_SCHEMA tools, literal arguments,
        no secret shapes, explicit scope."""
        if not isinstance(body, dict) \
                or set(body) != {"name", "description",
                                 "steps", "scope"}:
            raise BrowserPolicyError(
                "skill descriptor needs exactly {name, "
                "description, steps, scope}")
        name = body["name"]
        if not isinstance(name, str) \
                or not _SKILL_NAME_RE.match(name):
            raise BrowserPolicyError(
                "skill name must be a slug: lowercase letter, "
                "then letters/digits/_/- (2..64 chars)")
        description = body["description"]
        if not isinstance(description, str) \
                or not description.strip() \
                or len(description) > MAX_DESCRIPTION \
                or any(ord(c) < 32 or ord(c) == 127
                       for c in description):
            raise BrowserPolicyError(
                f"description must be 1..{MAX_DESCRIPTION} "
                "printable chars")
        if _secret_shaped(description):
            raise BrowserPolicyError(
                "description carries a secret shape; secrets "
                "are never stored in a skill descriptor")
        steps = body["steps"]
        if not isinstance(steps, list) \
                or not 1 <= len(steps) <= MAX_STEPS:
            raise BrowserPolicyError(
                f"steps must be a list of 1..{MAX_STEPS}")
        clean_steps = []
        for index, step in enumerate(steps):
            if not isinstance(step, dict) \
                    or set(step) != {"tool", "arguments"}:
                raise BrowserPolicyError(
                    f"step {index} needs exactly "
                    "{tool, arguments}")
            tool = _TOOLS.get(step["tool"]) \
                if isinstance(step["tool"], str) else None
            if tool is None:
                raise BrowserPolicyError(
                    f"step {index}: unknown browser tool "
                    f"{step['tool']!r}; only the existing "
                    "BROWSER_TOOL_SCHEMA tools may be called")
            arguments = step["arguments"]
            if not isinstance(arguments, dict):
                raise BrowserPolicyError(
                    f"step {index}: arguments must be an "
                    "object")
            ref = arguments.get("ref")
            if isinstance(ref, str) and ref.startswith(
                    _SNAPSHOT_REF_PREFIX):
                if not ref[len(_SNAPSHOT_REF_PREFIX):].strip():
                    raise BrowserPolicyError(
                        f"step {index}: $snapshot: needs an "
                        "element name")
            elif "ref" in arguments:
                raise BrowserPolicyError(
                    f"step {index}: a literal snapshot ref "
                    "dies with its document; use "
                    "\"$snapshot:<element name>\" so the "
                    "runner resolves it against a fresh "
                    "snapshot")
            # Validate with a placeholder ref of valid shape;
            # the real ref is resolved at run time and the
            # resolved call re-enters browser_action.
            probe = dict(arguments)
            if isinstance(ref, str) and ref.startswith(
                    _SNAPSHOT_REF_PREFIX):
                probe["ref"] = "e1_1"
            error = validate_browser_tool_arguments(
                tool, probe)
            if error:
                raise BrowserPolicyError(
                    f"step {index}: {error}")
            for key, value in arguments.items():
                if isinstance(value, str) \
                        and _secret_shaped(value):
                    raise BrowserPolicyError(
                        f"step {index}: argument {key!r} "
                        "carries a secret shape; secrets "
                        "belong in the vault, never in a "
                        "skill descriptor")
            if tool["action"] in ("navigate", "tab_open") \
                    and arguments.get("url") is not None:
                try:
                    validate_navigate_url(arguments["url"])
                except ValueError as exc:
                    raise BrowserPolicyError(
                        f"step {index}: {exc}") from None
            clean_steps.append({
                "tool": tool["name"],
                "arguments": dict(arguments)})
        scope = body["scope"]
        if not isinstance(scope, dict) \
                or set(scope) != {"tools", "hosts",
                                  "max_steps"}:
            raise BrowserPolicyError(
                "scope needs exactly {tools, hosts, "
                "max_steps}")
        used = sorted({s["tool"] for s in clean_steps})
        if not isinstance(scope["tools"], list) \
                or sorted(set(scope["tools"])) != used \
                or len(scope["tools"]) != len(used):
            raise BrowserPolicyError(
                "scope.tools must list exactly the tools the "
                f"steps use ({', '.join(used)}); unused or "
                "missing scope is refused")
        if not isinstance(scope["hosts"], list) \
                or len(scope["hosts"]) > 50:
            raise BrowserPolicyError(
                "scope.hosts must be a list of at most 50 "
                "host patterns (empty = no external host)")
        hosts = [validate_host_pattern(h)
                 for h in scope["hosts"]]
        if len(set(hosts)) != len(hosts):
            raise BrowserPolicyError(
                "scope.hosts lists a pattern twice")
        max_steps = scope["max_steps"]
        if isinstance(max_steps, bool) \
                or not isinstance(max_steps, int) \
                or not len(clean_steps) <= max_steps \
                <= MAX_STEPS:
            raise BrowserPolicyError(
                f"scope.max_steps must be between the step "
                f"count ({len(clean_steps)}) and {MAX_STEPS}")
        return {"name": name,
                "description": description.strip(),
                "steps": clean_steps,
                "scope": {"tools": used, "hosts": hosts,
                          "max_steps": max_steps}}

    @staticmethod
    def _pin_descriptor(skill_id, descriptor):
        return {"name": skill_id, "descriptor": descriptor}

    def _pin_status(self, skill_id, descriptor):
        try:
            state = PinStore(self.pin_path).status(
                "browser-skill",
                self._pin_descriptor(skill_id, descriptor))
        except Exception:
            return "needs_reapprove"
        return {"pinned": "pinned", "new": "unpinned"}.get(
            state, "needs_reapprove")

    def _skill_view(self, entry):
        descriptor = entry["descriptor"]
        pin_status = self._pin_status(entry["id"], descriptor)
        return {
            "id": entry["id"],
            "name": descriptor.get("name"),
            "description": descriptor.get("description"),
            "steps": descriptor.get("steps"),
            "scope": descriptor.get("scope"),
            "enabled": bool(entry.get("enabled"))
            and pin_status == "pinned",
            "stored_enabled": bool(entry.get("enabled")),
            "pin_status": pin_status,
            "descriptor_hash": descriptor_hash(
                self._pin_descriptor(entry["id"], descriptor)),
        }

    @staticmethod
    def _find_skill(data, skill_id):
        for entry in data["skills"]:
            if entry["id"] == skill_id:
                return entry
        raise BrowserPolicyError(
            f"unknown browser skill {skill_id!r}", status=404)

    def list_skills(self):
        data = self._skills()
        return {"skills": [self._skill_view(s)
                           for s in data["skills"]],
                "note": "skills are born disabled; enabling "
                        "pins the descriptor hash. Every step "
                        "re-enters browser_action, so takeover, "
                        "approval and egress policy still apply."}

    def add_skill(self, body):
        descriptor = self.validate_descriptor(body)

        def fn(data):
            if len(data["skills"]) >= MAX_SKILLS:
                raise BrowserPolicyError(
                    f"skill registry is full ({MAX_SKILLS})",
                    status=409)
            if any(s["descriptor"].get("name")
                   == descriptor["name"]
                   for s in data["skills"]):
                raise BrowserPolicyError(
                    f"a browser skill named "
                    f"{descriptor['name']!r} already exists",
                    status=409)
            entry = {"id": "skill_" + secrets.token_hex(6),
                     "descriptor": descriptor,
                     "enabled": False, "run_events": []}
            data["skills"].append(entry)
            return entry
        entry = self._mutate(
            self.skills_path, self._empty_skills,
            self._validate_skills, "browser skill registry", fn)
        view = self._skill_view(entry)
        self.audit("skill_added", skill_id=entry["id"],
                   detail=descriptor["name"])
        return view

    def update_skill(self, skill_id, body):
        descriptor = self.validate_descriptor(body)

        def fn(data):
            entry = self._find_skill(data, skill_id)
            if any(s["id"] != skill_id
                   and s["descriptor"].get("name")
                   == descriptor["name"]
                   for s in data["skills"]):
                raise BrowserPolicyError(
                    f"a browser skill named "
                    f"{descriptor['name']!r} already exists",
                    status=409)
            entry["descriptor"] = descriptor
            # A changed descriptor revokes the enable until
            # a human re-approves the new hash (MCP pattern).
            entry["enabled"] = False
            return entry
        entry = self._mutate(
            self.skills_path, self._empty_skills,
            self._validate_skills, "browser skill registry", fn)
        view = self._skill_view(entry)
        self.audit("skill_updated", skill_id=skill_id,
                   detail=view["pin_status"])
        return view

    def _pin_skill(self, skill_id, descriptor, stamp_factory):
        pin = self._pin_descriptor(skill_id, descriptor)
        digest = descriptor_hash(pin)
        try:
            PinStore(self.pin_path).pin(
                "browser-skill", pin, pinned_by="local-ui",
                provenance=stamp_factory(
                    "mcp_pin",
                    pin_stamp_payload(
                        "browser-skill", skill_id, digest),
                    f"browser-skill::{skill_id}"))
        except BrowserPolicyError:
            raise
        except Exception as exc:
            raise BrowserPolicyError(
                "could not pin skill descriptor: "
                f"{type(exc).__name__}", status=409) from None
        return digest

    def toggle_skill(self, skill_id, body, stamp_factory):
        if not isinstance(body, dict) \
                or set(body) != {"enabled"} \
                or not isinstance(body["enabled"], bool):
            raise BrowserPolicyError(
                "toggle needs exactly {enabled: true|false}")
        enabled = body["enabled"]
        entry = self._find_skill(self._skills(), skill_id)
        descriptor = entry["descriptor"]
        # Re-validate on enable: a hand-edited registry file
        # must not bless a descriptor the API would refuse.
        descriptor = self.validate_descriptor(descriptor)
        if enabled:
            pin_status = self._pin_status(skill_id, descriptor)
            if pin_status == "needs_reapprove":
                self.audit("skill_toggle_blocked",
                           skill_id=skill_id,
                           detail="needs_reapprove")
                raise BrowserPolicyError(
                    "needs_reapprove: the skill descriptor "
                    "changed since its pin; review the new "
                    "descriptor hash and re-approve explicitly "
                    "before enabling", status=409,
                    code="browser.skill_needs_reapprove")
            if pin_status == "unpinned":
                self._pin_skill(skill_id, descriptor,
                                stamp_factory)

        def fn(data):
            current = self._find_skill(data, skill_id)
            if current["descriptor"] != descriptor:
                raise BrowserPolicyError(
                    "skill changed while toggling; review "
                    "the new descriptor and toggle again",
                    status=409)
            current["enabled"] = enabled
            return current
        entry = self._mutate(
            self.skills_path, self._empty_skills,
            self._validate_skills, "browser skill registry", fn)
        view = self._skill_view(entry)
        self.audit("skill_toggled", skill_id=skill_id,
                   detail="enabled" if enabled else "disabled")
        return view

    def reapprove_skill(self, skill_id, stamp_factory):
        entry = self._find_skill(self._skills(), skill_id)
        descriptor = self.validate_descriptor(
            entry["descriptor"])
        self._pin_skill(skill_id, descriptor, stamp_factory)

        def fn(data):
            current = self._find_skill(data, skill_id)
            if current["descriptor"] != descriptor:
                raise BrowserPolicyError(
                    "skill changed while re-approving; review "
                    "the new descriptor and re-approve again",
                    status=409)
            current["enabled"] = False
            return current
        entry = self._mutate(
            self.skills_path, self._empty_skills,
            self._validate_skills, "browser skill registry", fn)
        view = self._skill_view(entry)
        self.audit("skill_reapproved", skill_id=skill_id)
        return view

    def remove_skill(self, skill_id):
        def fn(data):
            entry = self._find_skill(data, skill_id)
            data["skills"] = [s for s in data["skills"]
                              if s["id"] != skill_id]
            return {"removed": entry["id"]}
        result = self._mutate(
            self.skills_path, self._empty_skills,
            self._validate_skills, "browser skill registry", fn)
        self.audit("skill_removed", skill_id=skill_id)
        return result

    def authorize_skill_run(self, skill_id, count_quota=True):
        """Gate a run must pass before step 1 (and, without
        quota, before resuming): enabled, descriptor valid
        and pinned as reviewed, inside the run quota.
        Executes nothing."""
        now = time.time()

        def fn(data):
            entry = self._find_skill(data, skill_id)
            descriptor = self.validate_descriptor(
                entry["descriptor"])
            pin_status = self._pin_status(skill_id, descriptor)
            if pin_status != "pinned":
                raise BrowserPolicyError(
                    f"{pin_status}: skill descriptor is not "
                    "pinned as reviewed; run refused",
                    status=409,
                    code="browser.skill_needs_reapprove")
            if not entry.get("enabled"):
                raise BrowserPolicyError(
                    "skill is disabled; a human must enable "
                    "it before it can run", status=409,
                    code="browser.skill_disabled")
            if count_quota:
                events = [t for t in entry.get("run_events")
                          or [] if now - t < RUN_WINDOW]
                if len(events) >= RUN_QUOTA:
                    entry["run_events"] = events
                    raise BrowserPolicyError(
                        f"skill run quota exceeded "
                        f"({RUN_QUOTA} per {RUN_WINDOW}s)",
                        status=429)
                events.append(now)
                entry["run_events"] = events[-RUN_QUOTA:]
            return descriptor
        try:
            descriptor = self._mutate(
                self.skills_path, self._empty_skills,
                self._validate_skills,
                "browser skill registry", fn)
        except BrowserPolicyError as exc:
            try:
                self.audit("skill_run_denied",
                           skill_id=skill_id,
                           detail=f"status_{exc.status}")
            except BrowserPolicyError:
                pass  # denial stands even if the log failed
            raise
        digest = descriptor_hash(
            self._pin_descriptor(skill_id, descriptor))
        self.audit("skill_run_authorized", skill_id=skill_id,
                   detail=digest[:16])
        return {"skill_id": skill_id,
                "descriptor": descriptor,
                "descriptor_hash": digest}

    def skill_scope_allows_host(self, descriptor, url):
        """True when a step touching url is inside scope.
        Non-external URLs are always in scope; external ones
        need an explicit scope.hosts pattern match."""
        if not is_external_url(url or ""):
            return True
        host = action_host(url)
        if host is None or _numeric_spelling(host):
            return False
        return any(host_matches(pattern, host)
                   for pattern in
                   descriptor["scope"]["hosts"])
