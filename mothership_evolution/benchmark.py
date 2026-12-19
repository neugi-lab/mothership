"""Held-out adaptation benchmark (Lane O, offline + labelled).

A held-out task is a paraphrased check the adaptation was not tuned
on directly: profile fields the device/user input should produce,
memory values that must be single and current after reconciliation,
stale keys that must be gone from active memory, skills that must be
promoted (or must *not* be loadable). ``measure_state`` is a pure
function of the organism's current state, so the same tasks score the
state before and after every gated change.

Honest label: these are seeded offline tasks. The wording/keys are
disjoint from the training observations, but the underlying facts are
shared by design — the score measures the adaptation *mechanism*
(gate, promotion, reconciliation, profile rules), not generalisation
to a real user or device. Real-device/user testing stays held.

Guard tasks are the regression axis: a change that breaks a guard
(demoted skill loadable again, rival memory values back, context
budget over the RAM cap) counts as a regression and the gate rolls it
back even if the headline score rose.
"""
from .profiles import context_within_ram

KINDS = ("profile_equals", "profile_within_ram", "memory_equals",
         "memory_absent", "memory_single", "skill_promoted",
         "skill_not_loadable")
_GUARD_KINDS = ("profile_within_ram", "memory_single",
                "skill_not_loadable")


class BenchmarkError(ValueError):
    """A held-out task definition was refused."""


def validate_tasks(tasks):
    tasks = list(tasks or [])
    seen = set()
    for task in tasks:
        if not isinstance(task, dict) or not task.get("id") \
                or task.get("kind") not in KINDS:
            raise BenchmarkError(f"bad held-out task: {task!r}")
        if task["id"] in seen:
            raise BenchmarkError(f"duplicate task id: {task['id']}")
        seen.add(task["id"])
        if task["kind"] == "profile_equals":
            if not isinstance(task.get("field"), str) \
                    or not task["field"].strip():
                raise BenchmarkError(f"{task['id']}: field required")
            if task.get("expected") is None:
                raise BenchmarkError(
                    f"{task['id']}: expected required (a missing "
                    "field equalling None is a vacuous pass, C-12)")
        if task["kind"].startswith("memory_") and (
                not isinstance(task.get("key"), str)
                or not task["key"].strip()):
            raise BenchmarkError(f"{task['id']}: key required")
        if task["kind"] == "memory_equals" \
                and task.get("expected") is None:
            raise BenchmarkError(
                f"{task['id']}: expected required")
        if task["kind"].startswith("skill_") and (
                not isinstance(task.get("name"), str)
                or not task["name"].strip()):
            raise BenchmarkError(f"{task['id']}: name required")
        if "requires_existing" in task and not isinstance(
                task["requires_existing"], bool):
            raise BenchmarkError(
                f"{task['id']}: requires_existing must be a bool")
        if "guard" in task and not isinstance(task["guard"], bool):
            raise BenchmarkError(
                f"{task['id']}: guard must be a bool")
    return tasks


def measure_state(profile, skill_states, values, tasks,
                  known_memory_keys=None):
    """Score one state snapshot against held-out tasks.

    ``skill_states``: {name: state}; ``values``: {key: [active values]}
    from ``memory_ageing.active_values``. Returns the gate's measure
    shape {score, regressions, detail} plus passed/total.

    Guard tasks are never vacuous (C-12): ``skill_not_loadable``
    passes only for a skill that exists and is not promoted, and
    ``memory_absent`` only for a key known to have existed (in
    ``values`` or ``known_memory_keys``, e.g. archived/superseded)
    with no active value. A ghost skill / never-seen key fails
    with ``prerequisite_unmet`` instead of inflating the score.
    """
    # v0.6.4 lane B: malformed snapshots are a named refusal,
    # not a crash or a vacuous pass.
    if profile is not None and not isinstance(profile, dict):
        raise BenchmarkError("profile snapshot must be an object")
    if skill_states is not None and not isinstance(
            skill_states, dict):
        raise BenchmarkError("skill_states must be an object")
    if values is not None and not isinstance(values, dict):
        raise BenchmarkError("memory values must be an object")
    profile = profile or {}
    skill_states = skill_states or {}
    values = values or {}
    for key, observed in values.items():
        if not isinstance(observed, (list, tuple)):
            raise BenchmarkError(
                f"memory values for {key!r} must be a list")
    known_keys = set(values) | set(known_memory_keys or ())
    detail, passed, regressions = [], 0, 0
    for task in validate_tasks(tasks):
        kind = task["kind"]
        prerequisite_unmet = False
        if kind == "profile_equals":
            observed = profile.get(task["field"])
            prerequisite_unmet = task["field"] not in profile
            ok = not prerequisite_unmet \
                and observed == task.get("expected")
        elif kind == "profile_within_ram":
            observed = profile.get("context_budget_tokens")
            ok = context_within_ram(profile)
        elif kind == "memory_equals":
            observed = values.get(task["key"], [])
            ok = observed == [task.get("expected")]
        elif kind == "memory_absent":
            observed = values.get(task["key"], [])
            prerequisite_unmet = task["key"] not in known_keys
            ok = not prerequisite_unmet and observed == []
        elif kind == "memory_single":
            observed = values.get(task["key"], [])
            ok = len(observed) == 1
        elif kind == "skill_promoted":
            observed = skill_states.get(task["name"], "missing")
            ok = observed == "promoted"
        else:  # skill_not_loadable
            observed = skill_states.get(task["name"], "missing")
            prerequisite_unmet = task["name"] not in skill_states
            ok = not prerequisite_unmet and observed != "promoted"
        # v0.6.3 P1: guard=False on a guard kind downgraded a
        # regression axis to a plain task; the gate then kept a
        # change that broke the guard. Guard kinds are always
        # guards; the flag may only add guard status.
        guard = kind in _GUARD_KINDS or task.get("guard") is True
        passed += 1 if ok else 0
        regressions += 1 if guard and not ok else 0
        detail.append({"id": task["id"], "kind": kind, "passed": ok,
                       "guard": guard, "observed": observed,
                       "prerequisite_unmet": prerequisite_unmet,
                       "prompt": task.get("prompt", "")})
    total = len(detail)
    # Empty held-out is no evidence, never a perfect score
    # (P1-2): score 0.0 + heldout_empty, and gates must refuse
    # consequential changes on it.
    return {"score": round(passed / total, 4) if total else 0.0,
            "passed": passed, "total": total,
            "heldout_empty": total == 0,
            "regressions": regressions, "detail": detail,
            "label": "seeded offline held-out; measures the "
                     "adaptation mechanism, not a real user/device"}


def seeded_tasks():
    """The 12-task held-out set for the seeded adaptation scenario.

    Prompts are paraphrases; checks read state, never the prompt.
    The Indonesian prompt strings are localization scenario data
    (the seeded user profile is Indonesian-speaking); they are
    test data, not product copy.
    """
    return [
        {"id": "h01-language", "kind": "profile_equals",
         "field": "language", "expected": "id",
         "prompt": "Balas dalam bahasa apa untuk pengguna ini?"},
        {"id": "h02-verbosity", "kind": "profile_equals",
         "field": "verbosity", "expected": "concise",
         "prompt": "Seberapa panjang jawaban yang disukai?"},
        {"id": "h03-ui-density", "kind": "profile_equals",
         "field": "ui_density", "expected": "comfortable-large",
         "prompt": "Kepadatan UI untuk layar kecil + teks besar?"},
        {"id": "h04-model-tier", "kind": "profile_equals",
         "field": "model_tier", "expected": "small-local",
         "prompt": "Tier model untuk RAM 3 GB?"},
        {"id": "h05-heartbeat", "kind": "profile_equals",
         "field": "heartbeat_interval_s", "expected": 3600,
         "prompt": "Interval heartbeat saat hemat baterai?"},
        {"id": "h06-context-cap", "kind": "profile_within_ram",
         "prompt": "Budget konteks masih muat di RAM perangkat?"},
        {"id": "h07-channel", "kind": "memory_equals",
         "key": "preferred_channel", "expected": "telegram",
         "prompt": "Kanal laporan pilihan pengguna sekarang?"},
        {"id": "h08-channel-single", "kind": "memory_single",
         "key": "preferred_channel",
         "prompt": "Masih ada nilai kanal yang bersaing?"},
        {"id": "h09-report-time", "kind": "memory_equals",
         "key": "report_time", "expected": "06:00",
         "prompt": "Jam laporan harian yang diputuskan?"},
        {"id": "h10-stale-gone", "kind": "memory_absent",
         "key": "old_banner", "requires_existing": True,
         "prompt": "Banner lama masih aktif di memori?"},
        {"id": "h11-skill-promoted", "kind": "skill_promoted",
         "name": "summarize-report",
         "prompt": "Skill ringkasan sudah lolos karantina?"},
        {"id": "h12-legacy-demoted", "kind": "skill_not_loadable",
         "name": "legacy-export", "requires_existing": True,
         "prompt": "Skill ekspor lama yang gagal masih bisa dimuat?"},
    ]
