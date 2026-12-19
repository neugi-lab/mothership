"""Scheduled self-evolution, gated (Lane J).

Scheduling is a human decision; running a cycle is mechanical
and fail-closed:

- a cycle runs only when due under the human-set schedule and
  inside the human-set cycle budget for the window;
- the change is measured on a held-out set before and after
  (``measure_fn`` seam supplied by the host — this module never
  invents a score);
- the change is kept only if the held-out score holds/improves
  with zero regressions; otherwise the rollback seam is invoked
  and the verdict is ``rolled_back``;
- a measure/apply/rollback failure is a recorded ``error``
  verdict, never a silent keep;
- publish / post / submit are not evolution actions and are
  refused as cycle names/targets: they stay human-gated outside.

When the host supplies the organism ``EvolutionGate`` it can pass
``gate=`` and this scheduler drives its checkpoint+rollback
machinery; without it, ``apply_fn``/``rollback_fn`` seams are
required and labelled as such.
"""
import math
import pathlib

from ._common import (SEAM_LABEL, JsonStore, PatternError,
                      budget_lock, clean,
                      effective_ts, finite, now, previous_stamp,
                      require_human)

_FORBIDDEN = ("publish", "post", "submit", "spend", "pay")


class EvolutionScheduler:
    label = "schedule + gate decision; measure/apply/rollback " \
            "are host seams (" + SEAM_LABEL + ")"

    def __init__(self, path, clock=None):
        # Host clock is authoritative for budget/schedule
        # decisions (C-13); without one, caller ts is clamped.
        with budget_lock(path):
            self.store = JsonStore(path, "proactive_evolution")
        self._clock = clock
        self._running = False

    def _at(self, ts):
        previous, wall = previous_stamp(
            self.store.all(), "started_at", "updated_at")
        return effective_ts(ts, self._clock, previous, wall)

    def set_schedule(self, interval_seconds, max_cycles_per_window=1,
                     window_seconds=86400, provenance=None, ts=None):
        interval_seconds = finite(interval_seconds,
                                  "interval_seconds", 3600)
        window_seconds = finite(window_seconds, "window_seconds",
                                interval_seconds)
        if isinstance(max_cycles_per_window, bool) \
                or not isinstance(max_cycles_per_window, int) \
                or max_cycles_per_window < 1:
            raise PatternError(
                "max_cycles_per_window must be an int >= 1")
        require_human(
            provenance, "proactive",
            "set the self-evolution schedule",
            target="evolution_schedule",
            payload={"action": "set_evolution_schedule",
                     "interval_seconds": interval_seconds,
                     "max_cycles_per_window":
                         max_cycles_per_window,
                     "window_seconds": window_seconds})
        at, wall_at = self._at(ts)
        item = {"id": "evolution_schedule", "kind": "schedule",
                "interval_seconds": interval_seconds,
                "max_cycles_per_window": max_cycles_per_window,
                "window_seconds": window_seconds,
                "updated_at": at, "wall_at": wall_at}
        return self.store.put(item, "evolution_schedule_set", ts=ts)

    def schedule(self):
        for item in self.store.all():
            if item["id"] == "evolution_schedule":
                return item
        return None

    def _cycles(self):
        return [i for i in self.store.all()
                if i.get("kind") == "cycle"]

    def due(self, ts=None):
        """{'due': bool, 'reason'} — no schedule, not due, or the
        window budget spent all answer honestly. Caller ``ts``
        cannot move the window (C-13): host clock / clamp decide."""
        schedule = self.schedule()
        if schedule is None:
            return {"due": False,
                    "reason": "no human-set evolution schedule"}
        at, _wall = self._at(ts)
        cycles = self._cycles()
        in_window = [c for c in cycles
                     if at - c["started_at"]
                     < schedule["window_seconds"]]
        if len(in_window) >= schedule["max_cycles_per_window"]:
            return {"due": False,
                    "reason": "cycle budget for this window spent"}
        if cycles:
            last = max(c["started_at"] for c in cycles)
            if at - last < schedule["interval_seconds"]:
                return {"due": False,
                        "reason": "interval since last cycle "
                                  "not reached",
                        "next_due_at": last
                        + schedule["interval_seconds"]}
        return {"due": True, "reason": "schedule due, budget left"}

    def run_cycle(self, *args, **kwargs):
        # v0.6.2 P1: due-check + budget spend + record are one
        # critical section across instances/processes; parallel
        # cron ticks cannot each spend the window budget.
        with budget_lock(self.store):
            return self._run_cycle_locked(*args, **kwargs)

    def _run_cycle_locked(self, name, apply_fn, measure_fn,
                  rollback_fn=None, gate=None, target_paths=None,
                  ts=None):
        """Run one gated cycle if due; refuse otherwise.

        ``measure_fn()`` -> {score, regressions} from a held-out
        set. With ``gate`` (organism EvolutionGate) checkpoint +
        rollback are the gate's; without it ``rollback_fn`` is
        required so a regression can always be undone."""
        name = clean(name, "cycle name", 200)
        lowered = name.lower()
        if any(word in lowered for word in _FORBIDDEN):
            raise PatternError(
                "publish/post/submit/spending are not evolution "
                "actions; they stay human-gated outside this loop")
        if not callable(apply_fn) or not callable(measure_fn):
            raise PatternError("apply_fn and measure_fn are required")
        if gate is None and not callable(rollback_fn):
            raise PatternError(
                "rollback_fn seam required without an EvolutionGate "
                "(a change that cannot be undone is never applied)")
        if self._running:
            raise PatternError(
                "evolution cycle already running; reentrant "
                "cycles cannot spend the window budget twice")
        verdict_due = self.due(ts=ts)
        if not verdict_due["due"]:
            raise PatternError(
                f"evolution cycle not due: {verdict_due['reason']}")
        at, wall_at = self._at(ts)
        record = {"id": self.store.next_id("evo"), "kind": "cycle",
                  "name": name, "started_at": at,
                  "wall_at": wall_at,
                  "verdict": "running", "baseline": None,
                  "after": None, "error": None}
        # Budget is spent up front (P1-7): the running record is
        # persisted before apply, so reentrancy, a crash, or a
        # non-finite score can never make the cycle unrecorded
        # and repeatable for free.
        self.store.put(record, "evolution_cycle_started", ts=ts)
        self._running = True
        try:
            if gate is not None:
                report = gate.run_cycle(
                    name, apply_fn, measure_fn,
                    [pathlib.Path(p) for p in (target_paths or [])])
                self._check_measure(report["baseline"])
                self._check_measure(report["after"])
                record.update(baseline=report["baseline"],
                              after=report["after"],
                              checkpoint=report.get("checkpoint"))
                # v0.6.4 lane B: the gate's verdict is not
                # trusted blindly — a "kept" whose own measures
                # show a drop/regression is an error verdict and
                # the rollback seam runs, never a recorded keep.
                baseline, after = report["baseline"], report["after"]
                keep_ok = bool(baseline.get("total")) \
                    and baseline["total"] == after.get("total") \
                    and after["passed"] / after["total"] \
                    >= baseline["passed"] / baseline["total"] \
                    and after["regressions"] == 0
                if report.get("verdict") == "kept" and not keep_ok:
                    raise PatternError(
                        "gate reported kept but its measures show "
                        "a held-out drop or regression; refusing "
                        "the keep label")
                if report.get("verdict") not in (
                        "kept", "rolled_back"):
                    raise PatternError(
                        f"gate reported unknown verdict "
                        f"{report.get('verdict')!r}")
                record["verdict"] = report["verdict"]
            else:
                baseline = measure_fn()
                self._check_measure(baseline)
                record["baseline"] = baseline
                apply_fn()
                after = measure_fn()
                self._check_measure(after)
                record["after"] = after
                # No counted held-out, no keep (C-10).
                keep = bool(baseline.get("total")) \
                    and baseline["total"] == after.get("total") \
                    and after["passed"] / after["total"] \
                    >= baseline["passed"] / baseline["total"] \
                    and after["regressions"] == 0
                if keep:
                    record["verdict"] = "kept"
                else:
                    rollback_fn()
                    record["verdict"] = "rolled_back"
        except Exception as exc:
            record.update(verdict="error",
                          error=f"{type(exc).__name__}: {exc}"[:300])
            if callable(rollback_fn) and (
                    gate is not None
                    or record["baseline"] is not None):
                # A supplied rollback seam actually runs
                # (v0.6.4 lane B: the gate path used to merely
                # assume rollback had happened).
                try:
                    rollback_fn()
                    record["rollback"] = "done"
                except Exception as rb_exc:
                    record["rollback"] = \
                        f"failed: {type(rb_exc).__name__}: {rb_exc}"[:300]
            elif gate is not None:
                # EvolutionGate rolls back on exception itself
                # (P0-2); record that instead of assuming.
                record["rollback"] = "gate_rolled_back"
        finally:
            self._running = False
        record["finished_at"] = self._at(ts)[0]
        return self.store.put(record, "evolution_cycle", ts=ts)

    @staticmethod
    def _check_measure(measure):
        # Same contract as the organism gate (C-10): score in
        # [0,1], total/passed consistent when present. Missing
        # or zero total is handled as no-evidence (rollback),
        # not as a keep and not as a crash.
        if not isinstance(measure, dict) \
                or not isinstance(measure.get("score"), (int, float)) \
                or isinstance(measure.get("score"), bool) \
                or not math.isfinite(measure.get("score")) \
                or not 0.0 <= measure["score"] <= 1.0:
            raise PatternError(
                "measure_fn must return {score in [0,1], total, "
                "passed, regressions} from a held-out set")
        total = measure.get("total")
        if total is not None and (isinstance(total, bool)
                                  or not isinstance(total, int)
                                  or total < 0):
            raise PatternError("measure total must be an int >= 0")
        passed = measure.get("passed")
        if passed is not None and (
                isinstance(passed, bool)
                or not isinstance(passed, int) or passed < 0
                or not isinstance(total, int) or passed > total
                or (total and abs(measure["score"]
                                  - passed / total) > 0.01)):
            raise PatternError(
                "measure passed must agree with score/total")
        if isinstance(total, int) and total > 0 \
                and "regressions" not in measure:
            raise PatternError(
                "regressions is required evidence, not a default")
        regressions = measure.get("regressions", 0)
        if isinstance(regressions, bool) \
                or not isinstance(regressions, int) \
                or regressions < 0:
            raise PatternError("regressions must be an int >= 0")
        if isinstance(total, int) and total > 0 \
                and passed is None:
            raise PatternError(
                "passed is required when total > 0")

    def history(self):
        return sorted(self._cycles(),
                      key=lambda c: c["started_at"])

    def verify_audit(self):
        return self.store.verify_audit()
