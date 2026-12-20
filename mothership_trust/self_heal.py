"""Self-healing evolution: a failed cycle recovers, never sticks.

Wraps the organism ``EvolutionGate`` (checkpoint -> held-out measure
-> keep or roll back) with the failure handling a long-lived organism
needs:

- checkpoint before every cycle, taken by this layer too, so even an
  exception mid-apply or mid-measure rolls back to the last healthy
  state byte-for-byte;
- held-out gate unchanged: a change that scores worse or regresses
  is rolled back automatically (that is a healed cycle, not a crash);
- watchdog timeout: a stuck apply/measure is abandoned, rolled back
  and counted as a failure (the abandoned thread cannot be killed in
  Python — it is quarantined from state by the rollback, and this is
  stated, not hidden);
- bounded retry, then fail-closed: after ``max_retries`` the cycle
  stops, state is the last healthy checkpoint, and the report says a
  human is needed;
- circuit breaker: consecutive failed cycles open the breaker and
  the organism enters safe mode — evolution disabled, core untouched
  and still usable — until a human resets it;
- quarantine: a suspect skill/memory named by the caller is recorded
  quarantined on failure, so the likely cause stops being used;
- every step lands in a hash-chained diagnosis log.

Nothing here widens authority: healing restores a previously healthy
state, it never approves a change the gate rejected.
"""
import concurrent.futures
import hashlib
import json
import math
import pathlib
import shutil
import time

from mothership_organism._log import HashChainLog
from mothership_organism.evolution import (
    EvolutionGate, _slug, checkpoint_tree)
from mothership_trust.authority import is_human


_DEFAULT_STATE = {"consecutive_failures": 0, "safe_mode": False,
                  "quarantined": [], "last_healthy": None,
                  "quarantined_targets": []}


def _state_digest(state):
    return hashlib.sha256(json.dumps(
        state, sort_keys=True).encode()).hexdigest()


def _valid_state(state):
    return isinstance(state, dict) \
        and isinstance(state.get("consecutive_failures"), int) \
        and not isinstance(state.get("consecutive_failures"), bool) \
        and state["consecutive_failures"] >= 0 \
        and isinstance(state.get("safe_mode"), bool) \
        and isinstance(state.get("quarantined"), list) \
        and all(isinstance(q, str) for q in state["quarantined"]) \
        and (state.get("last_healthy") is None
             or isinstance(state.get("last_healthy"), str)) \
        and isinstance(state.get("quarantined_targets", []), list) \
        and all(isinstance(q, str)
                for q in state.get("quarantined_targets", []))


class SelfHealingEvolution:
    def __init__(self, workdir, max_retries=2, failure_threshold=3,
                 timeout_seconds=30.0):
        if isinstance(max_retries, bool) \
                or not isinstance(max_retries, int) \
                or max_retries < 0:
            raise ValueError("max_retries must be an int >= 0")
        if isinstance(failure_threshold, bool) \
                or not isinstance(failure_threshold, int) \
                or failure_threshold < 1:
            raise ValueError("failure_threshold must be an int >= 1")
        if isinstance(timeout_seconds, bool) \
                or not isinstance(timeout_seconds, (int, float)) \
                or not math.isfinite(timeout_seconds) \
                or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite > 0")
        self.workdir = pathlib.Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.gate = EvolutionGate(self.workdir / "gate")
        self.log = HashChainLog(self.workdir / "diagnosis-log.jsonl")
        self.max_retries = max_retries
        self.failure_threshold = failure_threshold
        self.timeout = timeout_seconds
        self.state_path = self.workdir / "self-heal-state.json"
        self.state_tampered = False
        self._load_state()

    # -- state integrity (v0.5.3 lane C) -----------------------------
    # self-heal-state.json is plain JSON: editing safe_mode back to
    # false used to silently re-arm evolution. Every log event now
    # anchors the digest of the state it was written with, in the
    # hash-chained diagnosis log. A state file whose digest does
    # not match the last anchor (or a non-default state with no
    # anchor, or a broken chain, or corrupt JSON) is tamper:
    # fail closed into safe mode until a named human resets.
    def _anchored_digest(self):
        anchored = None
        for entry in self.log.entries():
            digest = (entry.get("detail") or {}).get("state_sha256")
            if digest:
                anchored = digest
        return anchored

    def _load_state(self):
        # D-09: pair deletion (state + diagnosis log + anchor)
        # used to re-initialise as first install, resetting the
        # breaker with no human. Fresh means the workdir holds
        # no prior gate/checkpoint remnants either.
        remnants = [d for d in ("gate", "checkpoints")
                    if (self.workdir / d).exists()
                    and any((self.workdir / d).iterdir())]
        fresh = not self.state_path.exists() \
            and not self.log.entries() and not remnants
        state = None
        if self.state_path.exists():
            try:
                state = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                state = None
        if fresh:
            self.state = dict(_DEFAULT_STATE)
            self._save()
            self._log("self_heal_initialized", {})
            return
        anchored = self._anchored_digest()
        verified = _valid_state(state) and self.log.verify() \
            and anchored is not None \
            and anchored == _state_digest(state)
        if verified:
            self.state = state
            self.state_tampered = False
            if "quarantined_targets" not in self.state:
                self.state["quarantined_targets"] = []
                self._save()
                self._log("state_migrated", {})
            return
        # Tampered, corrupt, deleted or pre-anchor (legacy) state:
        # never trust a claimed safe_mode=False from it.
        self.state_tampered = True
        base = state if _valid_state(state) else dict(_DEFAULT_STATE)
        self.state = {
            "consecutive_failures": max(
                base["consecutive_failures"], self.failure_threshold),
            "safe_mode": True,
            "quarantined": list(base["quarantined"]),
            "last_healthy": base["last_healthy"],
            "quarantined_targets": list(
                base.get("quarantined_targets") or []),
        }
        self._save()
        self._log("state_tamper_detected", {
            "detail": "state file does not match the diagnosis "
                      "log anchor; safe mode forced, human reset "
                      "required"})

    def _verify_state_on_disk(self):
        """Re-check before a cycle: an edit made while this
        instance was alive is caught too."""
        try:
            on_disk = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            on_disk = None
        if _valid_state(on_disk) and self.log.verify() \
                and self._anchored_digest() \
                == _state_digest(on_disk) \
                and on_disk == self.state:
            return True
        self._load_state()
        return not self.state_tampered

    def _save(self):
        self.state_path.write_text(json.dumps(self.state, indent=1),
            encoding="utf-8", newline="\n")

    def _log(self, event, detail):
        detail = dict(detail)
        detail["state_sha256"] = _state_digest(self.state)
        return self.log.append(event, detail)

    @property
    def safe_mode(self):
        return self.state["safe_mode"]

    def reset_breaker(self, actor, provenance=None):
        """Human reset after inspecting the diagnosis log."""
        if not (actor or "").strip() \
                or not is_human(
                    provenance, "self_heal",
                    target=self.workdir.name,
                    payload={"action": "reset_breaker",
                             "actor": actor}):
            raise ValueError("human authority stamp required to "
                             "reset the breaker")
        self.state.update(consecutive_failures=0, safe_mode=False,
                          quarantined_targets=[])
        self.state_tampered = False
        self._save()
        self._log("breaker_reset", {"actor": actor})

    def _restore(self, targets, checkpoint_dir, before_files):
        # Reuse the gate's byte-exact rollback.
        self.gate._rollback([pathlib.Path(t) for t in targets],
                            checkpoint_dir, before_files)

    def _run_with_watchdog(self, fn):
        pool = concurrent.futures.ThreadPoolExecutor(1)
        try:
            return pool.submit(fn).result(timeout=self.timeout)
        finally:
            # Never wait on a stuck cycle: abandon the thread (it
            # cannot be killed; rollback quarantines its effects).
            pool.shutdown(wait=False)

    def run_cycle(self, name, apply_fn, measure_fn, target_paths,
                  suspect=None):
        self._verify_state_on_disk()
        if self.safe_mode:
            report = {"name": name, "verdict": "safe_mode",
                      "detail": "circuit breaker open: evolution "
                                "disabled, core running, human reset "
                                "required"}
            self._log("cycle_refused_safe_mode", {"name": name})
            return report
        if suspect is not None and not isinstance(suspect, str):
            raise ValueError("suspect must be a string name")
        # v0.6.9 lane D: the cycle name becomes a checkpoint
        # path component here (the gate slugifies its own);
        # "../escape" used to checkpoint outside checkpoints/.
        slug = _slug(name)
        targets = [pathlib.Path(p) for p in target_paths]
        if not targets:
            raise ValueError(
                "self-heal cycle needs at least one target path")
        # D-09: a target quarantined after a watchdog timeout
        # (abandoned thread may still write) refuses further
        # cycles until a human clears it -- its tree is never
        # checkpointed as the new "last healthy" baseline.
        # Compare normalised absolute paths (v0.6.9 lane D):
        # "./t.txt" vs "/abs/t.txt" is the same quarantined
        # target, not a fresh one.
        def _norm(p):
            # resolve() normalises .. and symlinks; absolute()
            # did neither, so a quarantined target was
            # reachable again by alias (v0.7.0 lane C).
            try:
                return str(pathlib.Path(p).resolve())
            except (OSError, RuntimeError):
                return str(pathlib.Path(p).absolute())

        def _same_file(a, b):
            try:
                return pathlib.Path(a).exists() \
                    and pathlib.Path(b).exists() \
                    and pathlib.Path(a).samefile(b)
            except OSError:
                return False

        quarantined_paths = self.state.get(
            "quarantined_targets", [])
        quarantined = [str(t) for t in targets
                       if _norm(t) in {_norm(q) for q in
                                       quarantined_paths}
                       or any(_same_file(t, q)
                              for q in quarantined_paths)]
        if quarantined:
            report = {"name": name,
                      "verdict": "quarantined_unknown",
                      "quarantined_targets": quarantined,
                      "detail": "target quarantined after a "
                                "watchdog timeout; human "
                                "inspection/reset required"}
            self._log("cycle_refused_quarantined_target",
                      {"name": name,
                       "quarantined_targets": quarantined})
            return report
        attempts = []
        for attempt in range(1, self.max_retries + 2):
            stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
            checkpoint_dir = (self.workdir / "checkpoints" /
                              f"{stamp}-{slug}-a{attempt}")
            suffix = 2
            while checkpoint_dir.exists():
                # 1-second stamp collisions must not mix two
                # checkpoints (v0.5.9 lane B suspect 4).
                checkpoint_dir = (self.workdir / "checkpoints" /
                                  f"{stamp}-{slug}-a{attempt}-{suffix}")
                suffix += 1
            before_files = {str(p): EvolutionGate._file_set(p)
                            for p in targets}
            checkpoint_tree(targets, checkpoint_dir, label=name)
            try:
                report = self._run_with_watchdog(
                    lambda: self.gate.run_cycle(
                        name, apply_fn, measure_fn, targets))
            except Exception as exc:  # crash or watchdog timeout
                self._restore(targets, checkpoint_dir, before_files)
                kind = ("timeout" if isinstance(
                    exc, concurrent.futures.TimeoutError) else "crash")
                attempts.append({"attempt": attempt, "kind": kind,
                                 "error": f"{type(exc).__name__}: {exc}",
                                 "rolled_back": True})
                if kind == "timeout":
                    # D-09: quarantine targets and stop retrying
                    # -- a retry would checkpoint/race the zombie
                    # thread's late write.
                    for t in targets:
                        if str(t) not in self.state[
                                "quarantined_targets"]:
                            self.state[
                                "quarantined_targets"].append(str(t))
                    self._save()
                self._log("cycle_failed_healed", {
                    "name": name, "attempt": attempt, "kind": kind,
                    "error": attempts[-1]["error"],
                    "quarantined_targets": list(self.state.get(
                        "quarantined_targets", []))})
                if kind == "timeout":
                    break
                continue
            # Gate verdict reached: kept, or rolled back by held-out
            # score. Both are healthy outcomes.
            self.state.update(consecutive_failures=0,
                              last_healthy=str(checkpoint_dir))
            self._save()
            report.update(attempts=attempts, healed=bool(attempts),
                          safe_mode=False)
            self._log("cycle_ok", {"name": name,
                                         "verdict": report["verdict"],
                                         "attempts": len(attempts)})
            return report
        # Retries exhausted: fail closed on the last healthy state.
        self.state["consecutive_failures"] += 1
        if suspect and suspect not in self.state["quarantined"]:
            self.state["quarantined"].append(suspect)
        if self.state["consecutive_failures"] >= self.failure_threshold:
            self.state["safe_mode"] = True
        self._save()
        timed_out = any(a["kind"] == "timeout" for a in attempts)
        # P1-8: an abandoned watchdog thread can still write after
        # rollback; timeout is unknown_state, never "restored".
        report = {"name": name,
                  "verdict": ("unknown_state" if timed_out
                              else "failed_closed"),
                  "attempts": attempts,
                  "state_restored": not timed_out,
                  "quarantined": suspect,
                  "safe_mode": self.state["safe_mode"],
                  "detail": "retries exhausted; last healthy state "
                            "restored; human attention required"}
        self._log("cycle_failed_closed", {
            "name": name, "attempts": len(attempts),
            "quarantined": suspect, "safe_mode": self.safe_mode})
        return report

    def diagnosis(self):
        return {"state": dict(self.state),
                "state_tampered": self.state_tampered,
                "state_verified": not self.state_tampered
                and self._anchored_digest()
                == _state_digest(self.state),
                "log_verified": self.log.verify(),
                "events": [e["event"] for e in self.log.entries()]}
