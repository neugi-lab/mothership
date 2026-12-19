"""Personal OS command center: one honest briefing, no invention.

Connectors are the host's seam: calendar/mail/tasks/goals snapshots
arrive from gated connectors, this module deduplicates them by
fingerprint (an unchanged snapshot produces no new briefing),
warns when a source is stale, and ranks what is actually there.
It never invents a meeting, a deadline or a priority the snapshot
did not carry; the focus pick is a labelled deterministic
heuristic, not a model claim.
"""
from ._common import (JsonStore, PatternError, SEAM_LABEL, clean,
                      fingerprint, now)

__all__ = ["CommandCenter", "SOURCE_KINDS"]

SOURCE_KINDS = ("calendar", "mail", "tasks", "goals", "notes")
_DAY = 86400.0


class CommandCenter:
    def __init__(self, path, stale_after_s=_DAY):
        self.store = JsonStore(path, "domain-personal-os")
        self.stale_after_s = float(stale_after_s)

    def register_source(self, kind, label, ts=None):
        if kind not in SOURCE_KINDS:
            raise PatternError(f"kind must be one of {SOURCE_KINDS}")
        item = {"id": self.store.next_id("source"),
                "status": "registered", "kind": kind,
                "label": clean(label, "label", 200),
                "connector": SEAM_LABEL, "snapshot": None,
                "snapshot_fingerprint": None, "snapshot_at": None,
                "created_at": now(ts)}
        return self.store.put(item, "personal.source", ts=ts)

    def ingest_snapshot(self, source_id, items, ts=None):
        source = self.store.get(source_id)
        if not isinstance(items, list):
            raise PatternError("snapshot items must be a list")
        clean_items = []
        for entry in items:
            if not isinstance(entry, dict):
                raise PatternError("snapshot item must be an object")
            due = entry.get("due_at")
            if due is not None and (isinstance(due, bool)
                                    or not isinstance(
                                        due, (int, float))):
                raise PatternError("due_at must be epoch seconds")
            priority = entry.get("priority", 0)
            if isinstance(priority, bool) or not isinstance(
                    priority, (int, float)) \
                    or not 0 <= priority <= 5:
                raise PatternError("priority must be 0..5")
            clean_items.append({
                "title": clean(entry.get("title", ""), "title", 500),
                "due_at": float(due) if due is not None else None,
                "priority": float(priority),
                "source_kind": source["kind"],
                "source_label": source["label"]})
        digest = fingerprint(clean_items)
        changed = digest != source["snapshot_fingerprint"]
        source["snapshot"] = clean_items
        source["snapshot_fingerprint"] = digest
        source["snapshot_at"] = now(ts)
        source["status"] = "synced"
        self.store.put(source, "personal.snapshot", ts=ts)
        return {"source": source_id, "items": len(clean_items),
                "changed": changed,
                "delta": "new snapshot" if changed
                else "unchanged — no new briefing items"}

    def briefing(self, ts=None):
        moment = now(ts)
        overdue, today, upcoming, stale = [], [], [], []
        for source in self.store.data["items"].values():
            if source.get("snapshot") is None:
                stale.append({"label": source["label"],
                              "reason": "never synced"})
                continue
            if moment - source["snapshot_at"] > self.stale_after_s:
                stale.append({"label": source["label"],
                              "reason": "snapshot is stale",
                              "age_s": round(
                                  moment - source["snapshot_at"])})
            for entry in source["snapshot"]:
                if entry["due_at"] is None:
                    upcoming.append(entry)
                elif entry["due_at"] < moment:
                    overdue.append(entry)
                elif entry["due_at"] < moment + _DAY:
                    today.append(entry)
                else:
                    upcoming.append(entry)
        rank = lambda e: (-e["priority"], e["due_at"] or 9e18)
        for bucket in (overdue, today, upcoming):
            bucket.sort(key=rank)
        focus = (overdue + today + upcoming)[:1]
        return {"generated_at": moment,
                "counts": {"overdue": len(overdue),
                           "today": len(today),
                           "upcoming": len(upcoming)},
                "overdue": overdue, "today": today,
                "upcoming": upcoming, "stale_sources": stale,
                "focus": focus[0] if focus else None,
                "focus_rule": "deterministic heuristic: overdue "
                              "first, then priority, then due time",
                "connectors": SEAM_LABEL,
                "rule": "briefing carries snapshot items only; "
                        "nothing is invented"}

    def verify_audit(self):
        return self.store.audit.verify()
