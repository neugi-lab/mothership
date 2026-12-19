"""Hook registry + change watches (Lane J).

Hooks are event-driven where cron is clock-driven: a hook binds an
event kind (``file_changed``, ``board_message``, ``goal_overdue``,
...) to a named handler the host registered, with an optional
substring filter and a rate limit so a flapping source cannot
become a firehose. Registering a hook is human-only — planted text
cannot plant a trigger. Firing records the outcome; a handler that
raises is recorded and never wedges the other hooks.

Watches are the honest seams that feed hooks:

- ``FileWatch`` snapshots content hashes of named files and
  reports only real deltas (added / changed / removed). It reads
  only the files the human named; no directory crawling.
- ``BoardWatch`` takes a host poll callable returning board items
  (``{id, ...}`` dicts) and reports items never seen before, by
  id + fingerprint. This module holds no board credentials and
  opens no network; without a poll callable it says so.
"""
import hashlib
import pathlib

from ._common import (SEAM_LABEL, JsonStore, PatternError,
                      budget_lock, clamp_ts, clean, finite,
                      fingerprint, now, require_human)

EVENT_KINDS = ("file_changed", "board_message", "goal_due",
               "goal_overdue", "handoff_done", "handoff_failed",
               "decision_answered", "heartbeat_delta",
               "curiosity_answered", "evolution_cycle", "custom")


class HookRegistry:
    label = "registry + dispatch only — handlers are host callables"

    def __init__(self, path, handlers=None):
        with budget_lock(path):
            self.store = JsonStore(path, "proactive_hook")
        self.handlers = dict(handlers or {})

    def register_handler(self, name, handler):
        if not callable(handler):
            raise PatternError("hook handler must be callable")
        self.handlers[clean(name, "handler", 120)] = handler
        return name

    def register(self, *args, **kwargs):
        # v0.6.4 lane B: duplicate-name check + put under the
        # cross-instance lock; parallel registries each registered
        # the same hook name.
        with budget_lock(self.store):
            return self._register_locked(*args, **kwargs)

    def _register_locked(self, name, event_kind, handler,
                         filter_text=None,
                         min_interval_seconds=0, provenance=None,
                         ts=None):
        name = clean(name, "name", 120)
        handler = clean(handler, "handler", 120)
        if event_kind not in EVENT_KINDS:
            raise PatternError(
                f"event_kind must be one of {EVENT_KINDS}")
        min_interval_seconds = finite(
            min_interval_seconds, "min_interval_seconds", 0)
        require_human(
            provenance, "proactive", "register a hook",
            target=f"hook:{name}",
            payload={"action": "register_hook", "name": name,
                     "event_kind": event_kind,
                     "handler": handler,
                     "filter_text": filter_text,
                     "min_interval_seconds":
                         min_interval_seconds})
        if any(h["name"] == name and h["status"] == "active"
               for h in self.store.all()):
            raise PatternError(f"hook {name!r} already registered")
        item = {"id": self.store.next_id("hook"), "name": name,
                "event_kind": event_kind, "handler": handler,
                "filter_text": clean(filter_text, "filter_text", 300)
                if filter_text else None,
                "min_interval_seconds": min_interval_seconds,
                "status": "active", "fire_count": 0,
                "last_fired_at": None, "last_status": None,
                "created_at": now(ts)}
        return self.store.put(item, "hook_registered", ts=ts)

    def disable(self, hook_id, provenance=None, ts=None):
        require_human(
            provenance, "proactive", "disable a hook",
            target=f"hook:{hook_id}",
            payload={"action": "disable_hook",
                     "hook_id": str(hook_id)})
        # v0.6.9 lane D: disable under the same lock as fire,
        # so a hook cannot fire from a stale active read
        # while being disabled in parallel.
        with budget_lock(self.store):
            item = self.store.get(hook_id)
            item["status"] = "disabled"
            return self.store.put(item, "hook_disabled", ts=ts)

    def hooks(self, status=None):
        return [h for h in self.store.all()
                if status is None or h["status"] == status]

    def fire(self, event_kind, payload=None, ts=None):
        # v0.6.3 P1: rate-limit check + fire_count record under
        # the cross-instance lock; parallel registries each fired
        # inside one min_interval window.
        with budget_lock(self.store):
            return self._fire_locked(event_kind, payload=payload,
                                     ts=ts)

    def _fire_locked(self, event_kind, payload=None, ts=None):
        """Dispatch one event to matching active hooks.

        Returns one record per matched hook: ok | error |
        rate_limited | no_handler. Unknown event kinds are refused
        (fail-closed: a typo must not silently match nothing)."""
        if event_kind not in EVENT_KINDS:
            raise PatternError(
                f"event_kind must be one of {EVENT_KINDS}")
        # Monotonic, wall-bounded ts (P1-6): a future jump must
        # not defeat min_interval, a backward jump must not
        # swallow the next honest fire.
        previous = None
        previous_wall = None
        for hook in self.hooks():
            if hook.get("last_fired_at") is not None and (
                    previous is None
                    or hook["last_fired_at"] >= previous):
                previous = hook["last_fired_at"]
                previous_wall = hook.get("last_wall_at")
        at, wall_at = clamp_ts(now(ts), previous, previous_wall)
        if payload is not None and not isinstance(payload, dict):
            raise PatternError("hook payload must be an object")
        payload = payload or {}
        text = str(payload.get("text") or payload.get("title") or "")
        records = []
        for hook in self.hooks(status="active"):
            if hook["event_kind"] != event_kind:
                continue
            if hook["filter_text"] and \
                    hook["filter_text"].lower() not in text.lower():
                continue
            if hook["last_fired_at"] is not None and \
                    at - hook["last_fired_at"] \
                    < hook["min_interval_seconds"]:
                records.append({"hook_id": hook["id"],
                                "name": hook["name"],
                                "status": "rate_limited",
                                "error": None})
                continue
            handler = self.handlers.get(hook["handler"])
            hook["fire_count"] += 1
            hook["last_fired_at"] = at
            hook["last_wall_at"] = wall_at
            if handler is None:
                hook["last_status"] = "no_handler"
                self.store.put(hook, "hook_no_handler", ts=ts)
                records.append({"hook_id": hook["id"],
                                "name": hook["name"],
                                "status": "no_handler",
                                "error": f"no handler registered "
                                         f"for {hook['handler']!r}"})
                continue
            try:
                handler(dict(payload), {"hook_id": hook["id"],
                                        "name": hook["name"],
                                        "event_kind": event_kind,
                                        "fired_at": at})
            except Exception as exc:  # one bad hook never wedges rest
                hook["last_status"] = "error"
                self.store.put(hook, "hook_error", ts=ts)
                records.append({"hook_id": hook["id"],
                                "name": hook["name"],
                                "status": "error",
                                "error": f"{type(exc).__name__}: {exc}"
                                         [:300]})
                continue
            hook["last_status"] = "ok"
            self.store.put(hook, "hook_fired", ts=ts)
            records.append({"hook_id": hook["id"],
                            "name": hook["name"], "status": "ok",
                            "error": None})
        return records

    def verify_audit(self):
        return self.store.verify_audit()


class FileWatch:
    """Delta-only watch over human-named files (content hashes)."""

    label = "reads only human-named files; no crawling, no daemon"

    def __init__(self, path):
        with budget_lock(path):
            self.store = JsonStore(path, "proactive_file_watch")

    def watch(self, *args, **kwargs):
        # v0.6.4 lane B: idempotent re-watch check + put atomic
        # across instances (parallel watches duplicated records).
        with budget_lock(self.store):
            return self._watch_locked(*args, **kwargs)

    def _watch_locked(self, file_path, provenance=None, ts=None):
        target = pathlib.Path(clean(file_path, "file_path", 1000))
        require_human(
            provenance, "proactive", "watch a file",
            target=str(target),
            payload={"action": "watch_file",
                     "path": str(target)})
        key = str(target)
        for item in self.store.all():
            if item["path"] == key and item["status"] == "active":
                return item  # idempotent re-watch
        item = {"id": self.store.next_id("watch"), "path": key,
                "status": "active", "last_sha256": None,
                "last_size": None, "created_at": now(ts)}
        return self.store.put(item, "file_watch_registered", ts=ts)

    def unwatch(self, watch_id, provenance=None, ts=None):
        require_human(
            provenance, "proactive", "unwatch a file",
            target=f"watch:{watch_id}",
            payload={"action": "unwatch_file",
                     "watch_id": str(watch_id)})
        with budget_lock(self.store):
            item = self.store.get(watch_id)
            item["status"] = "disabled"
            return self.store.put(item, "file_watch_disabled",
                                  ts=ts)

    def poll(self, ts=None):
        with budget_lock(self.store):
            return self._poll_locked(ts=ts)

    def _poll_locked(self, ts=None):
        """Return deltas only: added|changed|removed per file.
        First poll establishes the baseline and reports ``added``
        for existing files so nothing is silently assumed."""
        deltas = []
        for item in self.store.all():
            if item["status"] != "active":
                continue
            target = pathlib.Path(item["path"])
            if not target.is_file():
                if item["last_sha256"] is not None:
                    deltas.append({"watch_id": item["id"],
                                   "path": item["path"],
                                   "change": "removed"})
                    item.update(last_sha256=None, last_size=None)
                    self.store.put(item, "file_watch_delta", ts=ts)
                continue
            # v0.6.2 P2: stream the hash; read_bytes() loaded a
            # whole watched file into RAM (300 MB sparse file ->
            # 320 MB RSS on a narrow VM).
            hasher = hashlib.sha256()
            size = 0
            with open(target, "rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20),
                                  b""):
                    hasher.update(chunk)
                    size += len(chunk)
            digest = hasher.hexdigest()
            if digest != item["last_sha256"]:
                deltas.append({
                    "watch_id": item["id"], "path": item["path"],
                    "change": "added" if item["last_sha256"] is None
                    else "changed",
                    "sha256": digest, "size": size})
                item.update(last_sha256=digest, last_size=size)
                self.store.put(item, "file_watch_delta", ts=ts)
        return deltas

    def verify_audit(self):
        return self.store.verify_audit()


class BoardWatch:
    """Delta-only board seam: host polls, engine diffs.

    ``poll_fn()`` returns a list of ``{id, text/title, ...}``
    dicts from whatever board the host is connected to. Items are
    remembered by id + fingerprint; an edited item (same id, new
    fingerprint) is reported as ``changed``, a new id as ``new``.
    Without a poll callable, ``poll`` refuses — it never invents
    board state."""

    label = SEAM_LABEL

    def __init__(self, path, poll_fn=None):
        with budget_lock(path):
            self.store = JsonStore(path, "proactive_board_watch")
        self.poll_fn = poll_fn

    def poll(self, ts=None):
        with budget_lock(self.store):
            return self._poll_locked(ts=ts)

    def _poll_locked(self, ts=None):
        if not callable(self.poll_fn):
            raise PatternError(
                "board watch has no poll callable (" + SEAM_LABEL + ")")
        items = self.poll_fn()
        if not isinstance(items, list):
            raise PatternError("board poll must return a list")
        # v0.6.2 P2: validate the whole batch before committing
        # any item; committing per item then raising on a later
        # malformed entry lost the earlier deltas forever.
        seen_ids = set()
        for entry in items:
            if not isinstance(entry, dict) or not entry.get("id"):
                raise PatternError(
                    "board items must be dicts with an id")
            # v0.6.3 P2: one id twice in a batch (different text)
            # reported two "new" deltas and stored two records for
            # one board_id. Ambiguous batch: refuse whole, commit
            # nothing, host re-polls a clean batch.
            if str(entry["id"]) in seen_ids:
                raise PatternError(
                    f"board batch repeats id {entry['id']!r}; "
                    "refusing ambiguous batch")
            seen_ids.add(str(entry["id"]))
            fingerprint(entry)
        seen = {i["board_id"]: i for i in self.store.all()}
        deltas = []
        for entry in items:
            board_id = str(entry["id"])
            fp = fingerprint(entry)
            previous = seen.get(board_id)
            if previous is None:
                deltas.append({"board_id": board_id, "change": "new",
                               "item": entry})
                self.store.put(
                    {"id": self.store.next_id("bwatch"),
                     "board_id": board_id, "fingerprint": fp,
                     "first_seen_at": now(ts)},
                    "board_watch_new", ts=ts)
            elif previous["fingerprint"] != fp:
                deltas.append({"board_id": board_id,
                               "change": "changed", "item": entry})
                previous["fingerprint"] = fp
                self.store.put(previous, "board_watch_changed",
                               ts=ts)
        return deltas

    def verify_audit(self):
        return self.store.verify_audit()
