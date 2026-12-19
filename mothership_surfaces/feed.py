"""Personal scheduled feed (personal-agent pattern: Feed tab).

One always-on feed prompt the human controls, a schedule that says
when a new edition is due, and editorial units that enter only
proof-carrying (verified verbatim citations). This module is the
store + schedule decision layer: it never generates content, never
fetches the web, and starts no daemon. A host generator (seam)
asks ``due()``, produces units elsewhere, and publishes them here;
units without proof are refused, so the feed cannot launder an
uncited claim into a personal newspaper.

v0.5.8 Lane A: publishing requires an authenticated generator
stamp (scope ``feed_publish``, bound to title/body/topics/status),
a configured prompt, on-topic units, and citations that actually
support the title+body (significant-token overlap, numbers and
negation bound — labelled support, not entailment). An edition is
marked only when one was due, so an extra unit cannot suppress
the next scheduled edition. Reads are human-authenticated;
publishing is capped and rate-limited.
"""
import datetime

from ._common import (HostClock, JsonStore, PatternError, check_human,
                      clean, ensure_capacity, ensure_rate,
                      finite_positive, new_id, require_citation_support,
                      require_human, sha256_text, store_transaction,
                      tokens, txn_items, txn_put, verify_citations)

MAX_UNITS = 500
PUBLISH_RATE = 20          # per hour
MAX_TOPICS = 20


def _clean_topics(topics):
    if topics is None:
        return []
    if not isinstance(topics, (list, tuple)):
        raise PatternError("topics must be a list")
    if len(topics) > MAX_TOPICS:
        raise PatternError(f"at most {MAX_TOPICS} topics")
    return [clean(t, "topic", 80) for t in topics]


class FeedStore(HostClock):
    def __init__(self, path, trusted_registry=None,
                 allow_unpinned_sources=False, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "feed_v057")
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources

    # -- the one prompt + schedule (human only) -----------------------
    def set_prompt(self, prompt, topics=None, interval_seconds=None,
                   daily_utc=None, provenance=None, ts=None):
        prompt = clean(prompt, "feed prompt")
        if bool(interval_seconds) == bool(daily_utc):
            raise PatternError(
                "give exactly one of interval_seconds / daily_utc")
        if interval_seconds is not None:
            interval_seconds = finite_positive(
                interval_seconds, "interval_seconds")
            if interval_seconds < 3600:
                raise PatternError(
                    "feed interval must be at least 3600 seconds "
                    "(a personal newspaper, not a firehose)")
        if daily_utc is not None:
            if not isinstance(daily_utc, str):
                raise PatternError("daily_utc must be 'HH:MM'")
            parts = daily_utc.split(":")
            if len(parts) != 2 or not all(p.isdigit() for p in parts) \
                    or not (0 <= int(parts[0]) < 24
                            and 0 <= int(parts[1]) < 60):
                raise PatternError("daily_utc must be 'HH:MM'")
            daily_utc = f"{int(parts[0]):02d}:{int(parts[1]):02d}"
        topics = _clean_topics(topics)
        audit_ts = self._audit_ts(ts)
        payload = {"action": "set_prompt",
                   "prompt_sha256": sha256_text(prompt),
                   "topics": topics,
                   "interval_seconds": interval_seconds,
                   "daily_utc": daily_utc}
        check_human(provenance, "feed", "change the feed prompt",
                    payload=payload)

        def txn(store):
            existing = next((i for i in txn_items(store)
                             if i["id"] == "feed_config"), None)
            require_human(provenance, "feed",
                          "change the feed prompt", payload=payload)
            item = {"id": "feed_config", "kind": "config",
                    "prompt": prompt, "topics": topics,
                    "interval_seconds": interval_seconds,
                    "daily_utc": daily_utc, "status": "active",
                    "updated_at": self._now(),
                    # A prompt change does not reset the edition
                    # clock; only a due edition marks it.
                    "last_edition_at": (existing or {}).get(
                        "last_edition_at")}
            return txn_put(store, item, "feed_prompt_set",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def _config_item(self, items=None):
        for item in (items if items is not None
                     else self.store.all()):
            if item["id"] == "feed_config":
                return item
        return None

    def config(self, provenance=None):
        require_human(provenance, "feed", "read the feed prompt",
                      payload={"action": "config"})
        return self._config_item()

    def _due_at(self, cfg, at):
        if cfg is None:
            return {"due": False, "reason": "no feed prompt set yet"}
        last = cfg.get("last_edition_at")
        if last is None:
            return {"due": True, "reason": "first edition"}
        if cfg.get("interval_seconds"):
            return {"due": at - last >= cfg["interval_seconds"],
                    "reason": "interval schedule",
                    "next_due_at": last + cfg["interval_seconds"]}
        hh, mm = (int(p) for p in cfg["daily_utc"].split(":"))
        day = datetime.datetime.fromtimestamp(
            at, datetime.timezone.utc).replace(
                hour=hh, minute=mm, second=0, microsecond=0)
        slot = day.timestamp()
        if slot > at:
            slot -= 86400
        return {"due": last < slot, "reason": "daily schedule",
                "next_due_at": slot + 86400}

    def due(self, ts=None):
        """Is a new edition due? Decision only; generates nothing.

        ``ts`` here is the host asking "due as of when" — a query,
        not a grant decision; publishing itself uses the host clock.
        """
        at = self._now() if ts is None else float(ts) \
            if isinstance(ts, (int, float)) \
            and not isinstance(ts, bool) else None
        if at is None:
            raise PatternError("ts must be a finite number")
        return self._due_at(self._config_item(), at)

    # -- editorial units (proof-carrying) ------------------------------
    def publish(self, title, body, citations, topics=None,
                status="published", provenance=None, ts=None):
        if status not in ("draft", "published"):
            raise PatternError("unit status must be draft|published")
        title = clean(title, "title", 300)
        body = clean(body, "body", 20000)
        topics = _clean_topics(topics)
        audit_ts = self._audit_ts(ts)
        cfg = self._config_item()
        if cfg is None:
            raise PatternError(
                "no feed prompt set: publishing without a human "
                "prompt is refused")
        if cfg["topics"] and (not topics
                              or not set(topics)
                              <= set(cfg["topics"])):
            # Topic-less is not on-topic (C-17): set() <= topics
            # used to let undeclared units past the prompt bound.
            raise PatternError(
                "unit must declare at least one topic inside the "
                "feed prompt topics; off-prompt units are refused")
        verified = verify_citations(
            citations, trusted_registry=self.trusted_registry,
            allow_unpinned_sources=self.allow_unpinned_sources,
            ts=audit_ts)
        support = require_citation_support(
            title + " " + body, verified, "feed unit")
        payload = {"action": "publish", "title": title,
                   "body_sha256": sha256_text(body),
                   "topics": topics, "status": status}
        actor = check_human(provenance, "feed_publish",
                            "publish a feed unit", payload=payload)
        at = self._now()

        def txn(store):
            items = txn_items(store)
            cfg_now = self._config_item(items)
            if cfg_now is None:
                raise PatternError("feed prompt was removed")
            if cfg_now["topics"] and (not topics
                                      or not set(topics)
                                      <= set(cfg_now["topics"])):
                raise PatternError(
                    "unit must declare a topic inside the feed "
                    "prompt topics")
            units = [i for i in items if i.get("kind") == "unit"]
            ensure_capacity(len(units), MAX_UNITS, "feed units")
            ensure_rate([u["published_at"] for u in units], at,
                        3600, PUBLISH_RATE, "feed publishing")
            require_human(provenance, "feed_publish",
                          "publish a feed unit", payload=payload)
            item = {"id": new_id("feed"), "kind": "unit",
                    "title": title, "body": body, "topics": topics,
                    "status": status, "citations": verified,
                    "citation_support": support,
                    "published_by": actor, "published_at": at,
                    "seq": max([u.get("seq", 0) for u in units],
                               default=0) + 1,
                    "position": None}
            saved = txn_put(store, item, "feed_unit_published",
                            ts=audit_ts)
            # Mark an edition only when one was actually due: an
            # extra unit must not suppress the scheduled edition.
            if status == "published" \
                    and self._due_at(cfg_now, at)["due"]:
                cfg_now["last_edition_at"] = at
                txn_put(store, cfg_now, "feed_edition_marked",
                        ts=audit_ts)
            return saved
        return store_transaction(self.store, txn)

    def _units(self, status="published"):
        rows = [i for i in self.store.all()
                if i.get("kind") == "unit"
                and (status is None or i["status"] == status)]
        return sorted(rows, key=lambda i: (
            i["position"] if i.get("position") is not None else 10**9,
            -i["published_at"], -i.get("seq", 0)))

    def units(self, status="published", provenance=None):
        if status is not None and status not in (
                "draft", "published", "archived"):
            raise PatternError("unknown unit status filter")
        require_human(provenance, "feed", "read feed units",
                      payload={"action": "units", "status": status})
        return self._units(status)

    def reorder(self, unit_ids, provenance=None, ts=None):
        if not isinstance(unit_ids, (list, tuple)) \
                or not all(isinstance(u, str) for u in unit_ids):
            raise PatternError("unit_ids must be a list of ids")
        unit_ids = list(unit_ids)
        audit_ts = self._audit_ts(ts)
        known = {u["id"] for u in self._units(status=None)}
        if set(unit_ids) - known \
                or len(unit_ids) != len(set(unit_ids)):
            raise PatternError("reorder list has unknown/duplicate ids")
        payload = {"action": "reorder", "unit_ids": unit_ids}
        check_human(provenance, "feed", "reorder the feed",
                    payload=payload)

        def txn(store):
            items = {i["id"]: i for i in txn_items(store)}
            if set(unit_ids) - set(items):
                raise PatternError("reorder list has unknown ids")
            require_human(provenance, "feed", "reorder the feed",
                          payload=payload)
            for pos, uid in enumerate(unit_ids):
                unit = items[uid]
                unit["position"] = pos
                txn_put(store, unit, "feed_unit_reordered",
                        ts=audit_ts)
            return unit_ids
        store_transaction(self.store, txn)
        return [u["id"] for u in self._units(status=None)]

    def archive(self, unit_id, provenance=None, ts=None):
        audit_ts = self._audit_ts(ts)
        unit = self.store.get(unit_id)
        if unit.get("kind") != "unit":
            raise PatternError("only feed units can be archived")
        if unit["status"] == "archived":
            raise PatternError("feed unit already archived")
        payload = {"action": "archive"}
        check_human(provenance, "feed", "archive a feed unit",
                    target=unit_id, payload=payload)
        require_human(provenance, "feed", "archive a feed unit",
                      target=unit_id, payload=payload)
        saved = self.store.compare_and_swap(
            unit_id, unit["status"], dict(unit, status="archived"),
            "feed_unit_archived", ts=audit_ts)
        if saved is None:
            raise PatternError("feed unit state changed; archive refused")
        return saved

    def search(self, query, provenance=None):
        if not isinstance(query, str):
            raise PatternError("search query is required")
        wanted = tokens(query)
        if not wanted:
            raise PatternError("search query is required")
        require_human(provenance, "feed", "search the feed",
                      payload={"action": "search",
                               "query_sha256": sha256_text(query)})
        hits = []
        for unit in self._units():
            score = len(wanted & tokens(
                unit["title"] + " " + unit["body"] + " "
                + " ".join(unit["topics"])))
            if score:
                hits.append((score, unit))
        return [u for _, u in sorted(
            hits, key=lambda h: (-h[0], -h[1]["published_at"],
                                 -h[1].get("seq", 0)))]

    def verify_audit(self):
        return self.store.verify_audit()
