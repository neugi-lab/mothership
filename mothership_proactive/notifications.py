"""Valuable notifications, anti-spam by construction (Lane J).

A proactive agent that nags trains the human to ignore it, so a
notification must earn its interruption. Every candidate passes,
in order:

1. value floor — below ``min_value`` it is suppressed, not sent;
2. dedup — the same fingerprint inside ``dedup_window_seconds``
   is suppressed (a repeated delta is one message, not ten);
3. quiet hours — inside the human's quiet window (local offset
   supplied by the host) non-urgent items are deferred to a
   digest queue instead of interrupting; urgent items may pass
   quiet hours but never dedup or the budget;
4. budget — at most ``budget_per_window`` interruptions per
   rolling window; overflow is deferred, never dropped silently.

Decisions are persisted (sealed JsonStore) so a restart cannot
reset the dedup memory or the budget. This module decides; the
host delivers through its own channel seam and calls
``mark_delivered`` / ``drain_deferred``.
"""
import datetime
import unicodedata

from mothership_trust.authority import is_human

from ._common import (JsonStore, PatternError, budget_lock,
                      clamp_ts, clean, finite, fingerprint, now,
                      require_human)

PRIORITIES = ("low", "normal", "urgent")


class NotificationGate:
    label = "decision layer only — host delivers via its channel"

    def __init__(self, path):
        with budget_lock(path):
            self.store = JsonStore(path, "proactive_notification")

    # -- policy (human only) ------------------------------------------
    def set_policy(self, min_value=0.3, dedup_window_seconds=3600,
                   budget_per_window=6, budget_window_seconds=86400,
                   quiet_start=None, quiet_end=None,
                   utc_offset_minutes=0, urgent_sources=None,
                   provenance=None, ts=None):
        min_value = finite(min_value, "min_value", 0.0, 1.0)
        dedup_window_seconds = finite(
            dedup_window_seconds, "dedup_window_seconds", 0)
        budget_window_seconds = finite(
            budget_window_seconds, "budget_window_seconds", 60)
        if isinstance(budget_per_window, bool) \
                or not isinstance(budget_per_window, int) \
                or budget_per_window < 1:
            raise PatternError("budget_per_window must be an int >= 1")
        for field, value in (("quiet_start", quiet_start),
                             ("quiet_end", quiet_end)):
            if value is not None:
                parts = str(value).split(":")
                if len(parts) != 2 or not all(
                        p.isdigit() for p in parts) or not (
                        0 <= int(parts[0]) < 24
                        and 0 <= int(parts[1]) < 60):
                    raise PatternError(f"{field} must be 'HH:MM'")
        if bool(quiet_start) != bool(quiet_end):
            raise PatternError(
                "quiet_start and quiet_end come as a pair")
        if isinstance(utc_offset_minutes, bool) \
                or not isinstance(utc_offset_minutes, int) \
                or not -720 <= utc_offset_minutes <= 840:
            raise PatternError(
                "utc_offset_minutes must be an int in [-720, 840]")
        if urgent_sources is None:
            urgent_sources = []
        if not isinstance(urgent_sources, (list, tuple)) or \
                not all(isinstance(x, str) and x.strip()
                        for x in urgent_sources):
            raise PatternError(
                "urgent_sources must be a list of source names")
        policy_fields = {
            "urgent_sources": sorted(
                {x.strip() for x in urgent_sources}),
            "min_value": min_value,
            "dedup_window_seconds": dedup_window_seconds,
            "budget_per_window": budget_per_window,
            "budget_window_seconds": budget_window_seconds,
            "quiet_start": quiet_start, "quiet_end": quiet_end,
            "utc_offset_minutes": utc_offset_minutes}
        require_human(
            provenance, "proactive",
            "change the notification policy",
            target="notification_policy",
            payload={"action": "set_notification_policy",
                     **policy_fields})
        item = {"id": "notification_policy", "kind": "policy",
                **policy_fields, "updated_at": now(ts)}
        return self.store.put(item, "notification_policy_set", ts=ts)

    def policy(self):
        for item in self.store.all():
            if item["id"] == "notification_policy":
                return item
        return {"id": "notification_policy", "kind": "policy",
                "min_value": 0.3, "dedup_window_seconds": 3600,
                "budget_per_window": 6,
                "budget_window_seconds": 86400,
                "quiet_start": None, "quiet_end": None,
                "utc_offset_minutes": 0, "urgent_sources": []}

    # -- the decision ---------------------------------------------------
    def _in_quiet_hours(self, policy, at):
        if not policy.get("quiet_start"):
            return False
        local = datetime.datetime.fromtimestamp(
            at + policy["utc_offset_minutes"] * 60,
            tz=datetime.timezone.utc)
        minute = local.hour * 60 + local.minute

        def parse(text):
            hh, mm = (int(p) for p in text.split(":"))
            return hh * 60 + mm
        start, end = parse(policy["quiet_start"]), \
            parse(policy["quiet_end"])
        if start == end:
            return False
        if start < end:
            return start <= minute < end
        return minute >= start or minute < end  # wraps midnight

    def _clamped_at(self, ts, items):
        previous = None
        previous_wall = None
        for item in items:
            stamp = max(item.get("created_at") or 0,
                        item.get("released_at") or 0)
            if previous is None or stamp >= previous:
                previous = stamp
                previous_wall = item.get("wall_at")
        return clamp_ts(now(ts), previous, previous_wall)

    def consider(self, *args, **kwargs):
        # v0.6.3 P1: dedup/budget check-then-record under the
        # cross-instance budget lock; parallel gates each spent a
        # budget of 1 (same class as the v0.6.2 scheduler race).
        with budget_lock(self.store):
            return self._consider_locked(*args, **kwargs)

    def _consider_locked(self, title, body, value=0.5,
                         priority="normal", dedup_key=None,
                         source="proactive", ts=None,
                         provenance=None):
        """Decide one candidate. Returns the persisted record with
        ``decision`` in deliver|defer|suppress and the reason."""
        title = clean(title, "title", 300)
        body = clean(body, "body", 4000)
        source = clean(source, "source", 120)
        value = finite(value, "value", 0.0, 1.0)
        if priority not in PRIORITIES:
            raise PatternError(f"priority must be one of {PRIORITIES}")
        policy = self.policy()
        # Dedup fingerprint from the key alone (P1-6): varying
        # the body by one character must not evade dedup.
        # v0.6.7 lane B: the old map ran before .lower(), so a
        # Cyrillic CAPITAL look-alike, a zero-width space, or a
        # fullwidth letter each minted a fresh fingerprint and
        # re-interrupted.  NFKC + casefold first, drop format
        # chars (category Cf) and accents, then map confusables.
        _raw_key = str(dedup_key or title)
        _conf = {"а": "a", "е": "e", "о": "o", "р": "p",
                 "с": "c", "х": "x", "у": "y", "і": "i",
                 "ј": "j", "ѕ": "s", "к": "k", "м": "m",
                 "н": "h", "т": "t", "в": "b", "α": "a",
                 "ο": "o", "ρ": "p", "τ": "t", "ν": "v"}
        _folded = unicodedata.normalize(
            "NFKC", _raw_key).casefold()
        _folded = "".join(
            c for c in unicodedata.normalize("NFKD", _folded)
            if not unicodedata.combining(c)
            and unicodedata.category(c) != "Cf")
        _norm_key = " ".join(
            "".join(_conf.get(c, c) for c in _folded).split())
        fp = fingerprint({"key": _norm_key})
        items = [i for i in self.store.all()
                 if i.get("kind") == "notification"]
        at, wall_at = self._clamped_at(ts, items)
        # Urgent is an authority, not a label (P1-6): only a
        # human-registered source or a human stamp may claim it;
        # otherwise it is downgraded to normal, visibly.
        requested_priority = priority
        if priority == "urgent" and source not in \
                (policy.get("urgent_sources") or []) and not \
                is_human(provenance, "proactive", consume=False,
                         target=f"notification:{source}",
                         payload={
                             "action": "claim_urgent_notification",
                             "source": source,
                             "dedup_fingerprint": fp}):
            priority = "normal"
        decision, reason = "deliver", "passed value/dedup/quiet/budget"
        if value < policy["min_value"] and priority != "urgent":
            decision, reason = "suppress", \
                f"value {value} below floor {policy['min_value']}"
        elif any(i["fingerprint"] == fp
                 and i["decision"] in ("deliver", "defer")
                 and at - i["created_at"]
                 < policy["dedup_window_seconds"] for i in items):
            decision, reason = "suppress", \
                "duplicate fingerprint inside dedup window"
        elif priority != "urgent" and self._in_quiet_hours(policy, at):
            decision, reason = "defer", "quiet hours"
        else:
            window_start = at - policy["budget_window_seconds"]
            spent = sum(1 for i in items
                        if i["decision"] == "deliver"
                        and max(i["created_at"],
                                i.get("released_at") or 0)
                        >= window_start)
            if spent >= policy["budget_per_window"]:
                decision, reason = "defer", \
                    f"budget {policy['budget_per_window']} per " \
                    f"{policy['budget_window_seconds']}s exhausted"
        item = {"id": self.store.next_id("ntf"),
                "kind": "notification", "title": title, "body": body,
                "value": value, "priority": priority,
                "requested_priority": requested_priority,
                "source": source, "fingerprint": fp,
                "wall_at": wall_at,
                "decision": decision, "reason": reason,
                "status": "pending" if decision != "suppress"
                else "suppressed",
                "created_at": at}
        return self.store.put(item, f"notification_{decision}", ts=ts)

    def mark_delivered(self, notification_id, ts=None):
        with budget_lock(self.store):
            return self._mark_delivered_locked(notification_id,
                                               ts=ts)

    def _mark_delivered_locked(self, notification_id, ts=None):
        item = self.store.get(notification_id)
        if item.get("kind") != "notification" \
                or item["decision"] != "deliver" \
                or item["status"] != "pending":
            raise PatternError(
                f"{notification_id} is not a pending delivery")
        item.update(status="delivered", delivered_at=now(ts))
        return self.store.put(item, "notification_delivered", ts=ts)

    def drain_deferred(self, ts=None, limit=20):
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit < 0:
            raise PatternError("limit must be an int >= 0")
        with budget_lock(self.store):
            return self._drain_deferred_locked(ts=ts, limit=limit)

    def _drain_deferred_locked(self, ts=None, limit=20):
        """Release deferred items (quiet hours over / new budget
        window) oldest first, still respecting the budget. Items
        that still cannot go stay deferred — visible, not lost."""
        policy = self.policy()
        items = [i for i in self.store.all()
                 if i.get("kind") == "notification"]
        at, _wall = self._clamped_at(ts, items)
        # Urgent may pass quiet hours on drain too (C-15), not
        # only at consider time; the budget below still binds.
        quiet = self._in_quiet_hours(policy, at)
        window_start = at - policy["budget_window_seconds"]
        spent = sum(1 for i in items if i["decision"] == "deliver"
                    and max(i["created_at"],
                            i.get("released_at") or 0) >= window_start)
        released = []
        deferred = sorted(
            (i for i in items if i["decision"] == "defer"
             and i["status"] == "pending"
             and (not quiet or i.get("priority") == "urgent")
             # A policy raised after deferral binds the release
             # too (v0.6.7 lane B): below-floor stays deferred,
             # visible in pending(), never silently sent.
             and (i.get("priority") == "urgent"
                  or i.get("value", 0) >= policy["min_value"])),
            key=lambda i: i["created_at"])
        for item in deferred:
            if len(released) >= limit or \
                    spent >= policy["budget_per_window"]:
                break
            item.update(decision="deliver",
                        reason="released from deferred queue",
                        released_at=at)
            released.append(self.store.put(
                item, "notification_released", ts=ts))
            spent += 1
        return released

    def pending(self):
        return [i for i in self.store.all()
                if i.get("kind") == "notification"
                and i["status"] == "pending"]

    def stats(self, ts=None):
        at = now(ts)
        items = [i for i in self.store.all()
                 if i.get("kind") == "notification"]
        return {
            "deliver_pending": sum(
                1 for i in items if i["decision"] == "deliver"
                and i["status"] == "pending"),
            "deferred": sum(1 for i in items
                            if i["decision"] == "defer"
                            and i["status"] == "pending"),
            "suppressed": sum(1 for i in items
                              if i["decision"] == "suppress"),
            "delivered": sum(1 for i in items
                             if i["status"] == "delivered"),
            "in_quiet_hours": self._in_quiet_hours(self.policy(), at),
        }

    def verify_audit(self):
        return self.store.verify_audit()
