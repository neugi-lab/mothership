"""NeuGI MotherShip v0.5.0 leaps (deterministic, stdlib only).

1. temporal        — bi-temporal claim graph, contested never hidden
2. ledger          — append-only outcome ledger, repeat-mistake proof
3. consensus_guard — anti-collapse metrics + pinned minority reports
4. firewall        — confused-deputy capability gate for privileged acts
5. budget          — evidence-pinned context budget, notes collapse only

personal-agent product patterns adopted on top (see PRODUCT-PATTERNS.md; patterns
only, original implementations, permission gate + proof-carrying core):
connectors (scoped grants, default-deny), approvals
(scoped always-approve, irreversible/spending/public always ask), threads (per-topic
blackboards), goals (goals/tracking with proof), decisions
(tap-to-decide, outcome-ledgered), handoff (background job queue,
cited results), heartbeat (scheduled, delta-only), curiosity
(budgeted anomaly questions, proof-carrying findings), self_heal
(fault-tolerant evolution), resilience (boot detection, queue
resume), surfaces
(artifact registry; voice/device/space honest stubs).
"""
from . import (approvals, budget, citations, connectors,
               consensus_guard, cron, curiosity,
               decisions, firewall,
               goals, handoff, heartbeat, ledger, resilience, self_heal,
               surfaces, temporal,
               threads)

__all__ = ["temporal", "ledger", "consensus_guard", "firewall", "budget",
           "citations", "connectors", "approvals", "cron", "curiosity",
           "threads", "goals", "decisions", "handoff",
           "heartbeat", "self_heal",
           "resilience", "surfaces"]
