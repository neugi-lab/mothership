"""NeuGI MotherShip Snap reflex layer (SubQ Snap 1.3).

Snap is a decision model (probabilities, no generated text), used
here as a fast advisory reflex around the untouched Savant
proof-carrying core: frugal routing, approval-risk scoring,
contested-claim recommendation, curiosity ranking, file selection
and heartbeat triage. Deterministic code keeps every gate; a
probability authorizes nothing. Every reflex has a deterministic
fallback for when the API or the key is unavailable. See docs/SNAP.md.
"""
from .client import (CONTEXT_TOKENS, ENDPOINT, MAX_CHOICE_OPTIONS,
                     MAX_IMAGES, MAX_QUESTIONS, MODEL, SnapClient,
                     SnapError, build_payload, estimate_cost_usd,
                     parse_answers, validate_images,
                     validate_questions)
from .reflexes import (approval_risk, classify_risk_floor,
                       contested_recommendation, heartbeat_triage,
                       rank_curiosity, route_task, select_files)

__all__ = [
    "CONTEXT_TOKENS", "ENDPOINT", "MAX_CHOICE_OPTIONS", "MAX_IMAGES",
    "MAX_QUESTIONS", "MODEL", "SnapClient", "SnapError",
    "approval_risk", "build_payload", "classify_risk_floor",
    "contested_recommendation", "estimate_cost_usd",
    "heartbeat_triage", "parse_answers", "rank_curiosity",
    "route_task", "select_files", "validate_images",
    "validate_questions",
]
