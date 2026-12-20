"""Honest head-to-head harness benchmark (Lane I).

Absorbed patterns: SWE-bench grading (resolved = every FAIL_TO_PASS
test passes AND every PASS_TO_PASS test still passes; missing/
timeout/apply-failure counts unresolved; apply rate reported beside
resolve rate), SWE-agent trajectory recording, FREEHAND's cost/time
meter, and MotherShip eval discipline: interim numbers labelled,
no winner claim without measurement, confounds named.

This runner is OFFLINE and model-free: a "harness adapter" is a
callable that receives a task + an isolated workspace copy and
returns file edits (or raises / times out). Real harness-vs-harness
runs (Claude Code vs Codex vs MotherShip on the same model, same
tasks, same budget) plug in as adapters later, behind human
approval for any spending. Until then this module proves the
grading machinery on synthetic tasks and refuses to crown a winner
when n is small, confidence intervals overlap, or run conditions
(model/temperature/budget) differ between contenders.
"""
import fnmatch
import json
import math
import pathlib
import statistics
import tempfile
import time

from ._common import CodingError, safe_relpath, sha256_text
from .loop import CommandTable, TestLintLoop

__all__ = ["BenchTask", "run_head_to_head", "wilson_interval",
           "METHODOLOGY"]

METHODOLOGY = """\
Head-to-head methodology (binding for any published comparison):
1. Same tasks, same base state, same test labels for every harness.
2. Same underlying model + temperature + token/time budget, or the
   difference is declared as a confound and no winner is claimed.
3. Each run starts from a clean isolated copy; no state leaks.
4. Resolved = all FAIL_TO_PASS pass AND all PASS_TO_PASS pass.
   Apply failure, timeout, crash, missing output = unresolved.
5. Report resolve rate WITH apply rate, median time, and cost/tokens
   when the adapter reports them (unknown stays unknown).
6. Repeat each task k>=3 with varied seeds/paraphrases for pass^k;
   a single run is an anecdote, labelled as such.
7. Winner only when Wilson 95% intervals separate AND n>=30 tasks;
   otherwise the honest verdict is "not distinguishable yet".
8. Held-out tasks for claims; public tasks for debugging only.
"""


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _finite_number(value):
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and math.isfinite(value))


class BenchTask:
    def __init__(self, task_id, files, fail_to_pass, pass_to_pass,
                 test_commands, prompt="", protected_files=None):
        if not isinstance(task_id, str) or not task_id.strip():
            raise CodingError("task needs a non-empty string id")
        if not isinstance(files, dict) or not files:
            raise CodingError("task needs initial files")
        if not isinstance(prompt, str):
            raise CodingError("task prompt must be text")
        self.task_id = task_id.strip()
        self.files = {}
        for path, content in files.items():
            rel = safe_relpath(path)
            if rel in self.files:
                raise CodingError(
                    f"duplicate task file after normalizing: {rel}")
            if not isinstance(content, str):
                raise CodingError(
                    f"task file {rel} content must be text")
            self.files[rel] = content
        for name, labels in (("FAIL_TO_PASS", fail_to_pass),
                             ("PASS_TO_PASS", pass_to_pass)):
            if labels is None and name == "PASS_TO_PASS":
                labels = []
            if (not isinstance(labels, (list, tuple))
                    or not all(isinstance(x, str) and x.strip()
                               for x in labels)):
                raise CodingError(
                    f"{name} must be a list of test labels")
            if len(set(labels)) != len(labels):
                raise CodingError(f"duplicate {name} test label")
        if not fail_to_pass:
            raise CodingError("task needs at least one FAIL_TO_PASS "
                              "test label (else it proves nothing)")
        self.fail_to_pass = list(fail_to_pass)
        self.pass_to_pass = list(pass_to_pass or [])
        if set(self.fail_to_pass) & set(self.pass_to_pass):
            raise CodingError(
                "a test label cannot be both FAIL_TO_PASS and "
                "PASS_TO_PASS")
        self.commands = CommandTable(test_commands)
        for label in self.fail_to_pass + self.pass_to_pass:
            self.commands.argv(label)
        # Files a grading command executes are test machinery, not
        # solution surface (v0.6.7 lane B): an edit rewriting the
        # check script would grade itself.  SWE-bench resets test
        # files before grading; here edits to them are refused.
        self.protected_files = set()

        def protect(arg):
            """Protect every task file a grading argv element
            can execute (Savant P1 #7): an exact file, a
            directory target (``pytest tests`` protects the
            whole tests/ tree, not nothing), a pytest node id
            (``tests/test_x.py::test_y``), a glob
            (``tests/*.py``), or ``.`` (the whole tree)."""
            if not isinstance(arg, str) or not arg:
                return
            token = arg.split("=", 1)[-1] if arg.startswith("-") \
                and "=" in arg else arg
            token = token.split("::", 1)[0].strip()
            if token in (".", "./"):
                self.protected_files.update(self.files)
                return
            if any(ch in token for ch in "*?["):
                pattern = token[2:] if token.startswith("./") \
                    else token
                for rel in self.files:
                    if fnmatch.fnmatch(rel, pattern) or \
                            fnmatch.fnmatch(
                                rel, pattern.rstrip("/") + "/*"):
                        self.protected_files.add(rel)
                return
            try:
                rel = safe_relpath(token)
            except CodingError:
                return
            if rel in self.files:
                self.protected_files.add(rel)
            prefix = rel.rstrip("/") + "/"
            for candidate in self.files:
                if candidate.startswith(prefix):
                    self.protected_files.add(candidate)

        for label in self.fail_to_pass + self.pass_to_pass:
            for arg in self.commands.argv(label)[1:]:
                protect(arg)
        # Test helpers imported by a check script are not in
        # argv; the task author names them explicitly here
        # (a directory name protects its whole tree too).
        for path in protected_files or []:
            before = set(self.protected_files)
            protect(path)
            if self.protected_files == before:
                self.protected_files.add(safe_relpath(path))
        self.prompt = prompt


def wilson_interval(successes, n, z=1.96):
    # v0.6.7 lane B: successes>n / negative / bool used to crash
    # with a math-domain error or silently produce an interval
    # for a count that cannot exist.
    if not _is_int(successes) or not _is_int(n) \
            or n < 0 or not 0 <= successes <= n:
        raise CodingError(
            "wilson_interval needs ints with 0 <= successes <= n")
    if not _finite_number(z) or z <= 0:
        raise CodingError("wilson_interval z must be finite and > 0")
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _write_files(root, files):
    for rel, content in files.items():
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8", newline="\n")


def _meter(value, kind):
    """Adapter-reported tokens/cost: invalid stays unknown (None),
    never a negative/bool/string total in the report."""
    if value is None:
        return None
    if kind == "tokens":
        return value if _is_int(value) and value >= 0 else None
    return float(value) if _finite_number(value) and value >= 0 \
        else None


def _run_one(task, adapter, timeout):
    """One isolated run. Adapter returns {relpath: new_text} edits
    or {'edits':..., 'tokens':int, 'cost':float}; anything else is
    an apply failure, counted unresolved.

    Grading applies the returned edits to a FRESH copy of the task
    files (v0.6.7 lane B): mutations the adapter made directly in
    its workspace copy -- e.g. rewriting the check script -- never
    reach the grader, exactly as a patch is graded on a clean tree.
    """
    with tempfile.TemporaryDirectory(prefix="mothership-bench-") as tmp:
        root = pathlib.Path(tmp)
        work = root / "adapter"
        grade = root / "grade"
        work.mkdir()
        grade.mkdir()
        _write_files(work, task.files)
        t0 = time.monotonic()
        record = {"task": task.task_id, "applied": False,
                  "resolved": False, "tokens": None, "cost": None}
        try:
            result = adapter({"task_id": task.task_id,
                              "prompt": task.prompt,
                              "files": dict(task.files),
                              "workspace": str(work)})
        except Exception as exc:  # adapter crash = unresolved
            record["error"] = f"{type(exc).__name__}: {exc}"[:300]
            record["seconds"] = round(time.monotonic() - t0, 3)
            return record
        elapsed = time.monotonic() - t0
        if elapsed > timeout:
            # Cannot preempt a hanging in-process adapter (host
            # seam), but a late answer is a timeout, not a resolve.
            record["error"] = (
                f"adapter exceeded timeout {timeout}s "
                f"({elapsed:.3f}s); counted unresolved")
            record["seconds"] = round(elapsed, 3)
            return record
        if isinstance(result, dict) and "edits" in result:
            edits = result["edits"]
            record["tokens"] = _meter(result.get("tokens"), "tokens")
            record["cost"] = _meter(result.get("cost"), "cost")
            if (result.get("tokens") is not None
                    and record["tokens"] is None) or (
                    result.get("cost") is not None
                    and record["cost"] is None):
                record["meter_error"] = (
                    "adapter reported invalid tokens/cost; "
                    "recorded as unknown, not as a number")
        else:
            edits = result
        if not isinstance(edits, dict) or not edits:
            record["error"] = "adapter returned no edits"
            record["seconds"] = round(time.monotonic() - t0, 3)
            return record
        try:
            normalized = {}
            for rel, content in edits.items():
                rel = safe_relpath(rel)
                if rel in normalized:
                    raise CodingError(
                        f"duplicate edit path after normalizing: {rel}")
                if rel in task.protected_files:
                    raise CodingError(
                        f"edit rewrites grading test file {rel}; "
                        "test machinery is not solution surface")
                if not isinstance(content, str):
                    raise CodingError("edit content must be text")
                normalized[rel] = content
            _write_files(grade, task.files)
            _write_files(grade, normalized)
        except (CodingError, OSError) as exc:
            record["error"] = f"apply failed: {exc}"
            record["seconds"] = round(time.monotonic() - t0, 3)
            return record
        record["applied"] = True
        loop = TestLintLoop(grade, task.commands, max_iterations=1,
                            per_run_timeout=timeout)
        outcomes = {}
        for label in task.fail_to_pass + task.pass_to_pass:
            outcomes[label] = loop.run_once(label)["passed"]
        record["fail_to_pass"] = {k: outcomes[k]
                                  for k in task.fail_to_pass}
        record["pass_to_pass"] = {k: outcomes[k]
                                  for k in task.pass_to_pass}
        record["resolved"] = all(outcomes.values())
        record["seconds"] = round(time.monotonic() - t0, 3)
        # Path-bound hash: same bytes in a different file, or a
        # different split of the same concatenation, must differ.
        record["edits_sha256"] = sha256_text(json.dumps(
            sorted(normalized.items()), ensure_ascii=False))
        return record


def run_head_to_head(tasks, adapters, conditions=None, repeats=1,
                     timeout=60):
    """adapters: {name: callable}. conditions: {name: {model,
    temperature, budget}} — differing conditions block winner
    claims. Returns per-harness metrics + honest verdict."""
    if not isinstance(tasks, (list, tuple)) or not tasks \
            or not all(isinstance(x, BenchTask) for x in tasks):
        raise CodingError("benchmark needs BenchTask tasks")
    ids = [x.task_id for x in tasks]
    if len(set(ids)) != len(ids):
        # v0.6.7 lane B: 30 copies of one task used to clear the
        # n>=30 winner bar.  Repetition is `repeats`, labelled.
        raise CodingError(
            "duplicate task ids inflate n; use repeats for "
            "repetition of the same task")
    if not isinstance(adapters, dict) or not adapters or not all(
            isinstance(k, str) and k.strip() and callable(v)
            for k, v in adapters.items()):
        raise CodingError(
            "benchmark needs adapters {name: callable}")
    if not _is_int(repeats) or repeats < 1:
        raise CodingError("repeats must be an int >= 1")
    if not _finite_number(timeout) or timeout <= 0:
        raise CodingError("timeout must be finite and > 0")
    if conditions is not None and not isinstance(conditions, dict):
        raise CodingError("conditions must be a dict or None")
    conditions = conditions or {}
    results = {}
    for name, adapter in adapters.items():
        runs = []
        for task in tasks:
            for _ in range(repeats):
                runs.append(_run_one(task, adapter, timeout))
        n = len(runs)
        resolved = sum(r["resolved"] for r in runs)
        applied = sum(r["applied"] for r in runs)
        results[name] = {
            "runs": runs, "n": n, "resolved": resolved,
            "resolve_rate": resolved / n, "apply_rate": applied / n,
            "wilson95": wilson_interval(resolved, n),
            "median_seconds": statistics.median(
                r["seconds"] for r in runs),
            "tokens_total": (sum(r["tokens"] for r in runs)
                             if all(r["tokens"] is not None
                                    for r in runs) else None),
            "cost_total": (round(sum(r["cost"] for r in runs), 6)
                           if all(r["cost"] is not None
                                  for r in runs) else None),
            "conditions": conditions.get(name)}
    verdict = _verdict(results, len(tasks), repeats)
    return {"results": results, "verdict": verdict,
            "methodology": METHODOLOGY,
            "label": "offline synthetic-task grading; NOT a "
                     "real-world harness ranking"}


def _normalized_conditions(cond):
    """Declared conditions or None.  An empty dict used to count
    as 'identical conditions' and crown a winner (v0.6.7 lane B):
    model, temperature and budget must all be present and sane."""
    if not isinstance(cond, dict):
        return None
    model = cond.get("model")
    temperature = cond.get("temperature")
    budget = cond.get("budget")
    if not isinstance(model, str) or not model.strip():
        return None
    if not _finite_number(temperature):
        return None
    if not _finite_number(budget) or budget <= 0:
        return None
    return (model.strip(), float(temperature), float(budget))


def _verdict(results, n_tasks, repeats):
    names = list(results)
    if len(names) < 2:
        return {"winner": None, "reason": "single harness; no comparison"}
    conds = [_normalized_conditions(results[n]["conditions"])
             for n in names]
    if any(c is None for c in conds) or len(set(conds)) > 1:
        return {"winner": None,
                "reason": "run conditions (model/temperature/budget) "
                          "differ or are undeclared; comparison is "
                          "confounded, no winner claimed"}
    if n_tasks < 30 or repeats < 3:
        return {"winner": None,
                "reason": f"n={n_tasks} tasks x{repeats} repeats is "
                          "below the claim bar (30 tasks, 3 repeats); "
                          "numbers are directional only"}
    ranked = sorted(names, key=lambda n: -results[n]["resolve_rate"])
    best, second = ranked[0], ranked[1]
    if results[best]["wilson95"][0] <= results[second]["wilson95"][1]:
        return {"winner": None,
                "reason": "Wilson 95% intervals overlap; not "
                          "distinguishable yet"}
    return {"winner": best,
            "reason": "intervals separate at n>=30, repeats>=3, "
                      "identical conditions"}
