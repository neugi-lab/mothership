"""NeuGI MotherShip evolving organism loop (Lane O).

Heartbeat -> curiosity (budgeted, proof-carrying) -> skill
promotion/demotion -> memory provenance ageing/reconciliation ->
held-out gate with checkpoint + automatic rollback on every
consequential change -> per-device/user profile adaptation ->
hash-chained auditable evolution log -> fault-injection
self-healing drill on an isolated clone.

Composes the existing organism/proactive/self-heal layers; modifies
none of them. Offline and labelled: seeded held-out tasks measure
the adaptation mechanism, real device/user testing stays held, and
spending/publish/post/submit do not exist in this loop.
"""
from .benchmark import (BenchmarkError, measure_state, seeded_tasks,
                        validate_tasks)
from .memory_ageing import (active_values, ageing_report, conflicts,
                            known_keys, parse_claim, reconcile)
from .organism import LABEL, OrganismEvolution
from .profiles import (ProfileError, adapt_profile, default_profile,
                       profile_diff)
from .scenario import run_seeded_adaptation

__all__ = ["OrganismEvolution", "LABEL", "run_seeded_adaptation",
           "adapt_profile", "default_profile", "profile_diff",
           "ProfileError", "parse_claim", "active_values", "known_keys",
           "conflicts",
           "ageing_report", "reconcile", "measure_state",
           "seeded_tasks", "validate_tasks", "BenchmarkError"]
