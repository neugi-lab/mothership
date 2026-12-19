"""Browser / computer-use action gate: allowlist + approval.

Composes with (does not duplicate) the Lane I DevTools seam, which
validates provider snapshots.  This module gates *actions*: an
exact-origin allowlist a human maintains, private/loopback origins
refused outright (SSRF-shaped requests are not a settings toggle),
mutating or hard-floor actions always ask, and execution itself is
a seam -- the host browser acts and returns a receipt this module
hashes.  Page content can propose nothing: proposals are data
until the gate decides, and a denied ticket can never be approved.
"""
import ipaddress
import re
from urllib.parse import urlparse

from ._common import (JsonStore, NEVER_ALWAYS, PatternError,
                      SEAM_LABEL, check_risk, clean,
                      effective_risk, now, require_human,
                      sha256_text)

__all__ = ["BrowserGate", "ACTIONS"]

ACTIONS = ("navigate", "click", "type", "submit", "download",
           "screenshot")
_ALWAYS_ASK = ("submit", "download", "type", "click")


def _numeric_ip(host):
    """Parse standard and inet_aton-style numeric hosts (P2-6):
    2130706433, 0x7f000001, 0177.0.0.1 and 127.1 all resolve to
    loopback in browsers but not in ipaddress."""
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        pass
    parts = host.split(".")
    if len(parts) > 4 or not all(parts):
        return None
    values = []
    for part in parts:
        try:
            if part.lower().startswith("0x"):
                values.append(int(part, 16))
            elif len(part) > 1 and part.startswith("0") \
                    and part.isdigit():
                values.append(int(part, 8))
            elif part.isdigit():
                values.append(int(part, 10))
            else:
                return None
        except ValueError:
            return None
    if len(values) == 1:
        if values[0] > 0xFFFFFFFF:
            raise PatternError("numeric IP host out of range")
        return ipaddress.IPv4Address(values[0])
    if any(v > 255 for v in values[:-1]):
        raise PatternError("numeric IP host out of range")
    if values[-1] > 256 ** (5 - len(values)) - 1:
        raise PatternError("numeric IP host out of range")
    number = values[-1]
    for i, value in enumerate(values[:-1]):
        number += value << (8 * (3 - i))
    return ipaddress.IPv4Address(number)


def _origin(url):
    if not isinstance(url, str):
        raise PatternError("url is required")
    parsed = urlparse(url.strip())
    if parsed.scheme != "https" or not parsed.hostname:
        raise PatternError("only https origins are allowlistable")
    if parsed.username or parsed.password:
        raise PatternError("credentials in URL are refused")
    host = parsed.hostname.lower().rstrip(".")
    if host in ("localhost",) or host.endswith(".local") \
            or host.endswith(".localhost"):
        raise PatternError("loopback/local origins are refused")
    ip = _numeric_ip(host)
    if ip is not None and (ip.is_private or ip.is_loopback
                           or ip.is_link_local or ip.is_reserved
                           or ip.is_multicast
                           or ip.is_unspecified):
        raise PatternError("private/reserved IP origins are refused")
    if ip is not None:
        host = str(ip)
    try:
        port_value = parsed.port
    except ValueError:
        raise PatternError("invalid port in URL")
    port = f":{port_value}" if port_value else ""
    return f"https://{host}{port}"


class BrowserGate:
    def __init__(self, path):
        self.store = JsonStore(path, "domain-browser-gate")

    def _allowlist(self):
        try:
            return self.store.get("allowlist")
        except PatternError:
            item = {"id": "allowlist", "status": "active",
                    "origins": []}
            return self.store.put(item, "browser.allowlist.init")

    def allow_origin(self, url, provenance, ts=None):
        origin = _origin(url)
        require_human(provenance, "domains_browser",
                      "allowlist a browser origin",
                      target=origin,
                      payload={"action": "allow_origin",
                               "origin": origin})
        item = self._allowlist()
        if origin not in item["origins"]:
            item["origins"] = sorted(item["origins"] + [origin])
            self.store.put(item, "browser.allow", ts=ts)
        return {"origin": origin, "origins": item["origins"]}

    def revoke_origin(self, url, provenance, ts=None):
        origin = _origin(url)
        require_human(provenance, "domains_browser",
                      "revoke a browser origin",
                      target=origin,
                      payload={"action": "revoke_origin",
                               "origin": origin})
        item = self._allowlist()
        item["origins"] = [o for o in item["origins"] if o != origin]
        self.store.put(item, "browser.revoke", ts=ts)
        return {"origin": origin, "origins": item["origins"]}

    def propose(self, url, action, target, risk="read",
                sensitive_field=False, ts=None):
        if action not in ACTIONS:
            raise PatternError(f"action must be one of {ACTIONS}")
        declared = check_risk(risk)
        risk = effective_risk(declared, "browser", action, target)
        origin = _origin(url)
        target = clean(target, "target", 500)
        allowed = origin in self._allowlist()["origins"]
        mutating_nav = action == "navigate" and bool(re.search(
            r"(pay|checkout|delete|logout|confirm|transfer|buy|"
            r"order|submit|approve|cancel)",
            (url + " " + target).lower()))
        if not allowed:
            decision, reason = "deny", "origin not allowlisted"
        elif risk in NEVER_ALWAYS or action in _ALWAYS_ASK \
                or sensitive_field or mutating_nav:
            decision = "ask"
            reason = ("hard-floor / mutating / sensitive action "
                      "always asks a human")
        else:
            decision, reason = "allow", "allowlisted read action"
        ticket = {"id": self.store.next_id("browser"),
                  "status": {"allow": "allowed", "ask": "pending",
                             "deny": "denied"}[decision],
                  "decision": decision, "reason": reason,
                  "origin": origin, "action": action,
                  "target": target, "risk": risk,
                  "declared_risk": declared,
                  "sensitive_field": bool(sensitive_field),
                  "execution": SEAM_LABEL, "created_at": now(ts)}
        return self.store.put(ticket, "browser.propose", ts=ts)

    def approve(self, ticket_id, provenance, ts=None):
        ticket = self.store.get(ticket_id)
        if ticket["status"] != "pending":
            raise PatternError(
                f"only a pending ticket can be approved "
                f"(this one is {ticket['status']}); a denial is final")
        # Bind the exact ticket material, not just its id: a
        # ticket mutated after approval (origin/action/target/
        # risk swapped in the store) no longer matches the stamp.
        require_human(
            provenance, "domains_browser",
            "approve a browser action", target=str(ticket_id),
            payload={"action": "approve_browser_ticket",
                     "ticket_id": ticket_id,
                     "origin": ticket.get("origin"),
                     "browser_action": ticket.get("action"),
                     "target": ticket.get("target"),
                     "risk": ticket.get("risk"),
                     "sensitive_field":
                         bool(ticket.get("sensitive_field"))})
        ticket["status"] = "approved"
        ticket["approved_at"] = now(ts)
        return self.store.put(ticket, "browser.approve", ts=ts)

    def record_receipt(self, ticket_id, receipt_text, ts=None):
        ticket = self.store.get(ticket_id)
        if ticket["status"] not in ("allowed", "approved"):
            raise PatternError(
                "receipt refused: ticket was never allowed/approved")
        receipt_text = clean(receipt_text, "receipt_text", 20000)
        ticket["status"] = "done"
        ticket["receipt_sha256"] = sha256_text(receipt_text)
        ticket["done_at"] = now(ts)
        return self.store.put(ticket, "browser.receipt", ts=ts)

    def verify_audit(self):
        return self.store.audit.verify()
