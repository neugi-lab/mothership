"""Gated self-evolution loop and organism heartbeat.

Loop rule (build -> measure -> adversarial critique -> fix ->
re-measure), mechanised: every self-change — code, memory
consolidation, skill promotion — runs through ``EvolutionGate``.
The gate checkpoints the target files first (manifest + SHA-256),
measures a held-out score before and after the change, keeps the
change only if the score holds or improves with zero regressions,
and otherwise rolls back automatically to the checkpoint. Every
cycle, kept or rolled back, is written to a hash-chained evolution
log the user can audit. Scheduling is deliberately external (cron /
systemd timer examples in docs/USAGE.md): the organism never installs
its own schedule, and publish/post/submit stay human-gated.
"""
import hashlib
import json
import math
import os
import pathlib
import re
import secrets
import shutil
import time

from mothership_portable_lock import flock_exclusive

from ._log import HashChainLog


class OrganismKilledError(ValueError):
    """The organism-level kill switch is engaged (fail-closed)."""


class OrganismKillSwitch:
    """Latched organism-level kill switch (lane C fix-all).

    One owner, one file: ``<home>/organism-kill-switch.json``.
    Engaging it stops the organism loop (evolution tick),
    proactive ticks and gated evolution cycles that share the
    home; it is not the computer-use switch and does not stop
    ordinary chat/fix runs. A corrupt or symlinked state file
    reads as ENGAGED: a switch whose state cannot be proven
    clear must never read clear. Re-arming is a named human act
    recorded with a bumped generation, so a stale clear state
    can never silently override a later engage.
    """

    FILENAME = "organism-kill-switch.json"

    def __init__(self, home):
        self.home = pathlib.Path(home)
        self.path = self.home / self.FILENAME

    def status(self):
        base = {"engaged": False, "generation": 0, "by": None,
                "reason": "", "ts": None,
                "label": "organism kill switch: stops evolution "
                         "tick, proactive tick and gated "
                         "evolution cycles for this home"}
        if self.path.is_symlink():
            return {**base, "engaged": True,
                    "reason": "kill-switch state is a symlink; "
                              "refusing to read it as clear"}
        if not self.path.exists():
            return base
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(doc, dict) \
                    or not isinstance(doc.get("engaged"), bool) \
                    or not isinstance(doc.get("generation"), int):
                raise ValueError("malformed kill-switch state")
        except (OSError, ValueError):
            return {**base, "engaged": True,
                    "reason": "kill-switch state unreadable/"
                              "corrupt; fail-closed engaged"}
        return {**base, "engaged": doc["engaged"],
                "generation": doc["generation"],
                "by": doc.get("by"),
                "reason": str(doc.get("reason") or ""),
                "ts": doc.get("ts")}

    def _write(self, engaged, by, reason):
        by = str(by or "").strip()
        if not by:
            raise OrganismKilledError(
                "kill switch engage/re-arm needs a named human "
                "(--by <your-name>); anonymous state changes "
                "are refused")
        self.home.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise OrganismKilledError(
                "kill-switch state path is a symlink; refusing "
                "to write through it")
        # Audit v0.10.23 #37: read-generation-replace under a
        # cross-process lock, re-reading inside it, so two
        # writers cannot both mint generation+1 and silently
        # lose an engage (or a rearm).
        lock_fd = os.open(
            self.home / ".organism-kill-switch.lock",
            os.O_CREAT | os.O_RDWR, 0o600)
        try:
            flock_exclusive(lock_fd)
            if self.path.is_symlink():
                raise OrganismKilledError(
                    "kill-switch state path is a symlink; "
                    "refusing to write through it")
            current = self.status()
            doc = {"engaged": bool(engaged),
                   "generation": int(current["generation"]) + 1,
                   "by": by,
                   "reason": str(reason or "")[:300],
                   "ts": time.time()}
            tmp = self.home / (
                f".kill-switch-{secrets.token_hex(6)}.tmp")
            fd = os.open(tmp,
                         os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                         0o600)
            try:
                with os.fdopen(fd, "w", encoding="utf-8",
                               newline="\n") as handle:
                    handle.write(json.dumps(doc, indent=1))
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                raise
            return self.status()
        finally:
            os.close(lock_fd)

    def engage(self, by, reason=""):
        return self._write(True, by, reason)

    def rearm(self, by, reason=""):
        return self._write(False, by, reason)

    def require_clear(self, action="organism action"):
        status = self.status()
        if status["engaged"]:
            raise OrganismKilledError(
                f"organism kill switch engaged"
                f"{' by ' + str(status['by']) if status['by'] else ''}"
                f" (generation {status['generation']}); "
                f"{action} refused. Re-arm with a named human: "
                "neugi-mothership evolve rearm --by <your-name>")
        return status


def _sha256(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


_SLUG = re.compile(r"[^a-z0-9]+")


def _slug(name):
    """Cycle names become path components; slugify or refuse
    (P2-5: '../../escape' used to crash after the change kept)."""
    slug = _SLUG.sub("-", str(name or "").lower()).strip("-")
    if not slug:
        raise ValueError("evolution cycle name needs letters/digits")
    return slug[:64]


def _target_key(path):
    """Checkpoint slot for a target: hash of its absolute path,
    never its basename (P0-2: a/x.txt and b/x.txt collided)."""
    import os
    absolute = os.path.normpath(os.path.abspath(str(path)))
    return hashlib.sha256(absolute.encode()).hexdigest()[:16]


def _is_symlink_component(path, base=None):
    path = pathlib.Path(path)
    if base is not None:
        # Components at/above the shared base are operator
        # or OS layout (macOS /var -> /private/var); a
        # symlink planted during apply lives below it.
        try:
            rel = path.absolute().relative_to(
                pathlib.Path(base).absolute())
        except ValueError:
            rel = None
        if rel is not None:
            cur = pathlib.Path(base).absolute()
            for part in rel.parts:
                cur = cur / part
                if cur.is_symlink():
                    return True
            return path.is_symlink()
    cur = pathlib.Path(path.anchor) if path.is_absolute() \
        else pathlib.Path(".")
    for part in path.parts:
        if part in (path.anchor, "/", ""):
            continue
        cur = cur / part
        if cur.is_symlink():
            return True
    return path.is_symlink()


def _restore_symlink(dest, link_target):
    """Recreate a checkpointed symlink at ``dest``.

    Windows without symlink privilege (WinError 1314,
    reaudit v0.10.14) cannot create links at all. The old
    rollback deleted the live target first and only then
    discovered that, leaving neither old nor restored
    state. Build the link under a temp name beside the
    destination FIRST: if creation is refused, raise a
    clear error with the live target untouched; only a
    proven link replaces it. Never fall back to copying
    the target's content: a link and a copy are different
    state, and the target may live outside the workdir.
    """
    dest = pathlib.Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(
        dest.name + ".mothership-link-tmp")
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    try:
        tmp.symlink_to(link_target)
    except OSError as exc:
        raise ValueError(
            f"rollback cannot recreate symlink {dest} -> "
            f"{link_target}: {exc} (on Windows this needs "
            "symlink privilege / Developer Mode); the live "
            "target was left untouched") from None
    if dest.is_symlink() or dest.exists():
        if dest.is_dir() and not dest.is_symlink():
            shutil.rmtree(dest)
        else:
            dest.unlink()
    os.replace(tmp, dest)


_SECRET_FILE = re.compile(
    r"(?i)(\.hmac\.key$|\.key$|\.pem$|(^|[._-])secret([._-]|$)"
    r"|(^|/)\.env($|[._-])|credential"
    # v0.6.3: ssh keys + token/auth json were checkpointed.
    r"|(^|[._-])id_(rsa|ed25519|ecdsa|dsa)($|[._-])"
    r"|(^|[._-])(token|auth|passwd|password)([._-]|$)"
    # v0.6.4 lane B: api-key files + credential dotfiles were
    # copied into checkpoints.
    r"|(^|[._-])api[-_]?key([._-]|$)"
    r"|(^|/)\.(npmrc|pypirc|netrc|envrc)$"
    r"|(^|/)kubeconfig$)")


def _is_secret_file(path):
    """Key/secret files are never copied into a checkpoint
    (C-29: every gate checkpoint duplicated the skill-store HMAC
    key). They are recorded as excluded and rollback preserves
    the live file instead of deleting it."""
    return bool(_SECRET_FILE.search(pathlib.Path(path).name))


def checkpoint_tree(paths, dest, label=""):
    """Copy ``paths`` (files or dirs) into ``dest`` with a manifest
    and SHA256SUMS. Returns the manifest dict.

    Layout: ``dest/<sha256(abs path)[:16]>/<relpath>`` per target,
    so same-basename targets never collide. Symlink targets and
    symlinks inside target dirs are recorded, never followed.
    """
    dest = pathlib.Path(dest)
    # v0.6.3 P1: a checkpoint inside its own target tree copies
    # itself, and rollback then deletes the checkpoint it is
    # restoring from. Refuse overlapping dest/target.
    dest_abs = pathlib.Path(dest).absolute()
    for raw in paths:
        src_abs = pathlib.Path(raw).absolute()
        if dest_abs == src_abs or src_abs in dest_abs.parents:
            raise ValueError(
                f"checkpoint dest {dest} is inside target {raw}; "
                "refusing self-copying checkpoint")
    dest.mkdir(parents=True, exist_ok=True)
    copied, targets = [], []
    for raw in paths:
        src = pathlib.Path(raw)
        key = _target_key(src)
        slot = dest / key
        entry = {"path": str(src.absolute()), "key": key,
                 "kind": "missing", "files": [], "symlinks": {},
                 "excluded": [], "excluded_hashes": {}}
        if src.is_symlink():
            entry["kind"] = "symlink"
            entry["link_target"] = os_readlink(src)
        elif src.is_dir():
            entry["kind"] = "dir"
            for file in sorted(src.rglob("*")):
                if "__pycache__" in file.parts:
                    continue
                rel = file.relative_to(src).as_posix()
                if file.is_file() and not file.is_symlink() \
                        and _is_secret_file(file):
                    entry["excluded"].append(rel)
                    # D-08: hash-only pin (never a copy) so a
                    # secret mutated by apply is detected, not
                    # silently preserved by rollback.
                    entry["excluded_hashes"][rel] = _sha256(file)
                elif file.is_symlink():
                    entry["symlinks"][rel] = os_readlink(file)
                elif file.is_file():
                    target = slot / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(file, target)
                    entry["files"].append(rel)
                    copied.append(f"{key}/{rel}")
        elif src.is_file():
            entry["kind"] = "file"
            if _is_secret_file(src):
                entry["excluded"].append(src.name)
                entry["excluded_hashes"][src.name] = _sha256(src)
            else:
                slot.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, slot / src.name)
                entry["files"].append(src.name)
                copied.append(f"{key}/{src.name}")
        targets.append(entry)
    sums = {rel: _sha256(dest / rel) for rel in copied}
    (dest / "SHA256SUMS").write_text(
        "".join(f"{digest}  {rel}\n" for rel, digest in
                sorted(sums.items())), encoding="utf-8", newline="\n")
    manifest = {"label": label, "created_at": time.time(),
                "files": copied, "sha256": sums,
                "targets": targets}
    (dest / "MANIFEST.json").write_text(json.dumps(manifest, indent=1),
        encoding="utf-8", newline="\n")
    return manifest


def os_readlink(path):
    import os
    return os.readlink(path)


class EvolutionGate:
    """One gated self-change: checkpoint, measure, keep or roll back.

    ``measure_fn`` returns {"score": float in [0,1],
    "total": int > 0, "passed": int, "regressions": int} from a
    held-out set the change was not tuned on. A measure without a
    positive ``total`` is no evidence and can never keep a change
    (C-10); malformed counts raise and roll back.
    ``target_paths`` are the files/dirs the change may touch; rollback
    restores them byte-for-byte and removes files the change added
    inside target directories.

    P0-2: any exception in baseline/apply/measure rolls back from
    the checkpoint, logs verdict ``error`` and re-raises — a
    half-applied change never lingers unlogged. Rollback refuses
    to write through a symlink component in the target.
    """

    def __init__(self, workdir, max_checkpoints=20,
                 kill_switch=None):
        # Organism-level kill switch: when supplied, an engaged
        # switch refuses the cycle up front and rolls back a
        # cycle that was engaged mid-apply (checked before keep).
        self.kill_switch = kill_switch
        self.workdir = pathlib.Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        if isinstance(max_checkpoints, bool) \
                or not isinstance(max_checkpoints, int) \
                or max_checkpoints < 1:
            raise ValueError("max_checkpoints must be an int >= 1")
        self.max_checkpoints = max_checkpoints
        self.log = HashChainLog(self.workdir / "evolution-log.jsonl")

    def _prune_checkpoints(self, keep_dir):
        """Bounded retention (C-29): oldest checkpoint dirs go,
        the just-written one never does."""
        root = self.workdir / "checkpoints"
        if not root.is_dir():
            return
        dirs = sorted((d for d in root.iterdir()
                       if d.is_dir() and not d.is_symlink()),
                      key=lambda d: d.stat().st_mtime)
        excess = len(dirs) - self.max_checkpoints
        for old in dirs:
            if excess <= 0:
                break
            if old == keep_dir:
                continue
            shutil.rmtree(old, ignore_errors=True)
            excess -= 1

    @staticmethod
    def _check_measure(measure, label):
        if not isinstance(measure, dict):
            raise ValueError(f"{label} measure must be a dict")
        score = measure.get("score")
        if isinstance(score, bool) \
                or not isinstance(score, (int, float)) \
                or not math.isfinite(score) \
                or not 0.0 <= score <= 1.0:
            raise ValueError(
                f"{label} score must be a finite number in "
                f"[0, 1], got {score!r}")
        total = measure.get("total")
        if total is not None and (isinstance(total, bool)
                                  or not isinstance(total, int)
                                  or total < 0):
            raise ValueError(
                f"{label} total must be an int >= 0, got {total!r}")
        passed = measure.get("passed")
        if passed is not None:
            if isinstance(passed, bool) \
                    or not isinstance(passed, int) or passed < 0 \
                    or not isinstance(total, int) \
                    or passed > total:
                raise ValueError(
                    f"{label} passed must be an int in "
                    f"[0, total], got {passed!r}/{total!r}")
            if total and abs(score - passed / total) > 0.01:
                raise ValueError(
                    f"{label} score {score!r} disagrees with "
                    f"passed/total {passed}/{total}")
        # v0.6.2 P2: regressions/passed are required evidence,
        # not defaults. A missing field used to read as zero
        # regressions / uncounted passes and keep the change.
        if isinstance(total, int) and total > 0 \
                and "regressions" not in measure:
            raise ValueError(
                f"{label} regressions is required evidence")
        regressions = measure.get("regressions", 0)
        if isinstance(regressions, bool) \
                or not isinstance(regressions, int) \
                or regressions < 0:
            raise ValueError(
                f"{label} regressions must be an int >= 0")
        if isinstance(total, int) and total > 0 \
                and passed is None:
            raise ValueError(
                f"{label} passed is required when total > 0")
        # D-08: when the measure carries per-task detail and/or a
        # held-out set hash, bind the counts to them -- passed
        # must recompute from detail rows, detail must cover the
        # total, and the hash must be a real digest. (Counts
        # without detail remain caller-asserted and are labelled
        # as such in the cycle report.)
        detail = measure.get("detail")
        if detail is not None:
            if not isinstance(detail, list) \
                    or len(detail) != total:
                raise ValueError(
                    f"{label} detail must list one row per "
                    "held-out task (len == total)")
            recomputed = 0
            seen_tasks = set()
            for row in detail:
                if not isinstance(row, dict) \
                        or not isinstance(row.get("passed"), bool):
                    raise ValueError(
                        f"{label} detail rows need bool passed")
                # v0.6.9 lane D: the same task row repeated
                # padded passed/total (one easy task counted
                # twice). Rows carrying a task/id must be
                # distinct tasks.
                task_id = row.get("task", row.get("id"))
                if task_id is not None:
                    if str(task_id) in seen_tasks:
                        raise ValueError(
                            f"{label} detail repeats task "
                            f"{task_id!r}; one task counted twice "
                            "is not held-out evidence")
                    seen_tasks.add(str(task_id))
                recomputed += bool(row["passed"])
            if recomputed != passed:
                raise ValueError(
                    f"{label} passed {passed} does not recompute "
                    f"from detail ({recomputed})")
        heldout = measure.get("heldout_sha256")
        if heldout is not None and not re.fullmatch(
                r"[0-9a-f]{64}", str(heldout)):
            raise ValueError(
                f"{label} heldout_sha256 must be a sha256 digest")

    def run_cycle(self, name, apply_fn, measure_fn, target_paths,
                  containment_root=None):
        if self.kill_switch is not None:
            self.kill_switch.require_clear(
                "gated evolution cycle")
        slug = _slug(name)
        cycle_id = time.strftime("%Y%m%dT%H%M%S", time.gmtime()) \
            + "-" + slug
        suffix = 0
        while (self.workdir / "checkpoints" / cycle_id).exists():
            suffix += 1
            cycle_id = (time.strftime("%Y%m%dT%H%M%S",
                                      time.gmtime())
                        + f"-{slug}-{suffix}")
        targets = [pathlib.Path(p) for p in target_paths]
        # Audit v0.10.23 P1: a hash-chain log target must
        # checkpoint its .anchor sibling too, otherwise
        # rollback restores the log but not the anchor and
        # every later append fails verify permanently.
        for target in list(targets):
            anchor = target.with_suffix(
                target.suffix + ".anchor")
            if target.suffix == ".jsonl" \
                    and anchor not in targets:
                targets.append(anchor)
        # D-08: an empty target list checkpoints nothing and
        # contains nothing; apply would mutate freely and the
        # cycle could still be "kept". Refuse.
        if not targets:
            raise ValueError(
                "evolution cycle needs at least one target path; "
                "empty targets contain nothing")
        # v0.6.5 P1: a symlink target's rollback rewrote the
        # link and left the outside file mutated; an explicit
        # secret-file target is excluded from checkpoint, so
        # rollback could not restore it. Both refused up front.
        for target in targets:
            if target.is_symlink():
                raise ValueError(
                    f"evolution target {target} is a symlink; "
                    "refusing (rollback cannot contain it)")
            if target.is_file() and _is_secret_file(target):
                raise ValueError(
                    f"evolution target {target} is a secret "
                    "file; refusing (never checkpointed, so "
                    "rollback could not restore it)")
        checkpoint_dir = self.workdir / "checkpoints" / cycle_id
        manifest = checkpoint_tree(targets, checkpoint_dir,
                                   label=name)
        containment_before = self._containment_digest(
            containment_root, targets) \
            if containment_root else None
        baseline = after = None
        # v0.6.9 lane D: rollback covers the baseline phase
        # too -- a measure_fn that mutated targets and then
        # raised used to leave the mutation in place, logged
        # as rollback "not_needed". Measure is read-only by
        # contract; anything it wrote is restored.
        applied = True
        try:
            baseline = measure_fn()
            self._check_measure(baseline, "baseline")
            apply_fn()
            _swapped = [t for t in targets if t.is_symlink()]
            if _swapped:
                # Roll back and report, do not raise: the gate
                # contained the change (v0.6.5).
                self._rollback(targets, checkpoint_dir, manifest)
                report = {
                    "cycle": cycle_id, "name": name,
                    "verdict": "rolled_back",
                    "reason": "symlink_swap",
                    "baseline": baseline, "after": None,
                    "checkpoint": f"checkpoints/{cycle_id}",
                    "checkpoint_files": len(manifest["files"])}
                self.log.append("evolution_cycle", {
                    "cycle": cycle_id, "verdict": "rolled_back",
                    "reason": "symlink_swap",
                    "baseline_score": baseline["score"],
                    "after_score": None, "regressions": 1})
                (self.workdir / f"cycle-{cycle_id}.json"
                 ).write_text(json.dumps(report, indent=1,
                                         default=str), encoding="utf-8", newline="\n")
                self._prune_checkpoints(checkpoint_dir)
                return report
            after = measure_fn()
            self._check_measure(after, "after")
        except BaseException as exc:
            rollback_error = None
            if applied:
                try:
                    self._rollback(targets, checkpoint_dir, manifest)
                except Exception as rb_exc:  # recorded, not hidden
                    rollback_error = (f"{type(rb_exc).__name__}: "
                                      f"{rb_exc}")[:300]
            report = {
                "cycle": cycle_id, "name": name, "verdict": "error",
                "error": f"{type(exc).__name__}: {exc}"[:300],
                "baseline": baseline, "after": after,
                "checkpoint": f"checkpoints/{cycle_id}",
                "checkpoint_files": len(manifest["files"]),
                "rollback": ("failed: " + rollback_error
                             if rollback_error else
                             "done" if applied else "not_needed"),
            }
            self.log.append("evolution_cycle", {
                "cycle": cycle_id, "verdict": "error",
                "error": report["error"],
                "rollback": report["rollback"],
                "baseline_score": (baseline or {}).get("score"),
                "after_score": (after or {}).get("score")})
            (self.workdir / f"cycle-{cycle_id}.json").write_text(
                json.dumps(report, indent=1, default=str), encoding="utf-8", newline="\n")
            raise
        # D-08 containment + secret mutation: anything changed
        # outside the declared targets (within the declared
        # containment root) or a secret file inside a target dir
        # changed hash -> roll back targets, never keep. Outside
        # changes themselves cannot be restored by this gate and
        # are named in the report, not hidden.
        outside_changes = []
        if containment_root:
            outside_changes = self._containment_diff(
                containment_before,
                self._containment_digest(containment_root, targets))
        secret_mutated = self._secret_mutations(targets, manifest)
        if outside_changes or secret_mutated:
            self._rollback(targets, checkpoint_dir, manifest)
            report = {
                "cycle": cycle_id, "name": name,
                "verdict": "rolled_back",
                "reason": ("outside_target_mutation"
                           if outside_changes
                           else "secret_file_mutated"),
                "outside_changes": outside_changes[:50],
                "secret_mutated": secret_mutated,
                "baseline": baseline, "after": after,
                "checkpoint": f"checkpoints/{cycle_id}",
                "checkpoint_files": len(manifest["files"])}
            self.log.append("evolution_cycle", {
                "cycle": cycle_id, "verdict": "rolled_back",
                "reason": report["reason"],
                "outside_changes": outside_changes[:50],
                "secret_mutated": secret_mutated,
                "baseline_score": baseline["score"],
                "after_score": after["score"], "regressions": 1})
            (self.workdir / f"cycle-{cycle_id}.json").write_text(
                json.dumps(report, indent=1, default=str), encoding="utf-8", newline="\n")
            self._prune_checkpoints(checkpoint_dir)
            return report
        # Engaged mid-cycle: the human stop wins over a good
        # score. Roll back and record it; never keep.
        if self.kill_switch is not None \
                and self.kill_switch.status()["engaged"]:
            self._rollback(targets, checkpoint_dir, manifest)
            report = {
                "cycle": cycle_id, "name": name,
                "verdict": "rolled_back",
                "reason": "organism_kill_switch",
                "kill_switch": self.kill_switch.status(),
                "baseline": baseline, "after": after,
                "checkpoint": f"checkpoints/{cycle_id}",
                "checkpoint_files": len(manifest["files"])}
            self.log.append("evolution_cycle", {
                "cycle": cycle_id, "verdict": "rolled_back",
                "reason": "organism_kill_switch",
                "baseline_score": baseline["score"],
                "after_score": after["score"], "regressions": 1})
            (self.workdir / f"cycle-{cycle_id}.json").write_text(
                json.dumps(report, indent=1, default=str), encoding="utf-8", newline="\n")
            self._prune_checkpoints(checkpoint_dir)
            return report
        # Empty or uncounted held-out can never keep a change
        # (P1-2/C-10): total missing or 0 is a vacuous score,
        # not evidence, however good it looks.
        empty_heldout = not baseline.get("total") \
            or not after.get("total")
        # v0.6.2 P2: the held-out set must be the same size
        # before and after (a shrinking total faked 1.0), and
        # the keep decision uses recomputed passed/total, not
        # the caller-written score (inflation inside the old
        # 0.01 tolerance kept a real regression).
        heldout_changed = not empty_heldout and (
            baseline["total"] != after["total"]
            # v0.6.9 lane D: a held-out hash on only one side
            # proves nothing about sameness -- both or neither.
            or bool(baseline.get("heldout_sha256"))
            != bool(after.get("heldout_sha256"))
            or (baseline.get("heldout_sha256")
                and after.get("heldout_sha256")
                and baseline["heldout_sha256"]
                != after["heldout_sha256"]))
        keep = not empty_heldout and not heldout_changed \
            and after["passed"] / after["total"] \
            >= baseline["passed"] / baseline["total"] \
            and after["regressions"] == 0
        if not keep:
            self._rollback(targets, checkpoint_dir, manifest)
        report = {
            "cycle": cycle_id, "name": name,
            "verdict": "kept" if keep else "rolled_back",
            "baseline": baseline, "after": after,
            "checkpoint": f"checkpoints/{cycle_id}",
            "checkpoint_files": len(manifest["files"]),
            "measure_binding": (
                "held-out detail/hash bound"
                if after.get("detail") is not None
                or after.get("heldout_sha256")
                else "caller-asserted counts (no held-out "
                     "detail/hash supplied)"),
            "containment": (
                f"digest over {containment_root}"
                if containment_root else
                "declared targets only (no containment root)"),
        }
        if empty_heldout:
            report["reason"] = "no_heldout"
        elif heldout_changed:
            report["reason"] = "heldout_changed"
        self.log.append("evolution_cycle", {
            "cycle": cycle_id, "verdict": report["verdict"],
            "baseline_score": baseline["score"],
            "after_score": after["score"],
            "regressions": after.get("regressions", 0)})
        (self.workdir / f"cycle-{cycle_id}.json").write_text(
            json.dumps(report, indent=1, default=str), encoding="utf-8", newline="\n")
        self._prune_checkpoints(checkpoint_dir)
        return report

    @staticmethod
    def _file_set(path):
        if path.is_dir() and not path.is_symlink():
            return {str(f.relative_to(path)) for f in path.rglob("*")
                    if f.is_file() and "__pycache__" not in f.parts}
        return {path.name} if path.exists() else set()

    @staticmethod
    def _secret_mutations(targets, manifest):
        mutated = []
        by_key = {t["key"]: t for t in manifest.get("targets", [])}
        for target in targets:
            entry = by_key.get(_target_key(target)) or {}
            for rel, digest in (entry.get("excluded_hashes")
                                or {}).items():
                path = target / rel if entry.get("kind") == "dir" \
                    else target
                try:
                    current = _sha256(path)
                except OSError:
                    current = None
                if current != digest:
                    mutated.append(str(path))
        return mutated

    def _containment_digest(self, root, targets):
        root = pathlib.Path(root)
        target_abs = [t.absolute() for t in targets]
        digest = {}
        if not root.is_dir():
            return digest
        for file in sorted(root.rglob("*")):
            if "__pycache__" in file.parts or file.is_symlink() \
                    or not file.is_file():
                continue
            absolute = file.absolute()
            if any(absolute == t or t in absolute.parents
                   for t in target_abs):
                continue
            if self.workdir.absolute() in absolute.parents:
                continue
            try:
                digest[str(file.relative_to(root))] = _sha256(file)
            except OSError:
                digest[str(file.relative_to(root))] = None
        return digest

    @staticmethod
    def _containment_diff(before, after):
        keys = set(before) | set(after)
        return sorted(k for k in keys
                      if before.get(k) != after.get(k))

    def _rollback(self, targets, checkpoint_dir, manifest=None):
        if not isinstance(manifest, dict) \
                or "targets" not in manifest:
            # self_heal passes its before_files dict here; the
            # manifest on disk is the authority either way.
            manifest = json.loads(
                (pathlib.Path(checkpoint_dir)
                 / "MANIFEST.json").read_text(encoding="utf-8"))
        by_key = {t["key"]: t for t in manifest.get("targets", [])}
        for target in targets:
            entry = by_key.get(_target_key(target))
            if entry is None:
                continue
            slot = pathlib.Path(checkpoint_dir) / entry["key"]
            # Never write through a symlink (P0-2): if the target
            # or any component became a symlink during apply,
            # remove the link itself and restore in place.
            base = pathlib.Path(
                os.path.commonpath(
                    [str(self.workdir.absolute()),
                     str(pathlib.Path(target).absolute())]))
            if _is_symlink_component(target, base) \
                    and entry["kind"] != "symlink":
                if target.is_symlink():
                    target.unlink()
                elif _is_symlink_component(target.parent,
                                           base):
                    raise ValueError(
                        f"rollback refused: symlink component in "
                        f"parent of {target}")
            if entry["kind"] == "symlink":
                _restore_symlink(target, entry["link_target"])
            elif entry["kind"] == "dir":
                if target.is_symlink():
                    target.unlink()
                target.mkdir(parents=True, exist_ok=True)
                keep = set(entry["files"]) | set(entry["symlinks"]) \
                    | set(entry.get("excluded") or [])
                for file in sorted(target.rglob("*"), reverse=True):
                    if "__pycache__" in file.parts:
                        continue
                    rel = file.relative_to(target).as_posix()
                    if file.is_symlink() or file.is_file():
                        if rel not in keep:
                            file.unlink()
                    elif file.is_dir() and rel not in {
                            str(pathlib.PurePosixPath(k).parent)
                            for k in keep}:
                        try:
                            file.rmdir()
                        except OSError:
                            pass
                for rel in entry["files"]:
                    dest = target / rel
                    if dest.is_symlink():
                        dest.unlink()
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if _is_symlink_component(dest.parent,
                                             base):
                        raise ValueError(
                            f"rollback refused: symlink component "
                            f"in {dest.parent}")
                    shutil.copy2(slot / rel, dest)
                for rel, link in entry["symlinks"].items():
                    _restore_symlink(target / rel, link)
            elif entry["kind"] == "file":
                if entry.get("excluded"):
                    continue  # secret file: preserve live copy
                if target.is_symlink():
                    target.unlink()
                if target.is_dir():
                    shutil.rmtree(target)
                target.parent.mkdir(parents=True, exist_ok=True)
                if _is_symlink_component(target.parent,
                                         base):
                    raise ValueError(
                        f"rollback refused: symlink component in "
                        f"{target.parent}")
                shutil.copy2(slot / target.name, target)
            else:  # missing before: remove whatever apply created
                if target.is_symlink() or target.is_file():
                    target.unlink()
                elif target.is_dir():
                    shutil.rmtree(target)


def heartbeat(memory_store=None, skill_store=None, session_store=None,
              evolution_gate=None, version="", kill_switch=None):
    """Organism health in one dict: store audits, counts, last cycle.
    Degraded means an audit chain or proof check failed — never a
    silent green."""
    status = {"version": version, "ts": time.time(), "health": "ok"}
    if memory_store is not None:
        status["memory"] = memory_store.audit()
        if not status["memory"]["ok"]:
            status["health"] = "degraded"
    if skill_store is not None:
        status["skills"] = skill_store.audit()
        if not status["skills"]["ok"]:
            status["health"] = "degraded"
    if session_store is not None:
        sessions = session_store.list()
        # v0.6.3 P1: count-only session health read "ok" over a
        # tampered event chain. Verify every chain.
        def _chain_ok(entry):
            try:
                return bool(session_store.resume(
                    entry["id"])["chain_verified"])
            except Exception:
                return False
        chain_ok = all(_chain_ok(s) for s in sessions)
        status["sessions"] = {"count": len(sessions),
                              "latest": sessions[-1]["id"]
                              if sessions else None,
                              "chain_verified": chain_ok}
        if not chain_ok:
            status["health"] = "degraded"
    if evolution_gate is not None:
        entries = evolution_gate.log.chain_entries() or []
        status["evolution"] = {
            "cycles": len(entries),
            "log_verified": evolution_gate.log.verify(),
            "last": entries[-1]["detail"] if entries else None}
        if not status["evolution"]["log_verified"]:
            status["health"] = "degraded"
    if kill_switch is not None:
        status["kill_switch"] = kill_switch.status()
        if status["kill_switch"]["engaged"]:
            # Killed is its own honest state, never "ok".
            status["health"] = "killed"
    return status


def run_feedback_cycle(home, claim, kind, session_id, citations,
                       trusted_registry=None, supersedes=None):
    """One real evolution cycle from recorded user feedback.

    The feedback is a proof-carrying memory claim (verbatim
    citation from a human-pinned source, same gate as
    ``memory add``). It is applied through the existing
    EvolutionGate over the memory files: checkpoint first,
    held-out measure before/after (feedback claim present and
    audit-verified + memory audit ok), keep only on no drop
    and zero regressions, otherwise byte-for-byte rollback.
    Feedback already learned (identical active audit-verified
    claim) is refused instead of minting a fake cycle, and an
    engaged organism kill switch refuses before anything runs.
    Returns the gate report plus ``learning_proof`` when kept.
    """
    from .memory import MemoryStore
    home = pathlib.Path(home)
    home.mkdir(parents=True, exist_ok=True)
    kill_switch = OrganismKillSwitch(home)
    kill_switch.require_clear("feedback evolution cycle")
    claim = str(claim or "").strip()
    memory_path = home / "memory.db"
    audit_path = memory_path.with_suffix(".audit.jsonl")

    def present_and_audit():
        store = MemoryStore(memory_path,
                            trusted_registry=trusted_registry)
        try:
            audit_ok = bool(store.audit()["ok"])
            present = any(
                mem["claim"] == claim
                and mem["status"] == "active"
                and mem.get("audit_verified")
                for mem in store.list(status="active"))
            return present, audit_ok
        finally:
            store.close()

    present, _audit_ok = present_and_audit()
    if present and not supersedes:
        raise ValueError(
            "feedback already learned: an identical active "
            "audit-verified memory exists; no cycle was run "
            "(a repeat is not a new evolution cycle)")
    heldout_sha = hashlib.sha256(json.dumps(
        {"claim": claim, "kind": kind},
        sort_keys=True).encode()).hexdigest()

    def measure_fn():
        is_present, audit_ok = present_and_audit()
        detail = [
            {"task": "feedback-claim-present-audit-verified",
             "passed": bool(is_present)},
            {"task": "memory-audit-ok", "passed": bool(audit_ok)},
        ]
        passed = sum(1 for row in detail if row["passed"])
        return {"score": passed / len(detail),
                "total": len(detail), "passed": passed,
                "regressions": 0 if audit_ok else 1,
                "detail": detail, "heldout_sha256": heldout_sha}

    captured = {}

    def apply_fn():
        store = MemoryStore(memory_path,
                            trusted_registry=trusted_registry)
        try:
            captured["memory_id"] = store.add(
                claim, kind, session_id, citations,
                supersedes=supersedes)
        finally:
            store.close()

    gate = EvolutionGate(home / "evolution",
                         kill_switch=kill_switch)
    report = gate.run_cycle(
        "feedback-learning", apply_fn, measure_fn,
        [memory_path, audit_path])
    report["feedback"] = {"claim": claim, "kind": kind,
                          "session_id": session_id,
                          "supersedes": supersedes}
    report["kill_switch"] = kill_switch.status()
    if report["verdict"] == "kept":
        store = MemoryStore(memory_path,
                            trusted_registry=trusted_registry)
        try:
            mem = store.get(captured.get("memory_id"))
        finally:
            store.close()
        report["learning_proof"] = {
            "memory_id": captured.get("memory_id"),
            "claim": mem["claim"] if mem else None,
            "status": mem["status"] if mem else None,
            "audit_verified": bool(
                mem and mem.get("audit_verified")),
            "citations": [
                {"source_ref": c["source_ref"],
                 "quote_sha256": c["quote_sha256"]}
                for c in (mem or {}).get("citations") or []],
        }
    else:
        report["learning_proof"] = None
    return report
