"""The evolving organism loop (Lane O).

One tick, in order, every stage logged to a hash-chained evolution
log the user can audit:

1. heartbeat — organism health (memory/skill audits, gate log, this
   log). Degraded health aborts the tick fail-closed: a tampered
   organism does not get to evolve itself further.
2. curiosity — observations become budgeted questions (contradiction /
   anomaly / evidence gap); investigation spends hard budget and a
   finding needs verified verbatim citations. Mechanism, not
   consciousness: anomaly detection plus a queue.
3. skills — measured outcomes in order. Failures/demotions are safety
   actions and always stand. A success that would *promote* a skill
   out of quarantine is a consequential change, so it runs through
   the held-out gate: checkpoint first, measure before/after, keep
   only with no score drop and zero guard regressions, otherwise
   roll back byte-for-byte (the promoting outcome is removed from
   the skill log; this evolution log keeps the verdict).
4. memory — provenance ageing (archive decayed, decisions exempt)
   and explicit conflict reconciliation, each as its own gated cycle
   over the memory files.
5. profile — per-device/user adaptation as a gated cycle over
   ``profile.json``.
6. final heartbeat + held-out measure + state digest in the log.

The gate is the existing self-healing evolution (checkpoint ->
held-out measure -> keep/rollback, crash -> restore last healthy,
circuit breaker -> safe mode until a human resets). Retries are 0
here: apply functions record evidence, and re-applying after a crash
could double-record; healing means rollback + fail-closed, and the
next tick retries cleanly. Publish/post/submit/spending are not
evolution actions and do not exist in this loop.

State layout under ``root``: ``state/`` (profile.json, skills-root/,
memory.db, curiosity/) is what checkpoints copy; ``gate/`` and
``evolution-log.jsonl`` live outside it so a rollback never erases
the audit trail of itself.
"""
import hashlib
import math
import json
import pathlib
import shutil
import time

from mothership_organism import (MemoryStore, OrganismKillSwitch,
                               SkillStore, heartbeat)
from mothership_organism._log import HashChainLog
from mothership_proactive import CuriosityQueue
from mothership_trust.self_heal import SelfHealingEvolution

from . import memory_ageing
from .benchmark import measure_state, seeded_tasks, validate_tasks
from .profiles import adapt_profile, default_profile, profile_diff

LABEL = ("offline organism loop; held-out tasks are seeded and "
         "labelled, real device/user testing held; no spending, "
         "publish, post, or submit in this loop")


def _sha256_file(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def _tree_digest(root):
    # Streamed in chunks and symlink-safe (C-29): never loads a
    # whole file, never follows a link out of the state tree.
    root = pathlib.Path(root)
    digest = hashlib.sha256()
    for file in sorted(root.rglob("*")):
        if "__pycache__" in file.parts:
            continue
        rel = file.relative_to(root).as_posix()
        if file.is_symlink():
            digest.update(rel.encode())
            digest.update(b"\0link\0")
            digest.update(str(file.readlink()).encode())
        elif file.is_file():
            digest.update(rel.encode())
            digest.update(b"\0")
            with open(file, "rb") as handle:
                for chunk in iter(lambda: handle.read(65536), b""):
                    digest.update(chunk)
    return digest.hexdigest()


class OrganismEvolution:
    def __init__(self, root, heldout_tasks=None, curiosity_budget=50,
                 trusted_registry=None, allow_unpinned_sources=False):
        self.root = pathlib.Path(root)
        self.state_dir = self.root / "state"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        # No held-out tasks supplied -> the labelled seeded set,
        # never an empty vacuous gate (P1-2). Hosts with a real
        # held-out set pass it explicitly; the source is recorded
        # so reports never present seeded scores as real.
        # Empty/omitted held-out = labelled seeded default,
        # never a vacuous gate and never labelled host-supplied.
        self.heldout_source = ("host_supplied" if heldout_tasks
                               else "seeded_default_labelled")
        self.tasks = validate_tasks(
            heldout_tasks if heldout_tasks else seeded_tasks())
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources
        self.profile_path = self.state_dir / "profile.json"
        if not self.profile_path.exists():
            self._write_profile(default_profile())
        self.skills = SkillStore(self.state_dir / "skills-root")
        self.memory = self._open_memory()
        self.curiosity = CuriosityQueue(
            self.state_dir / "curiosity", budget=curiosity_budget,
            trusted_registry=trusted_registry,
            allow_unpinned_sources=allow_unpinned_sources)
        self.kill_switch = OrganismKillSwitch(self.root)
        self.healer = SelfHealingEvolution(
            self.root / "gate", max_retries=0, failure_threshold=3)
        # Same switch object guards every gated change in tick().
        self.healer.gate.kill_switch = self.kill_switch
        self.log = HashChainLog(self.root / "evolution-log.jsonl")

    # -- state access ---------------------------------------------------
    def _open_memory(self):
        return MemoryStore(
            self.state_dir / "memory.db",
            trusted_registry=self.trusted_registry,
            allow_unpinned_sources=self.allow_unpinned_sources)

    def close(self):
        if self.memory is not None:
            self.memory.close()
            self.memory = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def profile(self):
        try:
            return json.loads(self.profile_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None  # corrupt profile: measure counts a regression

    def _write_profile(self, config):
        tmp = self.profile_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(config, indent=1, sort_keys=True),
            encoding="utf-8", newline="\n")
        tmp.replace(self.profile_path)

    def measure(self):
        """Held-out score of the current state (fresh reads)."""
        profile = self.profile()
        skill_states = {e["name"]: e["state"]
                        for e in self.skills.index()}
        fresh = self._open_memory()
        try:
            values = memory_ageing.active_values(fresh)
            known = memory_ageing.known_keys(fresh)
        finally:
            fresh.close()
        result = measure_state(profile, skill_states, values,
                               self.tasks,
                               known_memory_keys=known)
        if profile is None:
            result["regressions"] += 1
            result["detail"].append({
                "id": "profile-parse", "kind": "guard",
                "passed": False, "guard": True,
                "observed": "profile.json unreadable/corrupt",
                "prompt": ""})
        return result

    def health(self):
        if self.memory is None:
            self.memory = self._open_memory()
        status = heartbeat(memory_store=self.memory,
                           skill_store=self.skills,
                           evolution_gate=self.healer.gate)
        status["kill_switch"] = self.kill_switch.status()
        status["evolution_log_verified"] = self.log.verify()
        status["safe_mode"] = self.healer.safe_mode
        status["profile_ok"] = self.profile() is not None
        if not status["evolution_log_verified"] \
                or status["safe_mode"] or not status["profile_ok"]:
            status["health"] = "degraded"
        return status

    def state_digest(self):
        return _tree_digest(self.state_dir)

    # -- gated change ----------------------------------------------------
    def _gated(self, name, targets, apply_fn):
        """One checkpointed, held-out-gated change with rollback.

        Regression semantics: a regression is a guard task that
        *newly* fails versus this cycle's baseline. An unrelated
        guard that was already failing (a conflict not yet
        reconciled) must not block an improving change — the tick
        report still shows absolute guard failures before/after.
        """
        targets = [pathlib.Path(t) for t in targets]
        baseline_guards_passing = {
            d["id"] for d in self.measure()["detail"]
            if d["guard"] and d["passed"]}

        def measure_fn():
            result = self.measure()
            result["guard_failures"] = result["regressions"]
            result["regressions"] = sum(
                1 for d in result["detail"]
                if d["guard"] and not d["passed"]
                and d["id"] in baseline_guards_passing)
            return result

        touches_memory = any(
            t.name.startswith("memory.") for t in targets)
        if touches_memory:
            self.close()  # checkpoint/rollback copy a closed DB
        try:
            report = self.healer.run_cycle(
                name, apply_fn, measure_fn, targets)
        finally:
            if touches_memory and self.memory is None:
                self.memory = self._open_memory()
        baseline = report.get("baseline") or {}
        after = report.get("after") or {}
        self.log.append("gated_change", {
            "name": name, "verdict": report.get("verdict"),
            "baseline_score": baseline.get("score"),
            "after_score": after.get("score"),
            "regressions": after.get("regressions"),
            "checkpoint": report.get("checkpoint")})
        return report

    @staticmethod
    def _cycle_summary(name, report):
        baseline = report.get("baseline") or {}
        after = report.get("after") or {}
        return {"name": name, "verdict": report.get("verdict"),
                "baseline_score": baseline.get("score"),
                "after_score": after.get("score"),
                # New guard failures vs cycle baseline (gate axis)
                # plus absolute guard failures still open.
                "regressions": after.get("regressions"),
                "guard_failures": after.get("guard_failures")}

    # -- tick stages -------------------------------------------------------
    def _curiosity_stage(self, observations, evidence_fn, ts):
        stage = {"observed_questions": 0, "investigated": 0,
                 "answered": 0, "insufficient": 0, "error": None}
        if observations:
            found = self.curiosity.observe(observations, ts=ts)
            stage["observed_questions"] = len(found)
            self.log.append("curiosity_observed", {
                "observations": len(observations),
                "new_questions": [q["id"] for q in found]})
        if evidence_fn is not None:
            budget = (self.profile() or {}).get(
                "curiosity_budget_per_tick", 3)
            if isinstance(budget, bool) \
                    or not isinstance(budget, int):
                budget = 3
            for _ in range(max(0, min(budget, 10))):
                try:
                    result = self.curiosity.investigate_next(
                        evidence_fn, ts=ts)
                except Exception as exc:  # unverified evidence etc.
                    stage["error"] = f"{type(exc).__name__}: {exc}"[:300]
                    self.log.append("curiosity_error",
                                    {"error": stage["error"]})
                    break
                if result is None:
                    break  # budget spent or queue empty: honest stop
                stage["investigated"] += 1
                stage[result["verdict"]] = \
                    stage.get(result["verdict"], 0) + 1
                self.log.append("curiosity_investigated", result)
        stage["status"] = self.curiosity.status(ts=ts)
        return stage

    def _skill_stage(self, outcomes, cycles):
        stage = {"recorded": 0, "promotions": 0, "demotions": 0,
                 "promotions_rejected": 0, "refused": 0}
        for outcome in outcomes or []:
            name = outcome["name"]
            meta = self.skills.get(name)
            promoting = bool(outcome.get("success")) and meta \
                and meta["state"] == "quarantine" and len(
                    {o["session_id"] for o in meta["outcomes"]
                     if o["success"]} | {outcome["session_id"]}) >= 3
            if promoting:
                captured = {}

                def apply_promotion(outcome=outcome, captured=captured):
                    captured["meta"] = self.skills.record_outcome(
                        outcome["name"], True, outcome["session_id"],
                        outcome.get("evidence_ref", ""))

                report = self._gated(
                    f"skill-promote-{name}",
                    [self.state_dir / "skills-root"], apply_promotion)
                cycles.append(self._cycle_summary(
                    f"skill-promote-{name}", report))
                if report.get("verdict") == "kept":
                    stage["recorded"] += 1
                    # v0.6.3 P1: kept != promoted. The recent-
                    # window rate can refuse promotion while the
                    # gate keeps the outcome; counting a promotion
                    # anyway was a false success label.
                    if (captured.get("meta") or {}).get(
                            "state") == "promoted":
                        stage["promotions"] += 1
                elif report.get("verdict") == "rolled_back":
                    # Rolled back: skill stays quarantined, the
                    # promoting outcome is gone from the skill log,
                    # this log keeps the verdict + scores.
                    stage["promotions_rejected"] += 1
                else:  # failed_closed / safe_mode: refused, not judged
                    stage["refused"] += 1
                self.log.append("skill_promotion_gate", {
                    "name": name, "verdict": report.get("verdict")})
                continue
            try:
                before_state = meta["state"] if meta else None
                updated = self.skills.record_outcome(
                    name, bool(outcome.get("success")),
                    outcome["session_id"],
                    outcome.get("evidence_ref", ""))
            except Exception as exc:
                stage["refused"] += 1
                self.log.append("skill_outcome_refused", {
                    "name": name,
                    "error": f"{type(exc).__name__}: {exc}"[:300]})
                continue
            stage["recorded"] += 1
            if updated["state"] == "demoted" \
                    and before_state != "demoted":
                stage["demotions"] += 1
            self.log.append("skill_outcome", {
                "name": name, "success": bool(outcome.get("success")),
                "session_id": outcome["session_id"],
                "state": updated["state"]})
        return stage

    def _memory_stage(self, reconciliation, session_id, now, cycles):
        stage = {"conflicts_before": len(
                     memory_ageing.conflicts(self.memory, now)),
                 "ageing": memory_ageing.ageing_report(
                     self.memory, now),
                 "archived": [], "reconciliation": None}
        if stage["ageing"]["archive_candidates"]:
            captured = {}

            def apply_ageing(captured=captured):
                fresh = self._open_memory()
                try:
                    captured["archived"] = fresh.archive_decayed(
                        now=now)
                finally:
                    fresh.close()

            report = self._gated(
                "memory-ageing",
                [self.state_dir / "memory.db",
                 self.state_dir / "memory.audit.jsonl",
                 # Rollback must restore the log anchor too, or
                 # the restored log fails its own anchor check.
                 self.state_dir / "memory.audit.jsonl.anchor"], apply_ageing)
            cycles.append(self._cycle_summary("memory-ageing", report))
            if report.get("verdict") == "kept":
                stage["archived"] = captured.get("archived", [])
        if reconciliation:
            key = reconciliation["key"]
            values = memory_ageing.active_values(self.memory)
            winner = str(reconciliation["winning_value"])
            needs = values.get(key, []) != [winner]
            if needs:
                captured = {}

                def apply_reconcile(captured=captured):
                    fresh = self._open_memory()
                    try:
                        captured["result"] = memory_ageing.reconcile(
                            fresh, key, winner,
                            reconciliation["citations"], session_id,
                            kind=reconciliation.get("kind", "decision"))
                    finally:
                        fresh.close()

                report = self._gated(
                    f"memory-reconcile-{key}",
                    [self.state_dir / "memory.db",
                     self.state_dir / "memory.audit.jsonl",
                     self.state_dir
                     / "memory.audit.jsonl.anchor"],
                    apply_reconcile)
                cycles.append(self._cycle_summary(
                    f"memory-reconcile-{key}", report))
                stage["reconciliation"] = {
                    "verdict": report.get("verdict"),
                    "result": captured.get("result")
                    if report.get("verdict") == "kept" else None}
            else:
                stage["reconciliation"] = {"verdict": "no_op",
                                           "result": None}
        stage["conflicts_after"] = len(
            memory_ageing.conflicts(self.memory, now))
        stage["ageing_after"] = memory_ageing.ageing_report(
            self.memory, now)
        self.log.append("memory_stage", {
            "conflicts_before": stage["conflicts_before"],
            "conflicts_after": stage["conflicts_after"],
            "archived": stage["archived"],
            "reconciliation_verdict":
                (stage["reconciliation"] or {}).get("verdict")})
        return stage

    def _profile_stage(self, profile_input, cycles):
        if not profile_input:
            return {"verdict": "no_input", "changed_keys": []}
        old_config = self.profile()
        # Merge against the running profile (C-11): unmentioned
        # fields keep the user's/device's current values.
        new_config = adapt_profile(profile_input.get("device"),
                                   profile_input.get("user"),
                                   current=old_config)
        changed = profile_diff(old_config, new_config)
        if not changed:
            return {"verdict": "no_op", "changed_keys": []}
        report = self._gated(
            "profile-adapt", [self.profile_path],
            lambda: self._write_profile(new_config))
        cycles.append(self._cycle_summary("profile-adapt", report))
        stage = {"verdict": report.get("verdict"),
                 "changed_keys": changed
                 if report.get("verdict") == "kept" else [],
                 "attempted_keys": changed,
                 "profile": self.profile()}
        self.log.append("profile_stage", {
            "verdict": stage["verdict"],
            "changed_keys": stage["changed_keys"]})
        return stage

    # -- the loop ----------------------------------------------------------
    @staticmethod
    def _validate_tick_inputs(observations, skill_outcomes,
                              reconciliation, profile_input,
                              now=None):
        """Refuse malformed input before any stage mutates state.
        v0.6.4 lane B: wrong-typed containers crashed with
        AttributeError/TypeError mid-validation instead of a
        named refusal, and now=NaN poisoned every stage."""
        if now is not None and (isinstance(now, bool)
                                or not isinstance(now, (int, float))
                                or not math.isfinite(now)):
            raise ValueError("now must be a finite timestamp")
        for label, value in (("observations", observations),
                             ("skill_outcomes", skill_outcomes)):
            if value is not None and not isinstance(value, list):
                raise ValueError(f"{label} must be a list")
        if profile_input is not None and not isinstance(
                profile_input, dict):
            raise ValueError("profile_input must be an object")
        for obs in observations or []:
            if not isinstance(obs, dict) or not obs.get("key"):
                raise ValueError(
                    "observations must be dicts with a key")
        for outcome in skill_outcomes or []:
            if not isinstance(outcome, dict) \
                    or not outcome.get("name") \
                    or not outcome.get("session_id") \
                    or not isinstance(outcome.get("success"), bool):
                raise ValueError(
                    "skill_outcomes need name, session_id, and a "
                    "bool success")
        if reconciliation is not None:
            if not isinstance(reconciliation, dict) \
                    or not reconciliation.get("key") \
                    or not str(reconciliation.get(
                        "winning_value") or "").strip() \
                    or not reconciliation.get("citations"):
                raise ValueError(
                    "reconciliation needs key, winning_value, and "
                    "verbatim citations")
        if profile_input is not None:
            # Raises ProfileError on unknown/invalid keys, before
            # curiosity/skills/memory stages have run.
            adapt_profile(profile_input.get("device"),
                          profile_input.get("user"))

    def tick(self, observations=None, evidence_fn=None,
             skill_outcomes=None, reconciliation=None,
             profile_input=None, session_id="ses_tick", now=None):
        self._validate_tick_inputs(observations, skill_outcomes,
                                   reconciliation, profile_input,
                                   now=now)
        now = now if now is not None else time.time()
        before = self.measure()
        health_before = self.health()
        self.log.append("tick_started", {
            "session_id": session_id, "health": health_before["health"],
            "heldout_score": before["score"]})
        report = {"label": LABEL, "session_id": session_id,
                  "heldout_source": self.heldout_source,
                  "health_before": health_before["health"],
                  "heldout_before": before, "cycles": []}
        if self.kill_switch.status()["engaged"]:
            report.update(verdict="aborted_kill_switch",
                          kill_switch=self.kill_switch.status(),
                          heldout_after=self.measure(),
                          log_verified=self.log.verify())
            self.log.append("tick_aborted_kill_switch",
                            {"kill_switch":
                             self.kill_switch.status()})
            report["log_verified"] = self.log.verify()
            return report
        if health_before["health"] != "ok":
            # Fail-closed: a degraded/tampered organism (or one in
            # safe mode) does not evolve itself. Human inspection
            # first; the refusal is logged, never silent.
            report.update(verdict="aborted_degraded",
                          heldout_after=self.measure(),
                          log_verified=self.log.verify())
            self.log.append("tick_aborted_degraded",
                            {"health": health_before["health"]})
            return report
        report["curiosity"] = self._curiosity_stage(
            observations, evidence_fn, now)
        report["skills"] = self._skill_stage(
            skill_outcomes, report["cycles"])
        report["memory"] = self._memory_stage(
            reconciliation, session_id, now, report["cycles"])
        report["profile"] = self._profile_stage(
            profile_input, report["cycles"])
        after = self.measure()
        health_after = self.health()
        report.update(verdict="completed",
                      heldout_after=after,
                      health_after=health_after["health"],
                      state_sha256=self.state_digest(),
                      log_verified=self.log.verify())
        self.log.append("tick_finished", {
            "session_id": session_id,
            "heldout_before": before["score"],
            "heldout_after": after["score"],
            "regressions_after": after["regressions"],
            "cycles": report["cycles"],
            "state_sha256": report["state_sha256"]})
        report["log_verified"] = self.log.verify()
        return report

    # -- fault-injection self-healing drill --------------------------------
    def run_fault_drill(self):
        """Inject faults into an isolated clone; main state untouched.

        Drills: (1) regressing profile change -> gate rollback,
        byte-identical; (2) crash mid-apply after a partial write ->
        restore last healthy; (3) tampered evolution-log copy ->
        chain verification fails while the original verifies;
        (4) demoted skill refuses to load; (5) curiosity budget is a
        hard cap. Each result carries its numbers.
        """
        main_sha_before = self.state_digest()
        stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime())
        clone_root = self.root / "drills" / f"drill-{stamp}"
        suffix = 0
        while clone_root.exists():
            suffix += 1
            clone_root = self.root / "drills" / f"drill-{stamp}-{suffix}"
        self.close()
        try:
            shutil.copytree(self.state_dir, clone_root / "state")
        finally:
            self.memory = self._open_memory()
        clone = OrganismEvolution(
            clone_root, heldout_tasks=self.tasks,
            trusted_registry=self.trusted_registry,
            allow_unpinned_sources=self.allow_unpinned_sources)
        drills = []
        try:
            # 1. Regressing profile change rolls back byte-identical.
            current = clone.profile() or {}
            flipped = dict(current)
            flipped["language"] = "en" \
                if current.get("language") == "id" else "id"
            # Guard task: flipping the language must count as a
            # regression even if other held-out tasks happen to
            # reward the flipped value.
            clone.tasks = validate_tasks(self.tasks + [{
                "id": "drill-language", "kind": "profile_equals",
                "field": "language", "guard": True,
                "expected": current.get("language")}])
            sha_before = _sha256_file(clone.profile_path)
            report = clone._gated(
                "drill-regressing-profile", [clone.profile_path],
                lambda: clone._write_profile(flipped))
            sha_after = _sha256_file(clone.profile_path)
            drills.append({
                "name": "regressing_profile_rollback",
                "passed": report.get("verdict") == "rolled_back"
                and sha_before == sha_after,
                "verdict": report.get("verdict"),
                "baseline_score": (report.get("baseline") or {})
                .get("score"),
                "after_score": (report.get("after") or {}).get("score"),
                "profile_sha256_restored": sha_before == sha_after})
            clone.tasks = self.tasks

            # 2. Crash mid-apply: partial write, then raise. The
            # drill clone retries once (idempotent file write) and
            # still ends on the last healthy bytes.
            clone.healer.max_retries = 1
            sha_before = _sha256_file(clone.profile_path)

            def crash_apply():
                clone.profile_path.write_text('{"partial": ', encoding="utf-8", newline="\n")
                raise RuntimeError("injected crash mid-apply")

            report = clone._gated("drill-crash", [clone.profile_path],
                                  crash_apply)
            sha_after = _sha256_file(clone.profile_path)
            drills.append({
                "name": "crash_mid_apply_healed",
                "passed": report.get("verdict") == "failed_closed"
                and sha_before == sha_after
                and report.get("state_restored") is True,
                "verdict": report.get("verdict"),
                "attempts": len(report.get("attempts") or []),
                "state_restored": report.get("state_restored"),
                "profile_sha256_restored": sha_before == sha_after})
            clone.healer.max_retries = 0

            # 3. Tampered log copy is detected; original verifies.
            tampered_path = clone_root / "tampered-log.jsonl"
            lines = self.log.path.read_text(encoding="utf-8").splitlines() \
                if self.log.path.exists() else []
            if not lines:
                self.log.append("drill_anchor", {"purpose": "tamper "
                                                 "detection drill"})
                lines = self.log.path.read_text(encoding="utf-8").splitlines()
            record = json.loads(lines[-1])
            record["detail"] = dict(record.get("detail") or {},
                                    injected="tamper")
            tampered_path.write_text(
                "\n".join(lines[:-1] + [json.dumps(record)]) + "\n",
                    encoding="utf-8", newline="\n")
            drills.append({
                "name": "evolution_log_tamper_detected",
                "passed": not HashChainLog(tampered_path).verify()
                and self.log.verify(),
                "tampered_copy_verified":
                    HashChainLog(tampered_path).verify(),
                "original_verified": self.log.verify(),
                "log_entries": len(self.log.entries())})

            # 4. Demoted skill refuses to load.
            clone.skills.propose(
                "drill-skill", "fault drill skill",
                "# Drill\nSeeded for the demotion drill.",
                "ses_drill")
            for session in ("ses_drill_a", "ses_drill_b"):
                clone.skills.register_evidence(
                    session, f"evidence:drill-failure:{session}",
                    False, detail="fault drill")
                clone.skills.record_outcome(
                    "drill-skill", False, session,
                    f"evidence:drill-failure:{session}")
            try:
                clone.skills.load("drill-skill")
                refused = False
            except Exception:
                refused = True
            drills.append({
                "name": "demoted_skill_refused",
                "passed": refused and clone.skills.get(
                    "drill-skill")["state"] == "demoted",
                "state": clone.skills.get("drill-skill")["state"],
                "load_refused": refused})

            # 5. Curiosity budget is a hard cap.
            queue = CuriosityQueue(
                clone_root / "drill-curiosity", budget=1,
                allow_unpinned_sources=True)
            cite = [{"quote": "the seeded drill source line",
                     "source_ref": "drill.md",
                     "source_text": "the seeded drill source line"}]
            queue.observe([
                {"key": "drill_key", "value": "alpha",
                 "citations": cite},
                {"key": "drill_key", "value": "beta",
                 "citations": cite}])
            first = queue.investigate_next(lambda q: [])
            second = queue.investigate_next(lambda q: [])
            drills.append({
                "name": "curiosity_budget_hard_cap",
                "passed": first is not None and second is None
                and queue.status()["budget_left"] == 0,
                "first_verdict": (first or {}).get("verdict"),
                "second": second,
                "budget_left": queue.status()["budget_left"]})
        finally:
            clone.close()
        main_sha_after = self.state_digest()
        result = {"label": "fault injection on an isolated clone; "
                           "main state untouched",
                  "drills": drills,
                  "passed": sum(1 for d in drills if d["passed"]),
                  "total": len(drills),
                  "main_state_unchanged":
                      main_sha_before == main_sha_after}
        self.log.append("fault_drill", {
            "passed": result["passed"], "total": result["total"],
            "main_state_unchanged": result["main_state_unchanged"],
            "drills": [{"name": d["name"], "passed": d["passed"]}
                       for d in drills]})
        result["log_verified"] = self.log.verify()
        return result
