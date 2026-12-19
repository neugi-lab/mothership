"""Curiosity queue with a hard budget (Lane J).

Composes the existing ``CuriosityEngine`` (anomaly / contradiction
/ evidence-gap detection, competing hypotheses, proof-carrying
findings, budget that survives restarts). This layer adds the
proactive discipline around it: a per-window investigation cap
on top of the engine budget, and a status that says plainly how
much curiosity is left. Exploration never spends past either cap;
unanswered questions stay queued, visible, not lost.
"""
import pathlib

from mothership_trust.curiosity import CuriosityEngine

from ._common import (JsonStore, PatternError, budget_lock,
                      effective_ts,
                      finite, now, previous_stamp, require_human)


class CuriosityQueue:
    label = "composes CuriosityEngine; findings still need " \
            "verified verbatim proof"

    def __init__(self, directory, budget=10, sufficiency=2,
                 trusted_registry=None,
                 allow_unpinned_sources=False, clock=None):
        root = pathlib.Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        with budget_lock(root / "curiosity-queue.json"):
            self.engine = CuriosityEngine(
                root / "curiosity.json", budget=budget,
                sufficiency=sufficiency,
                trusted_registry=trusted_registry,
                allow_unpinned_sources=allow_unpinned_sources)
            self.store = JsonStore(root / "curiosity-queue.json",
                                   "proactive_curiosity_queue")
        self._clock = clock

    def _at(self, ts):
        # Caller ts cannot jump the window cap (C-13).
        previous, wall = previous_stamp(
            self.store.all(), "at", "updated_at")
        return effective_ts(ts, self._clock, previous, wall)

    def set_window_cap(self, max_investigations, window_seconds=86400,
                       provenance=None, ts=None):
        if isinstance(max_investigations, bool) \
                or not isinstance(max_investigations, int) \
                or max_investigations < 0:
            raise PatternError(
                "max_investigations must be an int >= 0")
        window_seconds = finite(window_seconds, "window_seconds", 60)
        require_human(
            provenance, "proactive",
            "set the curiosity window cap",
            target="curiosity_window_cap",
            payload={"action": "set_curiosity_window_cap",
                     "max_investigations": max_investigations,
                     "window_seconds": window_seconds})
        at, wall_at = self._at(ts)
        item = {"id": "curiosity_window_cap", "kind": "cap",
                "max_investigations": max_investigations,
                "window_seconds": window_seconds,
                "updated_at": at, "wall_at": wall_at}
        return self.store.put(item, "curiosity_cap_set", ts=ts)

    def _cap(self):
        for item in self.store.all():
            if item["id"] == "curiosity_window_cap":
                return item
        return None

    def observe(self, observations, ts=None):
        return self.engine.observe(observations,
                                   ts=self._at(ts)[0])

    def queue(self):
        return self.engine.queue()

    def investigate_next(self, evidence_fn, ts=None):
        """One budgeted investigation, or None with the reason in
        ``status()``. The window cap is checked before the engine
        budget is spent, so a capped tick costs nothing.
        v0.6.2 P1: cap check + spend + record hold the budget
        lock, so parallel instances cannot overspend the cap."""
        with budget_lock(self.store):
            return self._investigate_next_locked(evidence_fn, ts=ts)

    def _investigate_next_locked(self, evidence_fn, ts=None):
        at, wall_at = self._at(ts)
        cap = self._cap()
        if cap is not None:
            spent = [i for i in self.store.all()
                     if i.get("kind") == "investigation"
                     and at - i["at"] < cap["window_seconds"]]
            if len(spent) >= cap["max_investigations"]:
                return None
        result = self.engine.investigate_next(evidence_fn, ts=at)
        if result is not None:
            self.store.put(
                {"id": self.store.next_id("inv"),
                 "kind": "investigation", "at": at,
                 "wall_at": wall_at,
                 "question": result.get("question"),
                 "verdict": result.get("verdict")},
                "curiosity_investigated", ts=ts)
        return result

    def status(self, ts=None):
        at, _wall = self._at(ts)
        base = self.engine.status()
        cap = self._cap()
        window_left = None
        if cap is not None:
            spent = sum(1 for i in self.store.all()
                        if i.get("kind") == "investigation"
                        and at - i["at"] < cap["window_seconds"])
            window_left = max(0, cap["max_investigations"] - spent)
        return dict(base,
                    budget_left=max(0, base["budget"] - base["spent"]),
                    window_left=window_left,
                    label=self.label)

    def verify_audit(self):
        return self.engine.verify_audit() \
            and self.store.verify_audit()
