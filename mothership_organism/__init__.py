"""NeuGI MotherShip organism layer (Stage 2).

Persistent proof-carrying memory, self-authored skills under
quarantine/promotion/demotion, resumable/forkable sessions, and a
gated self-evolution loop with checkpoint + automatic rollback.
This layer sits beside the mothership core (four roles, one giant
Savant context, proof-carrying blackboard, consensus, multimodal
regions, multilingual proof, fail-closed gate) and never weakens it:
memory and skills obey the same verbatim-proof rule as plan steps.
"""
from .memory import MemoryStore, MemoryGateError
from .skills import SkillStore, SkillGateError
from .sessions import SessionStore, SessionError
from .evolution import (EvolutionGate, OrganismKillSwitch,
                        OrganismKilledError, checkpoint_tree,
                        heartbeat, run_feedback_cycle)

__all__ = ["MemoryStore", "MemoryGateError", "SkillStore",
           "SkillGateError", "SessionStore", "SessionError",
           "EvolutionGate", "checkpoint_tree", "heartbeat",
           "OrganismKillSwitch", "OrganismKilledError",
           "run_feedback_cycle"]
