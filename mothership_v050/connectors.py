"""Scoped connector grants (personal-agent pattern: permissioned services).

A connector (mail, calendar, files, ...) is usable only inside an
explicit grant: named connector, named scopes (read/write/send/...),
named human grantor, optional expiry. Default is deny — no grant, no
scope, expired grant, revoked grant, or a request whose provenance is
data (workspace/tool/web/email text) all deny. Grants themselves can
only be created by human provenance; planted text can never widen
access. Privileged side effects additionally pass the confused-deputy
firewall when one is supplied. Every grant/revoke/decision lands in a
hash-chained audit log. No credential is stored here — grants record
*permission*, never secrets.
"""
import math

from ._patterns import JsonStore, PatternError, now
from .firewall import DATA_SOURCES
from .authority import is_human, provenance_label

SCOPES = ("read", "write", "send", "delete", "admin")
# Minimum risk each scope implies; a caller-supplied risk label can
# raise the tier, never lower it below the scope (audit P1-1).
_SCOPE_MIN_RISK = {"read": "read", "write": "write", "send": "send",
                   "delete": "delete", "admin": "irreversible"}
_RISK_SEVERITY = {r: i for i, r in enumerate(
    ("read", "write", "send", "delete",
     "public", "spending", "irreversible"))}
NEVER_ALWAYS = ("irreversible", "spending", "public")


def grant_stamp_payload(connector, scopes, granted_by,
                        expires_at=None):
    """Exact action a connectors stamp must bind to grant."""
    return {"action": "grant_connector", "connector": connector,
            "scopes": sorted(set(scopes or [])),
            "granted_by": granted_by, "expires_at": expires_at}


def revoke_stamp_payload(grant_id, connector, scopes, revoked_by):
    """Exact action a connectors stamp must bind to revoke."""
    return {"action": "revoke_connector_grant",
            "grant_id": grant_id, "connector": connector,
            "scopes": list(scopes or []),
            "revoked_by": revoked_by}


def authorize_stamp_payload(connector, scope):
    """Exact action a connectors stamp must bind to authorize."""
    return {"action": "authorize_connector",
            "connector": connector, "scope": scope}


class ConnectorRegistry:
    def __init__(self, path, firewall=None):
        self.store = JsonStore(path, "connector_grant")
        self.firewall = firewall

    def grant(self, connector, scopes, granted_by, provenance=None,
              expires_at=None, ts=None):
        # Validate first, consume last; the stamp binds this
        # exact connector + scopes + grantor (scope-only stamp
        # authorizes no grant here).
        if not (connector or "").strip() or not (granted_by or "").strip():
            raise PatternError("connector and granted_by are required")
        scopes = sorted(set(scopes or []))
        if not scopes or any(s not in SCOPES for s in scopes):
            raise PatternError(f"scopes must be a non-empty subset of {SCOPES}")
        if expires_at is not None and (
                isinstance(expires_at, bool)
                or not isinstance(expires_at, (int, float))
                or not math.isfinite(expires_at)
                or expires_at <= now(ts)):
            raise PatternError("expires_at must be finite future")
        if not is_human(
                provenance, "connectors", target=connector,
                payload=grant_stamp_payload(
                    connector, scopes, granted_by, expires_at)):
            raise PatternError(
                f"{provenance_label(provenance)} provenance is data, not authority: "
                "only a human can grant connector access "
                "(stamp bound to this exact grant)")
        item = {"id": self.store.next_id("grant"), "connector": connector,
                "scopes": scopes, "granted_by": granted_by,
                "granted_at": now(ts), "expires_at": expires_at,
                "status": "active"}
        return self.store.put(item, "connector_granted", ts=ts)

    def revoke(self, grant_id, revoked_by, provenance=None, ts=None):
        item = self.store.get(grant_id)
        if item["status"] != "active":
            raise PatternError(f"grant {grant_id} is not active")
        if not is_human(
                provenance, "connectors", target=str(grant_id),
                payload=revoke_stamp_payload(
                    grant_id, item.get("connector"),
                    item.get("scopes"), revoked_by)):
            raise PatternError(
                "only a human can revoke connector access "
                "(stamp bound to this exact grant)")
        item.update(status="revoked", revoked_by=revoked_by,
                    revoked_at=now(ts))
        return self.store.put(item, "connector_revoked", ts=ts)

    def active_grants(self, connector=None, ts=None):
        at = now(ts)
        return [g for g in self.store.all()
                if g["status"] == "active"
                and (connector is None or g["connector"] == connector)
                and (g["expires_at"] is None or g["expires_at"] > at)]

    def authorize(self, connector, scope, provenance=None,
                  privileged_action=None, payload=None, ts=None,
                  approvals=None, action=None, risk=None,
                  firewall_provenance=None, firewall_target=None):
        """Default-deny check. Returns a decision dict, audit-logged."""
        def decide(decision, reason, grant_id=None):
            record = {"connector": connector, "scope": scope,
                      "decision": decision, "reason": reason,
                      "grant_id": grant_id}
            self.store.audit.append("connector_decision", record, ts=ts)
            return record

        if scope not in SCOPES:
            return decide("deny", f"unknown scope {scope!r}")
        if not is_human(
                provenance, "connectors", consume=False,
                target=f"{connector}:{scope}",
                payload=authorize_stamp_payload(connector, scope)):
            return decide("deny", f"{provenance_label(provenance)} provenance is not "
                                  "human authority (firewall rule)")
        match = [g for g in self.active_grants(connector, ts=ts)
                 if scope in g["scopes"]]
        if not match:
            return decide("deny", "no active grant covers "
                                  f"{connector}:{scope} (default-deny)")
        effective_risk = _SCOPE_MIN_RISK[scope]
        if risk in _RISK_SEVERITY and \
                _RISK_SEVERITY[risk] > _RISK_SEVERITY[effective_risk]:
            effective_risk = risk
        if effective_risk in NEVER_ALWAYS and approvals is None:
            # Hard floor lives here too, not only in approvals.decide:
            # an admin grant alone never spends/publishes/destroys
            # (audit P0-1).
            return decide("ask", f"{effective_risk} actions always "
                                 "ask; no approval policy configured",
                          match[0]["id"])
        if approvals is not None:
            verdict = approvals.decide(connector, action or scope,
                                       effective_risk,
                                       provenance=provenance, ts=ts)
            if verdict["decision"] != "allow":
                return decide(verdict["decision"],
                              "approval policy: " + verdict["reason"],
                              match[0]["id"])
        if privileged_action is not None:
            if self.firewall is None:
                return decide("deny", "privileged action requires the "
                                      "firewall, none configured")
            # v0.5.4 P0-1: never mint a firewall stamp from a
            # claimed provenance. The caller must supply a stamp
            # the harness issued for this exact privileged action,
            # target and payload; absent that, deny.
            if firewall_provenance is None:
                return decide("deny", "privileged action requires a "
                                      "harness-issued firewall "
                                      "provenance stamp; connector "
                                      "does not mint stamps")
            verdict = self.firewall.check({
                "action": privileged_action, "payload": payload,
                "target": firewall_target,
                "provenance": firewall_provenance})
            if verdict["decision"] != "allow":
                return decide("deny", "firewall: " + verdict["reason"])
        return decide("allow", "active scoped grant", match[0]["id"])

    def verify_audit(self):
        return self.store.verify_audit()
