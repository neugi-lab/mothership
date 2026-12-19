"""v0.5.5 staging leap: counterfactual replay / time-travel audit.

v0.5.6 hardening (Lane D): pin requires a verified human HMAC
stamp, semantic value binding (threshold/negation is not a value),
rejected proof is never suppressed, added counterfactual facts are
always hypothetical, ledger binding must actually bind, and every
report without a verified capsule is "self-consistent only".
"""
from .counterfactual import (ASSURANCE_CAPSULE,
                             ASSURANCE_SELF_CONSISTENT, AUDIT_VERSION,
                             ReplayError, attach_pin_stamp,
                             audit_decision, bench_replay,
                             counterfactual, facts_from_temporal,
                             ledger_binding, pin_payload,
                             pivotal_facts, replay,
                             value_binding_status,
                             verify_ledger_entries, verify_pin_stamp,
                             verify_report)

__all__ = ["ASSURANCE_CAPSULE", "ASSURANCE_SELF_CONSISTENT",
           "AUDIT_VERSION", "ReplayError", "attach_pin_stamp",
           "audit_decision", "bench_replay", "counterfactual",
           "facts_from_temporal", "ledger_binding", "pin_payload",
           "pivotal_facts", "replay", "value_binding_status",
           "verify_ledger_entries", "verify_pin_stamp",
           "verify_report"]
