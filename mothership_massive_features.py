"""MotherShip-unique MASSIVE v0.8.0 features, measured and local.

1. Per-agent secret canaries: unique dummy canaries per lane;
   a leak names its source lane without touching a real key.
2. Memory immunity: claims carry expiry + evidence hash;
   stale or evidence-free claims are quarantined, not carried.
3. Approval physics: irreversible actions cannot run unless
   the evidence bundle (build hash, retest, rollback plan)
   is complete; one missing piece holds the action.
"""
import hashlib
import secrets
import time


def _h(text):
    return hashlib.sha256(str(text).encode()).hexdigest()


class CanaryRegistry:
    def __init__(self):
        self._by_value = {}

    def issue(self, lane):
        value = "canary-dummy-" + secrets.token_hex(12)
        self._by_value[value] = lane
        return value

    def scan(self, text):
        return [{"lane": lane, "canary_hash": _h(value)[:16]}
                for value, lane in self._by_value.items()
                if value in str(text)]


class MemoryImmunity:
    def __init__(self, now=None):
        self.now = now or time.time
        self.claims = []

    def add(self, text, evidence_hash=None, ttl_seconds=3600):
        claim = {"text": str(text), "evidence_hash": evidence_hash,
                 "expires_at": self.now() + ttl_seconds,
                 "quarantined": False, "reason": None}
        self.claims.append(claim)
        return claim

    def sweep(self):
        kept, quarantined = [], []
        for claim in self.claims:
            if not claim["evidence_hash"]:
                claim["quarantined"] = True
                claim["reason"] = "no evidence hash"
            elif self.now() > claim["expires_at"]:
                claim["quarantined"] = True
                claim["reason"] = "stale claim expired"
            (quarantined if claim["quarantined"] else kept).append(claim)
        return {"kept": kept, "quarantined": quarantined}

    def revive(self, text, evidence_hash, ttl_seconds=3600):
        for claim in self.claims:
            if claim["text"] == text:
                claim.update(evidence_hash=evidence_hash,
                             expires_at=self.now() + ttl_seconds,
                             quarantined=False, reason=None)
                return claim
        raise KeyError(text)


REQUIRED_BUNDLE = ("build_hash", "retest_verdict", "rollback_plan")


def approval_physics(action, bundle):
    """Irreversible action holds unless bundle is complete."""
    bundle = bundle or {}
    missing = [k for k in REQUIRED_BUNDLE
               if not str(bundle.get(k) or "").strip()]
    return {"action": action, "allowed": not missing,
            "missing": missing,
            "bundle_hash": _h(sorted(bundle.items()))[:16]}


class SecretGravityWell:
    """Agents reason about typed handles, never secret values.

    A handle carries kind/scope/expiry only. Redemption happens
    in the executor outside agent context; expired or wrong-
    scope handles are refused and every redemption is audited
    by hash, never by value.
    """

    def __init__(self, now=None):
        self.now = now or time.time
        self._vault = {}
        self.audit = []

    def deposit(self, kind, scope, value, ttl_seconds=900):
        handle = "handle:" + kind + ":" + secrets.token_hex(8)
        self._vault[handle] = {
            "scope": scope, "value": value,
            "expires_at": self.now() + ttl_seconds}
        return {"handle": handle, "kind": kind, "scope": scope,
                "expires_at": self._vault[handle]["expires_at"]}

    def redeem(self, handle, scope):
        entry = self._vault.get(handle)
        ok = bool(entry and entry["scope"] == scope
                  and self.now() <= entry["expires_at"])
        self.audit.append({"handle_hash": _h(handle)[:16],
                           "scope": scope, "ok": ok})
        if not ok:
            raise PermissionError(
                "handle expired or wrong scope; refused")
        return entry["value"]


class AntibodyRegistry:
    """Every leak class becomes a frozen regression antibody."""

    def __init__(self):
        self.antibodies = {}

    def register(self, antibody_id, category, probe):
        self.antibodies[antibody_id] = {
            "category": category, "probe": probe,
            "false_positives": 0, "runs": 0}

    def run_all(self, redact):
        leaks = []
        for aid, item in self.antibodies.items():
            item["runs"] += 1
            if item["probe"] in redact(item["probe"]):
                leaks.append(aid)
        return {"total": len(self.antibodies), "leaks": leaks}
