"""v0.5.6 leap: Decision Provenance Capsule.

Ex-ante commitment sealed under HMAC and anchored in the ledger,
binding policy + snapshot + human-stamped pin + verdict + every
fact's key/value/times/cert. Without a verified capsule, audits
are labelled "self-consistent only" and never proven.
"""
from .capsule import (CAPSULE_VERSION, DEFAULT_MAX_SEAL_DELAY,
                      CapsuleError, attach_pin_stamp,
                      audit_with_capsule,
                      counterfactual_with_capsule, fact_bindings,
                      pin_payload, seal_capsule, seal_report,
                      stamp_pin, verify_capsule, verify_pin_stamp,
                      verify_sealed_report)

__all__ = ["CAPSULE_VERSION", "DEFAULT_MAX_SEAL_DELAY",
           "CapsuleError", "attach_pin_stamp", "audit_with_capsule",
           "counterfactual_with_capsule", "fact_bindings",
           "pin_payload", "seal_capsule", "seal_report", "stamp_pin",
           "verify_capsule", "verify_pin_stamp",
           "verify_sealed_report"]
