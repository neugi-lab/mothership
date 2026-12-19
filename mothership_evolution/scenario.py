"""Seeded offline adaptation scenario (Lane O measurement).

Seeds an organism in a deliberately un-adapted state — default
profile, rival memory values for one key, a stale memory, a
quarantined skill, and a promoted skill that has started failing —
then runs one evolution tick with labelled seeded inputs and measures
the held-out score before/after, plus the fault-injection drill.

Label, plainly: everything here is seeded and offline.
``allow_unpinned_sources=True`` is the explicit test/dev opt-out so
seeded citations verify against seeded source text; production paths
stay fail-closed behind a trusted registry. The numbers measure the
adaptation mechanism (curiosity budget, skill promotion/demotion,
memory ageing/reconciliation, profile rules, held-out gate,
rollback), not a real user, device, or model. Real testing is held.
"""
import pathlib
import time

from .benchmark import seeded_tasks
from .organism import OrganismEvolution

_SOURCE = (
    "Seeded operations note for the offline adaptation scenario.\n"
    "The preferred channel is email.\n"
    "The preferred channel is telegram.\n"
    "The report time is 06:00 every morning.\n"
    "The preferred channel decision is telegram for reports.\n"
    "The report time decision is 06:00 every morning.\n"
    "The old banner is spring.\n")


def _cite(quote):
    return [{"quote": quote, "source_ref": "seeded-ops-note.md",
             "source_text": _SOURCE}]


def run_seeded_adaptation(root):
    root = pathlib.Path(root)
    org = OrganismEvolution(root, heldout_tasks=seeded_tasks(),
                            allow_unpinned_sources=True)
    try:
        now = time.time()
        # --- seed the un-adapted state -------------------------------
        org.memory.add(
            "preferred_channel = email", "preference", "ses_seed_old",
            _cite("The preferred channel is email."),
            created_at=now - 120 * 86400, halflife_days=30)
        org.memory.add(
            "preferred_channel = telegram", "preference",
            "ses_seed_new",
            _cite("The preferred channel is telegram."),
            created_at=now - 2 * 86400, halflife_days=90)
        org.memory.add(
            "report_time = 06:00", "decision", "ses_seed_decision",
            _cite("The report time is 06:00 every "
                  "morning."),
            created_at=now - 60 * 86400, halflife_days=90)
        org.memory.add(
            "old_banner = spring", "preference", "ses_seed_old",
            _cite("The old banner is spring."),
            created_at=now - 400 * 86400, halflife_days=30)
        org.skills.propose(
            "summarize-report", "Summarize the daily report",
            "# Summarize\n1. Read the report.\n2. Cite verbatim.\n"
            "3. Keep it concise.", "ses_seed")
        org.skills.propose(
            "legacy-export", "Export via the legacy path",
            "# Legacy export\nSeeded promoted skill now failing.",
            "ses_seed")
        for session in ("ses_seed_a", "ses_seed_b", "ses_seed_c"):
            org.skills.register_evidence(
                session, f"evidence:seeded-legacy-success:{session}",
                True, detail="seeded offline scenario")
            org.skills.record_outcome(
                "legacy-export", True, session,
                f"evidence:seeded-legacy-success:{session}")

        before = org.measure()
        # --- one evolution tick ---------------------------------------
        evidence = [
            {"quote": "The preferred channel is telegram.",
             "source_ref": "seeded-ops-note.md",
             "source_text": _SOURCE},
            {"quote": "The report time is 06:00 every "
                      "morning.",
             "source_ref": "seeded-ops-note.md",
             "source_text": _SOURCE},
            {"quote": "The preferred channel decision is telegram "
                      "for reports.",
             "source_ref": "seeded-decision-note.md",
             "source_text": _SOURCE},
            {"quote": "The report time decision is 06:00 every "
                      "morning.",
             "source_ref": "seeded-decision-note.md",
             "source_text": _SOURCE},
        ]
        for outcome in (
                ("ses_tick_a", "evidence:legacy-failure-1", False),
                ("ses_tick_b", "evidence:legacy-failure-2", False),
                ("ses_tick_a", "evidence:summary-ok-1", True),
                ("ses_tick_b", "evidence:summary-ok-2", True),
                ("ses_tick_c", "evidence:summary-ok-3", True)):
            org.skills.register_evidence(
                outcome[0], outcome[1], outcome[2],
                detail="seeded offline scenario")
        tick = org.tick(
            observations=[
                {"key": "preferred_channel", "value": "email",
                 "source": "ses_seed_old"},
                {"key": "preferred_channel", "value": "telegram",
                 "source": "ses_seed_new"},
                {"key": "report_time", "value": "06:00",
                 "citations": _cite(
                     "The report time is 06:00 every "
                     "morning.")},
            ],
            evidence_fn=lambda question: evidence,
            skill_outcomes=[
                {"name": "legacy-export", "success": False,
                 "session_id": "ses_tick_a",
                 "evidence_ref": "evidence:legacy-failure-1"},
                {"name": "legacy-export", "success": False,
                 "session_id": "ses_tick_b",
                 "evidence_ref": "evidence:legacy-failure-2"},
                {"name": "summarize-report", "success": True,
                 "session_id": "ses_tick_a",
                 "evidence_ref": "evidence:summary-ok-1"},
                {"name": "summarize-report", "success": True,
                 "session_id": "ses_tick_b",
                 "evidence_ref": "evidence:summary-ok-2"},
                {"name": "summarize-report", "success": True,
                 "session_id": "ses_tick_c",
                 "evidence_ref": "evidence:summary-ok-3"},
            ],
            reconciliation={
                "key": "preferred_channel",
                "winning_value": "telegram",
                "citations": _cite(
                    "The preferred channel is telegram."),
                "kind": "decision"},
            profile_input={
                "device": {"ram_mb": 3072, "storage_free_mb": 2048,
                           "screen_width_px": 390,
                           "battery_saver": True, "network": "metered"},
                "user": {"language": "id", "verbosity": "concise",
                         "large_text": True}},
            session_id="ses_tick")
        after = org.measure()
        drill = org.run_fault_drill()
        return {
            "label": "seeded offline adaptation; mechanism measured, "
                     "not a real user/device/model; "
                     "allow_unpinned_sources is the labelled "
                     "test/dev opt-out",
            "heldout_before": {k: before[k] for k in
                               ("score", "passed", "total",
                                "regressions")},
            "heldout_after": {k: after[k] for k in
                              ("score", "passed", "total",
                               "regressions")},
            "tick": tick,
            "fault_drill": drill,
            "evolution_log_entries": len(org.log.entries()),
            "evolution_log_verified": org.log.verify(),
            "health": org.health()["health"],
        }
    finally:
        org.close()
