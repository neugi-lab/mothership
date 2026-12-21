"""ProactiveEngine: the composed Lane J machinery.

One ``tick()`` the host calls on its own clock (heartbeat timer,
CLI, service manager — no daemon is started here):

1. heartbeat checks report only due + changed state (delta-only,
   composed from v0.5.0 Heartbeat, deferred-commit + ack);
2. cron jobs due run through host handlers (composed CronScheduler
   with its misfire policies);
3. file/board watches poll and fire hooks on real deltas;
4. goals/tracking scan produces overdue/due-soon/stale signals;
5. deferred notifications drain if quiet hours/budget allow;
6. digest/evolution/curiosity report due-ness and status —
   evolution cycles and curiosity investigations run only when
   the host supplies their seams, never invented here.

Subsystem isolation: one failing subsystem is recorded in
``errors`` and the rest of the tick still runs — a broken watch
must not silence an overdue goal. Speaking, delivering and
executing stay with the host through gated connectors; every
report carries its honest label.
"""
import contextlib
import os
import pathlib
import threading

from mothership_portable_lock import O_NOFOLLOW, flock_exclusive
from mothership_trust.cron import CronScheduler
from mothership_trust.heartbeat import Heartbeat

from ._common import ENGINE_LABEL, PatternError, now
from .curiosity_queue import CuriosityQueue
from .digest import DigestBuilder
from .evolution_sched import EvolutionScheduler
from .followthrough import FollowThrough
from .goals_tracking import GoalsEngine
from .handoff_engine import HandoffEngine
from .hooks import BoardWatch, FileWatch, HookRegistry
from .notifications import NotificationGate
from .permissions import PermissionGate

# (thread id, tick-lock path) currently inside a tick.
_TICK_HELD = set()
_TICK_HELD_LOCK = threading.Lock()


class ProactiveEngine:
    label = ENGINE_LABEL

    def __init__(self, directory, cron_handlers=None,
                 hook_handlers=None, board_poll_fn=None,
                 curiosity_budget=10,
                 trusted_registry=None,
                 allow_unpinned_sources=False, clock=None,
                 kill_switch=None):
        # Organism-level kill switch (shared home): engaged =
        # tick runs no section at all, honestly reported.
        self.kill_switch = kill_switch
        root = pathlib.Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.heartbeat = Heartbeat(root / "heartbeat.json")
        self.cron = CronScheduler(root / "cron.json",
                                  handlers=cron_handlers)
        self.hooks = HookRegistry(root / "hooks.json",
                                  handlers=hook_handlers)
        self.file_watch = FileWatch(root / "file-watch.json")
        self.board_watch = BoardWatch(root / "board-watch.json",
                                      poll_fn=board_poll_fn)
        self.notifications = NotificationGate(
            root / "notifications.json")
        self.permissions = PermissionGate(root / "approvals.json")
        self.followthrough = FollowThrough(
            root / "followthrough",
            trusted_registry=trusted_registry,
            allow_unpinned_sources=allow_unpinned_sources)
        # Follow-through shares the engine permission store so a
        # remembered deny means the same thing everywhere.
        self.followthrough.permissions = self.permissions
        self.goals = GoalsEngine(
            root / "goals.json",
            trusted_registry=trusted_registry,
            allow_unpinned_sources=allow_unpinned_sources)
        self.handoffs = HandoffEngine(
            root / "handoffs",
            trusted_registry=trusted_registry,
            allow_unpinned_sources=allow_unpinned_sources)
        # One host clock for the budget/schedule decisions this
        # package owns (C-13); caller ts stays audit metadata.
        self.evolution = EvolutionScheduler(root / "evolution.json",
                                            clock=clock)
        self.curiosity = CuriosityQueue(
            root / "curiosity", budget=curiosity_budget,
            trusted_registry=trusted_registry,
            allow_unpinned_sources=allow_unpinned_sources,
            clock=clock)
        self.digest = DigestBuilder(root / "digest.json",
                                    clock=clock)

    # -- registration (human-gated inside each store) ------------------
    def register_check(self, name, **kwargs):
        return self.heartbeat.register(name, **kwargs)

    def register_job(self, name, handler, **kwargs):
        return self.cron.schedule(name, handler, **kwargs)

    def register_hook(self, name, event_kind, handler, **kwargs):
        return self.hooks.register(name, event_kind, handler,
                                   **kwargs)

    # -- the tick ---------------------------------------------------------
    @contextlib.contextmanager
    def _tick_lock(self):
        """Serialize whole ticks across instances/processes.

        Race probe 18 Dec 2026: two engines on one directory
        ticked concurrently and the cron handler fired twice
        for one occurrence; heartbeat/notification/hook
        sections had the same double-fire shape. The second
        tick now waits, then observes the first tick's
        committed deltas and stays silent. A hook handler
        calling tick again on the same directory from the
        same thread is refused, not deadlocked."""
        lock_path = self.root / ".tick.lock"
        key = (threading.get_ident(), str(lock_path))
        with _TICK_HELD_LOCK:
            if key in _TICK_HELD:
                raise PatternError(
                    "proactive tick already running")
            _TICK_HELD.add(key)
        try:
            if lock_path.is_symlink():
                raise PatternError(
                    "proactive tick lock path is a symlink; "
                    f"refusing (fail-closed): {lock_path}")
            try:
                fd = os.open(lock_path,
                             os.O_RDWR | os.O_CREAT
                             | O_NOFOLLOW, 0o600)
            except OSError as exc:
                raise PatternError(
                    f"proactive tick lock cannot be opened "
                    f"safely: {exc}") from exc
            with os.fdopen(fd, "r+", encoding="utf-8", newline="\n") as lock:
                flock_exclusive(lock)
                yield
        finally:
            with _TICK_HELD_LOCK:
                _TICK_HELD.discard(key)

    def tick(self, states=None, ts=None, notify_goal_signals=False):
        if self.kill_switch is not None \
                and self.kill_switch.status()["engaged"]:
            return {"ts": now(ts), "label": self.label,
                    "verdict": "killed",
                    "kill_switch": self.kill_switch.status(),
                    "errors": {}}
        with self._tick_lock():
            return self._tick_locked(
                states=states, ts=ts,
                notify_goal_signals=notify_goal_signals)

    def _tick_locked(self, states=None, ts=None,
                     notify_goal_signals=False):
        """Run one proactive pass; return the full report.

        ``states``: {heartbeat_check_id: observed state}.
        ``notify_goal_signals``: route goal signals through the
        notification gate (dedup/quiet/budget still apply)."""
        at = now(ts)
        report = {"ts": at, "label": self.label, "errors": {}}

        def run(section, fn):
            try:
                report[section] = fn()
            except Exception as exc:  # isolation, recorded honestly
                report[section] = None
                report["errors"][section] = \
                    f"{type(exc).__name__}: {exc}"[:300]

        run("heartbeat_deltas", lambda: self.heartbeat.tick(
            states or {}, ts=ts, defer_commit=True))
        run("cron_records", lambda: self.cron.tick(ts=ts))
        run("file_deltas", lambda: self.file_watch.poll(ts=ts))
        if callable(self.board_watch.poll_fn):
            run("board_deltas", lambda: self.board_watch.poll(ts=ts))
        else:
            report["board_deltas"] = []
            report["board_watch"] = self.board_watch.label
        run("goal_signals", lambda: self.goals.scan(ts=ts))
        run("notifications_released",
            lambda: self.notifications.drain_deferred(ts=ts))
        run("handoff_status", lambda: self.handoffs.status(ts=ts))
        run("digest_due", lambda: self.digest.due(ts=ts))
        run("evolution_due", lambda: self.evolution.due(ts=ts))
        run("curiosity_status", lambda: self.curiosity.status(ts=ts))
        run("open_decisions",
            lambda: self.followthrough.open_decisions(ts=ts))

        # Hooks fire on real deltas only. v0.6.4 lane B: the
        # post-sections run under the same isolation as the
        # subsystems — a long goal title used to crash the whole
        # tick at notification time, after hooks had fired.
        def fire_hooks():
            hook_records = []
            for delta in report.get("file_deltas") or []:
                hook_records += self._fire("file_changed", delta, ts)
            for delta in report.get("board_deltas") or []:
                item = delta.get("item") or {}
                hook_records += self._fire(
                    "board_message",
                    {"text": item.get("text")
                     or item.get("title") or "",
                     "board_id": delta.get("board_id"),
                     "change": delta.get("change")}, ts)
            for delta in report.get("heartbeat_deltas") or []:
                hook_records += self._fire(
                    "heartbeat_delta",
                    {"text": delta.get("name", ""),
                     "check_id": delta.get("check_id")}, ts)
            return hook_records

        run("hook_records", fire_hooks)

        # Anticipation: what to prepare next, executes nothing.
        def anticipate():
            signals = [{"kind": s["kind"], "title": s["title"]}
                       for s in report.get("goal_signals") or []]
            return self.followthrough.anticipate(signals)

        run("anticipation", anticipate)

        if notify_goal_signals:
            def notify():
                decisions = []
                for signal in report.get("goal_signals") or []:
                    # Notification titles cap at 300 chars; a
                    # long goal title is truncated, not fatal.
                    title = (f"{signal['kind']}: "
                             f"{signal['title']}")[:300]
                    decisions.append(self.notifications.consider(
                        title=title,
                        body=f"{signal['item_kind']} "
                             f"{signal['item_id']} needs "
                             f"attention ({signal['kind']})",
                        value=signal["value"],
                        dedup_key=f"{signal['kind']}:"
                                  f"{signal['item_id']}",
                        source="goals", ts=ts))
                return decisions

            run("goal_notifications", notify)
        return report

    def _fire(self, event_kind, payload, ts):
        try:
            return self.hooks.fire(event_kind, payload, ts=ts)
        except Exception as exc:  # isolation, recorded honestly
            return [{"hook_id": None, "name": event_kind,
                     "status": "error",
                     "error": f"{type(exc).__name__}: {exc}"[:300]}]

    def ack_heartbeat(self, check_id, fingerprint, ts=None):
        """Commit a heartbeat delta after the host delivered it."""
        return self.heartbeat.ack(check_id, fingerprint, ts=ts)

    def build_digest(self, ts=None):
        """Delta-only periodic summary from live subsystem state."""
        sections = {
            "goals": self.goals.summary(ts=ts),
            "handoffs": {k: v for k, v in
                         self.handoffs.status(ts=ts).items()
                         if k != "label"},
            "notifications": self.notifications.stats(ts=ts),
            "curiosity": {k: v for k, v in
                          self.curiosity.status(ts=ts).items()
                          if k != "label"},
            "open_decisions": len(
                self.followthrough.open_decisions(ts=ts)),
        }
        return self.digest.build(sections, ts=ts)

    def ack_digest(self, digest_id, ts=None):
        """Commit a digest the host actually delivered (C-14)."""
        return self.digest.ack(digest_id, ts=ts)

    def status(self, ts=None):
        return {
            "label": self.label,
            "notifications": self.notifications.stats(ts=ts),
            "handoffs": self.handoffs.status(ts=ts),
            "goals": self.goals.summary(ts=ts),
            "curiosity": self.curiosity.status(ts=ts),
            "digest_due": self.digest.due(ts=ts),
            "evolution_due": self.evolution.due(ts=ts),
            "open_decisions": len(
                self.followthrough.open_decisions(ts=ts)),
            "audit_ok": self.verify_audit(),
            "kill_switch": (self.kill_switch.status()
                            if self.kill_switch is not None
                            else None),
        }

    def verify_audit(self):
        parts = [self.heartbeat, self.cron, self.hooks,
                 self.file_watch, self.board_watch,
                 self.notifications, self.permissions,
                 self.followthrough, self.goals, self.handoffs,
                 self.evolution, self.curiosity, self.digest]
        return all(part.verify_audit() for part in parts)


def proactive_status():
    """The Lane J map: what is real, what is a labelled seam."""
    return {
        "heartbeat_delta_only": "implemented (composes v0.5.0 "
                                "Heartbeat, deferred-commit + ack)",
        "cron_registry": "implemented (composes v0.5.0 "
                         "CronScheduler, misfire policies)",
        "hook_registry": "implemented (human-registered, "
                         "rate-limited, handler seam)",
        "file_watch": "implemented (human-named files, hash deltas)",
        "board_watch": "seam (host poll callable; no credentials, "
                       "no network here)",
        "followthrough": "implemented (prepare checked options "
                         "before asking; checker is a host seam)",
        "tap_decisions": "implemented (composes v0.5.0 "
                         "DecisionStore, single-use tap)",
        "background_handoffs": "implemented queue + dedup + "
                               "priority + stale status; worker "
                               "runtime is a seam",
        "goals_tracking_engine": "implemented scan/signals over "
                                 "proof-carrying GoalStore",
        "notifications_anti_spam": "implemented (value floor, "
                                   "dedup, quiet hours, budget, "
                                   "deferred drain)",
        "self_evolution_scheduled": "implemented gate (held-out "
                                    "measure + rollback seams; "
                                    "organism EvolutionGate can "
                                    "be supplied)",
        "curiosity_queue": "implemented (composes CuriosityEngine "
                           "+ window cap)",
        "periodic_digest": "implemented (delta-only sections)",
        "scoped_always_approve": "implemented (composes "
                                 "ApprovalPolicy; spending/public/"
                                 "irreversible always ask)",
        "daemon": "implemented in the app server (timer tick, "
                  "born OFF: proactive_daemon default false, "
                  "opt-in in Settings; organism kill switch "
                  "stops ticks); library hosts may also call "
                  "tick() on their own clock",
    }
