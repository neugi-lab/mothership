"""NeuGI MotherShip efficiency layer (Stage 5): routing, cache, meter.

Core brain: SubQ Savant giant context + Snap reflex; Kilo
keyless helps only the multimodal sense layer. Four
roles, one giant core context, proof-carrying blackboard,
multilingual proof, fail-closed gate. This layer only decides which
small read-only helper tasks may leave the giant context for a free
small model, caches content by hash, and meters every call.
"""
from .cache import ContentCache, corpus_key, sense_key, small_task_key
from .clients import (ProviderError, SmallTaskRefused,
                      core_request,
                      gate_small_answer, provider_temperature,
                      run_small_task, small_request)
from .meter import BudgetExceeded, Meter
from .routing import (CORE_ROLES, GIANT_KINDS, PROVIDERS, SMALL_KINDS,
                      RoutingConfigError, decide, load_config,
                      validate_config)

__all__ = [
    "BudgetExceeded", "CORE_ROLES", "ContentCache", "GIANT_KINDS",
    "Meter", "PROVIDERS", "RoutingConfigError", "SMALL_KINDS",
    "ProviderError", "SmallTaskRefused", "core_request", "corpus_key", "decide",
    "gate_small_answer", "provider_temperature",
    "load_config", "run_small_task", "sense_key", "small_request",
    "small_task_key", "validate_config",
]
