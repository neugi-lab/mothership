"""Periodic summary, delta-only (Lane J).

A digest that repeats yesterday's numbers trains the human to
skip it. Each section is fingerprinted; a digest contains only
sections whose content changed since the last *acknowledged*
digest, and an all-unchanged digest is honestly empty
(``changed: False``) so the host can stay silent. Schedule is
human-set; the host asks ``due()``, builds with ``build()``,
delivers through its channel, then ``ack()``s (C-14: the delta
is consumed only on ack, so a failed delivery loses nothing).
Caller ``ts`` cannot move the schedule (C-13): a host clock, or
the shared clamp, decides.
"""
from ._common import (JsonStore, PatternError, budget_lock, clean,
                      effective_ts, fingerprint, finite, now,
                      previous_stamp, require_human)


class DigestBuilder:
    label = "delta-only summary; host delivers via its channel"

    def __init__(self, path, clock=None):
        with budget_lock(path):
            self.store = JsonStore(path, "proactive_digest")
        self._clock = clock

    def _at(self, ts):
        previous, wall = previous_stamp(
            self.store.all(), "built_at", "updated_at",
            "acked_at")
        return effective_ts(ts, self._clock, previous, wall)

    def set_schedule(self, interval_seconds, provenance=None,
                     ts=None):
        interval_seconds = finite(interval_seconds,
                                  "interval_seconds", 3600)
        require_human(
            provenance, "proactive", "set the digest schedule",
            target="digest_schedule",
            payload={"action": "set_digest_schedule",
                     "interval_seconds": interval_seconds})
        at, wall_at = self._at(ts)
        item = {"id": "digest_schedule", "kind": "schedule",
                "interval_seconds": interval_seconds,
                "updated_at": at, "wall_at": wall_at}
        return self.store.put(item, "digest_schedule_set", ts=ts)

    def _schedule(self):
        for item in self.store.all():
            if item["id"] == "digest_schedule":
                return item
        return None

    def _last_digest(self):
        # Only acknowledged digests consume the delta (C-14).
        # Legacy digests without a status predate ack and count
        # as acknowledged, so an upgrade does not replay history.
        digests = [i for i in self.store.all()
                   if i.get("kind") == "digest"
                   and i.get("status", "acked") == "acked"]
        return max(digests, key=self._digest_order) \
            if digests else None

    @staticmethod
    def _digest_order(digest):
        # built_at ties break by mint order (id counter), so two
        # digests built in one clock tick still order honestly.
        tail = str(digest.get("id", "")).rsplit("_", 1)[-1]
        return (digest.get("built_at") or 0,
                int(tail) if tail.isdigit() else 0)

    def due(self, ts=None):
        schedule = self._schedule()
        if schedule is None:
            return {"due": False,
                    "reason": "no human-set digest schedule"}
        last = self._last_digest()
        if last is None:
            return {"due": True, "reason": "first digest"}
        at, _wall = self._at(ts)
        if at - last["built_at"] >= schedule["interval_seconds"]:
            return {"due": True, "reason": "interval reached"}
        return {"due": False, "reason": "interval not reached",
                "next_due_at": last["built_at"]
                + schedule["interval_seconds"]}

    def build(self, sections, ts=None):
        """``sections``: {name: JSON-able content}. Returns the
        digest with only changed sections, as *pending*: the
        fingerprints are committed only by ``ack(id)`` after the
        host actually delivered it (C-14)."""
        if not isinstance(sections, dict) or not sections:
            raise PatternError("sections must be a non-empty dict")
        at, wall_at = self._at(ts)
        last = self._last_digest()
        previous = last["fingerprints"] if last else {}
        fingerprints, changed = {}, {}
        for name, content in sections.items():
            name = clean(name, "section name", 120)
            # v0.6.3 P2: {" goals":..,"goals":..} collapsed to one
            # fingerprint slot; the other section silently vanished.
            if name in fingerprints:
                raise PatternError(
                    f"duplicate digest section {name!r} after "
                    "normalisation")
            fingerprints[name] = fingerprint(content)
            if previous.get(name) != fingerprints[name]:
                changed[name] = content
        item = {"id": self.store.next_id("digest"),
                "kind": "digest", "built_at": at,
                "wall_at": wall_at, "status": "pending",
                "fingerprints": fingerprints,
                "changed_sections": sorted(changed)}
        self.store.put(item, "digest_built", ts=ts)
        return {"id": item["id"], "built_at": at,
                "status": "pending",
                "changed": bool(changed), "sections": changed,
                "unchanged_sections": sorted(
                    set(fingerprints) - set(changed)),
                "label": self.label}

    def ack(self, digest_id, ts=None):
        with budget_lock(self.store):
            return self._ack_locked(digest_id, ts=ts)

    def _ack_locked(self, digest_id, ts=None):
        """Commit a delivered digest: only now does its delta
        stop reappearing. Acking twice / unknown ids refuse."""
        item = self.store.get(digest_id)
        if item.get("kind") != "digest" \
                or item.get("status", "acked") != "pending":
            raise PatternError(
                f"{digest_id} is not a pending digest")
        # v0.6.4 lane B: acking a stale pending digest after a
        # newer one was acked regressed the delta baseline.
        last = self._last_digest()
        if last is not None and \
                self._digest_order(item) < self._digest_order(last):
            raise PatternError(
                f"{digest_id} is stale: a newer digest was "
                "already acknowledged")
        at, wall_at = self._at(ts)
        item.update(status="acked", acked_at=at, wall_at=wall_at)
        return self.store.put(item, "digest_acked", ts=ts)

    @staticmethod
    def _one_line(value):
        # Section names/keys/values are host data (goal titles
        # ride along): a newline must not mint a fake heading
        # or list item in the rendered digest (v0.6.4 lane B).
        return " ".join(str(value).split())

    @staticmethod
    def render_markdown(digest):
        """Plain-text rendering for whatever channel the host
        uses. Empty digest renders as an honest one-liner."""
        if not digest["changed"]:
            return "Nothing changed since the last summary."
        lines = ["## Summary (changed sections only)"]
        one = DigestBuilder._one_line
        for name in sorted(digest["sections"]):
            lines.append(f"\n### {one(name)}")
            content = digest["sections"][name]
            if isinstance(content, dict):
                for key in sorted(content, key=str):
                    lines.append(
                        f"- {one(key)}: {one(content[key])}")
            elif isinstance(content, list):
                for entry in content:
                    lines.append(f"- {one(entry)}")
            else:
                lines.append(one(content))
        return "\n".join(lines)

    def verify_audit(self):
        return self.store.verify_audit()
