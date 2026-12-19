"""Tap-to-decide options (personal-agent pattern: structured choice cards).

A bounded decision is presented as structured options instead of free
text. The human's tap is recorded once — a second answer, an unknown
option, or an answer after expiry is refused — and the outcome is
written to the outcome ledger (when supplied) so the choice becomes
part of the proof-carrying record, not chat scrollback.

Expiry is judged on the host wall clock (Savant P1 #4): a
caller-supplied ``ts`` may move the effective time *forward*
(scheduled/simulated futures stay testable) but never backward,
so backdating ``ts`` cannot resurrect an expired decision. The
human stamp must also bind the exact decision + choice, not
just the ``decisions`` scope.
"""
import math
import time

from ._patterns import JsonStore, PatternError, now
from .authority import is_human


def _effective_now(ts):
    """max(wall clock, caller ts); non-finite ts is refused."""
    wall = time.time()
    if ts is None:
        return wall
    if isinstance(ts, bool) or not isinstance(ts, (int, float)) \
            or not math.isfinite(ts):
        raise PatternError("ts must be a finite timestamp")
    return max(wall, float(ts))


class DecisionStore:
    def __init__(self, path, ledger=None):
        self.store = JsonStore(path, "decision")
        self.ledger = ledger

    def present(self, question, options, expires_at=None, ts=None):
        options = [str(o).strip() for o in (options or [])]
        if not (question or "").strip():
            raise PatternError("question is required")
        if len(options) < 2 or len(set(options)) != len(options) \
                or any(not o for o in options):
            raise PatternError("need >=2 distinct non-empty options")
        if expires_at is not None and (
                isinstance(expires_at, bool)
                or not isinstance(expires_at, (int, float))
                or not math.isfinite(expires_at)):
            raise PatternError("expires_at must be a finite timestamp")
        item = {"id": self.store.next_id("dec"), "question": question,
                "options": options, "status": "open",
                "presented_at": now(ts), "expires_at": expires_at,
                "choice": None}
        return self.store.put(item, "decision_presented", ts=ts)

    def answer(self, decision_id, choice, answered_by, ts=None,
               provenance=None):
        # Stamp binds this decision + this exact choice (the
        # payload shape cards.tap mints); a scope-only stamp
        # minted for another card/choice authorizes nothing.
        if not is_human(provenance, "decisions",
                        target=str(decision_id),
                        payload={"action": "tap", "choice": choice}):
            raise PatternError(
                "human authority stamp required to answer a "
                "decision (bound to this decision and choice; "
                "claimed identity is not authority)")
        item = self.store.get(decision_id)
        if item["status"] != "open":
            raise PatternError(f"decision {decision_id} already answered")
        effective = _effective_now(ts)
        expires_at = item.get("expires_at")
        if expires_at is not None and (
                isinstance(expires_at, bool)
                or not isinstance(expires_at, (int, float))
                or not math.isfinite(expires_at)
                or effective > expires_at):
            item["status"] = "expired"
            self.store.put(item, "decision_expired", ts=ts)
            raise PatternError(f"decision {decision_id} expired unanswered")
        if choice not in item["options"]:
            raise PatternError(f"choice {choice!r} is not an offered option")
        if not (answered_by or "").strip():
            raise PatternError("answered_by is required")
        item.update(status="answered", choice=choice,
                    answered_by=answered_by,
                    answered_at=effective)
        self.store.put(item, "decision_answered", ts=ts)
        if self.ledger is not None:
            self.ledger.record("decision_answered", decision_id, ts=ts,
                               question=item["question"], choice=choice,
                               answered_by=answered_by)
        return item

    def open_decisions(self, ts=None):
        effective = _effective_now(ts)
        return [d for d in self.store.all() if d["status"] == "open"
                and (d.get("expires_at") is None
                     or (isinstance(d["expires_at"], (int, float))
                         and not isinstance(d["expires_at"], bool)
                         and math.isfinite(d["expires_at"])
                         and d["expires_at"] > effective))]

    def verify_audit(self):
        return self.store.verify_audit()
