"""Scoped always-approve for proactive actions (Lane J).

Composes the existing ``ApprovalPolicy`` (per connector / action /
risk, revocable, hash-chained audit) instead of inventing a second
permission store. The hard floor is inherited and re-checked here:
irreversible, spending and public actions ALWAYS ask — no preset,
no remembered rule and no proactive urgency can widen that. An
unknown risk tier or a non-human provenance is denied, not asked
(fail-closed: planted text must not even get to prompt fatigue).
"""
from mothership_trust.approvals import (NEVER_ALWAYS, RISKS,
                                      ApprovalPolicy)

from mothership_domains._common import effective_risk

from ._common import PatternError, budget_lock, clean


class PermissionGate:
    """One question before any proactive action executes."""

    label = "composes ApprovalPolicy; hard floor inherited, " \
            "never widened here"

    def __init__(self, path):
        with budget_lock(path):
            self.policy = ApprovalPolicy(path)

    # -- human remembers / revokes (delegated, human-gated there) ----
    def grant(self, connector, action, risk, **kwargs):
        # Floor first (P1-4): granting bank/transfer as "read"
        # is granting spending, which the policy refuses.
        if risk in RISKS:
            risk = effective_risk(risk, connector, action)
        return self.policy.grant(connector, action, risk, **kwargs)

    def revoke(self, rule_id, **kwargs):
        return self.policy.revoke(rule_id, **kwargs)

    def set_preset(self, name, **kwargs):
        return self.policy.set_preset(name, **kwargs)

    def rules(self, ts=None):
        return self.policy.rules(ts=ts)

    # -- the decision --------------------------------------------------
    def decide(self, connector, action, risk, provenance=None,
               ts=None):
        """{'decision': allow|ask|deny, 'reason', ...} for one action.

        ``allow`` means a remembered scoped rule (or preset) covers
        exactly this connector/action/risk. ``ask`` means present a
        tap decision and wait. ``deny`` means do not act and do not
        prompt (unknown risk / non-human provenance).
        """
        connector = clean(connector, "connector", 120)
        action = clean(action, "action", 120)
        if risk not in RISKS:
            return {"connector": connector, "action": action,
                    "risk": risk, "decision": "deny",
                    "reason": f"unknown risk tier {risk!r} "
                              "(fail-closed)"}
        risk = effective_risk(risk, connector, action)
        entry = self.policy.decide(connector, action, risk,
                                   provenance=provenance, ts=ts)
        if risk in NEVER_ALWAYS and entry["decision"] == "allow":
            # Belt and braces: the policy already refuses this, but
            # the proactive layer never trusts a single check for
            # the hard floor.
            entry = dict(entry, decision="ask",
                         reason=f"{risk} actions always ask "
                                "(proactive hard floor)")
        return entry

    def may_act_without_asking(self, connector, action, risk,
                               provenance=None, ts=None):
        return self.decide(connector, action, risk,
                           provenance=provenance,
                           ts=ts)["decision"] == "allow"

    def verify_audit(self):
        return self.policy.verify_audit()
