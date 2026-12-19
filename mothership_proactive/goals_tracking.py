"""Goals / tracking engine (Lane J machinery, Lane H surface).

Composes the proof-carrying ``GoalStore``: creation, progress and
completion still need verbatim citations there. This layer adds
the proactive scan — what is overdue, due soon, or going stale
(no progress inside the window) — and turns each into a signal
for follow-through / notifications. It never closes, cancels or
reopens anything on its own: those stay human decisions with
evidence.
"""
from mothership_trust.goals import GoalStore

from ._common import PatternError, budget_lock, finite, now


class GoalsEngine:
    label = "scan + signals only; closing a goal stays a human, " \
            "proof-carrying decision"

    def __init__(self, path, trusted_registry=None,
                 allow_unpinned_sources=False):
        with budget_lock(path):
            self.goals = GoalStore(
                path, trusted_registry=trusted_registry,
                allow_unpinned_sources=allow_unpinned_sources)

    # -- delegated proof-carrying writes ------------------------------
    def create(self, kind, title, citations, due_at=None, ts=None):
        return self.goals.create(kind, title, citations,
                                 due_at=due_at, ts=ts)

    def log_progress(self, item_id, note, citations, ts=None):
        return self.goals.log_progress(item_id, note, citations,
                                       ts=ts)

    def complete(self, item_id, citations, ts=None):
        return self.goals.complete(item_id, citations, ts=ts)

    def cancel(self, item_id, reason, ts=None):
        return self.goals.cancel(item_id, reason, ts=ts)

    def reopen(self, item_id, citations, ts=None):
        return self.goals.reopen(item_id, citations, ts=ts)

    def list(self, kind=None, status=None):
        return self.goals.list(kind=kind, status=status)

    # -- proactive scan --------------------------------------------------
    def scan(self, ts=None, due_soon_seconds=86400,
             stale_seconds=7 * 86400):
        """Signals for active items, most urgent first.

        Each signal: {kind: goal_overdue|goal_due_soon|goal_stale,
        item_id, item_kind, title, due_at, last_progress_at,
        value} where value (0..1) feeds the notification gate."""
        at = now(ts)
        due_soon_seconds = finite(due_soon_seconds,
                                  "due_soon_seconds", 0)
        stale_seconds = finite(stale_seconds, "stale_seconds", 0)
        signals = []
        for item in self.goals.list(status="active"):
            progress = item.get("progress") or []
            last_progress = max(
                [item["created_at"]]
                + [p["ts"] for p in progress])
            base = {"item_id": item["id"], "item_kind": item["kind"],
                    "title": item["title"],
                    "due_at": item.get("due_at"),
                    "last_progress_at": last_progress}
            if item.get("due_at") is not None \
                    and item["due_at"] < at:
                signals.append(dict(base, kind="goal_overdue",
                                    value=0.9,
                                    overdue_seconds=at - item["due_at"]))
            elif item.get("due_at") is not None \
                    and item["due_at"] - at <= due_soon_seconds:
                signals.append(dict(base, kind="goal_due_soon",
                                    value=0.7,
                                    due_in_seconds=item["due_at"] - at))
            elif at - last_progress >= stale_seconds:
                signals.append(dict(base, kind="goal_stale",
                                    value=0.5,
                                    stale_seconds=at - last_progress))
        signals.sort(key=lambda s: (-s["value"], s["item_id"]))
        return signals

    def summary(self, ts=None):
        at = now(ts)
        rows = self.goals.list()
        return {
            "active_goals": sum(1 for r in rows
                                if r["kind"] == "goal"
                                and r["status"] == "active"),
            "active_tracking": sum(1 for r in rows
                                   if r["kind"] == "tracking"
                                   and r["status"] == "active"),
            "completed": sum(1 for r in rows
                             if r["status"] == "completed"),
            "cancelled": sum(1 for r in rows
                             if r["status"] == "cancelled"),
            "overdue": len(self.goals.list(overdue_at=at)),
        }

    def verify_audit(self):
        return self.goals.verify_audit()
