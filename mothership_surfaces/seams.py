"""Composed seams over v0.5.0 stores (Lane H mapping, not rebuilds).

Side chats, background handoffs and scheduled proactivity already
exist as proof-carrying v0.5.0 stores; v0.5.7 wraps them in the
product vocabulary (side chat / background queue / proactivity)
and states the honest boundary each time: no worker runtime, no
daemon — the host process calls tick/claim and does the work.

v0.5.8 Lane A: state-changing seam calls are authenticated.
Side-chat authors are either the human stamp actor or a
host-registered author identity (secret-checked); nobody posts
as "owner" by typing the string. Background workers are
host-registered identities; only the claiming worker may
complete/fail its job. Archive/list/entries require bound human
stamps. Wrapper locks serialise the composed stores so
claim/complete and post/archive cannot race. An empty identity
registry fails closed.
"""
import contextlib
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import json
import pathlib

from mothership_trust.cron import (CronScheduler,
                                  schedule_stamp_payload)
from mothership_trust.handoff import HandoffQueue
from mothership_trust.heartbeat import Heartbeat
from mothership_trust.threads import ThreadStore

from ._common import (DEMO_LABEL, HostClock, PatternError, check_human,
                      clean, ensure_capacity, identity_matches,
                      identity_registry, require_citation_support,
                      require_human, sha256_text, verify_citations)

MAX_CHATS = 200
MAX_ENTRIES_PER_CHAT = 1000
MAX_JOBS = 500


@contextlib.contextmanager
def _seam_lock(path):
    lock_path = pathlib.Path(str(path) + ".seam.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_path, "a+", encoding="utf-8", newline="\n") as lock:
        flock_exclusive(lock)
        yield


class SideChats(HostClock):
    """Per-topic threads; isolation + proof rules from v0.5.0."""

    def __init__(self, path, author_tokens=None, clock=None,
                 **kwargs):
        HostClock.__init__(self, clock)
        self.path = path
        self.threads = ThreadStore(path, **kwargs)
        self._authors = identity_registry(author_tokens, "side-chat")

    def open(self, topic, provenance=None, ts=None):
        topic = clean(topic, "topic", 300)
        audit_ts = self._audit_ts(ts)
        ensure_capacity(len(self.threads.list()), MAX_CHATS,
                        "side chats")
        payload = {"action": "open", "topic": topic}
        check_human(provenance, "side_chats", "open a side chat",
                    payload=payload)
        require_human(provenance, "side_chats", "open a side chat",
                      payload=payload)
        return self.threads.create(topic, ts=audit_ts)

    def post(self, chat_id, author, text, citations,
             provenance=None, author_token=None, ts=None):
        author = clean(author, "author", 120)
        text = clean(text, "text", 20000)
        audit_ts = self._audit_ts(ts)
        with _seam_lock(self.path):
            thread = self.threads.store.get(chat_id)
            if thread["status"] != "active":
                raise PatternError(
                    f"side chat {chat_id} is {thread['status']}")
            ensure_capacity(len(thread["entries"]),
                            MAX_ENTRIES_PER_CHAT, "side-chat entries")
            verified = verify_citations(
                citations,
                trusted_registry=self.threads.trusted_registry,
                allow_unpinned_sources=
                self.threads.allow_unpinned_sources,
                ts=audit_ts)
            require_citation_support(text, verified, "side-chat entry")
            if provenance is not None:
                payload = {"action": "post",
                           "text_sha256": sha256_text(text)}
                actor = check_human(
                    provenance, "side_chats", "post to a side chat",
                    target=chat_id, payload=payload)
                if actor != author:
                    raise PatternError(
                        "author must be the stamp actor; claimed "
                        "identity is not authority")
                require_human(provenance, "side_chats",
                              "post to a side chat", target=chat_id,
                              payload=payload)
            elif not identity_matches(self._authors, author,
                                      author_token):
                raise PatternError(
                    "author not authenticated: human stamp or "
                    "host-registered author secret required")
            return self.threads.post(chat_id, author, text, citations,
                                     ts=audit_ts)

    def archive(self, chat_id, provenance=None, ts=None):
        audit_ts = self._audit_ts(ts)
        with _seam_lock(self.path):
            thread = self.threads.store.get(chat_id)
            if thread["status"] != "active":
                raise PatternError(f"side chat {chat_id} is not active")
            payload = {"action": "archive"}
            check_human(provenance, "side_chats",
                        "archive a side chat", target=chat_id,
                        payload=payload)
            require_human(provenance, "side_chats",
                          "archive a side chat", target=chat_id,
                          payload=payload)
            return self.threads.archive(chat_id, ts=audit_ts)

    def list(self, status=None, provenance=None):
        if status is not None and status not in ("active",
                                                 "archived"):
            raise PatternError("unknown side-chat status filter")
        require_human(provenance, "side_chats", "list side chats",
                      payload={"action": "list", "status": status})
        return self.threads.list(status=status)

    def entries(self, chat_id, provenance=None):
        self.threads.store.get(chat_id)
        require_human(provenance, "side_chats",
                      "read side-chat entries", target=chat_id,
                      payload={"action": "entries"})
        return self.threads.blackboard(chat_id)

    def verify_audit(self):
        return self.threads.verify_audit()


class BackgroundQueue(HostClock):
    """Handoff queue; results enter only with verified citations.

    No worker runtime is bundled: a host claims jobs and executes
    them elsewhere, then completes with proof or fails visibly.
    Workers are host-registered identities (``worker_tokens``);
    only the claiming worker may complete or fail a job.
    """

    label = "queue + proof rules only — no worker runtime bundled"

    def __init__(self, path, worker_tokens=None, clock=None,
                 **kwargs):
        HostClock.__init__(self, clock)
        self.path = path
        self.queue = HandoffQueue(path, **kwargs)
        self._workers = identity_registry(worker_tokens, "worker")

    def _worker(self, worker, worker_token):
        worker = clean(worker, "worker", 120)
        if not identity_matches(self._workers, worker, worker_token):
            raise PatternError(
                "worker not authenticated: host-registered worker "
                "secret required")
        return worker

    def enqueue(self, task, citations=None, provenance=None,
                worker=None, worker_token=None, ts=None):
        task = clean(task, "task", 4000)
        audit_ts = self._audit_ts(ts)
        with _seam_lock(self.path):
            ensure_capacity(len(self.queue.list()), MAX_JOBS,
                            "background jobs")
            verify_citations(
                citations, required=False,
                trusted_registry=self.queue.trusted_registry,
                allow_unpinned_sources=
                self.queue.allow_unpinned_sources,
                ts=audit_ts)
            if provenance is not None:
                payload = {"action": "enqueue",
                           "task_sha256": sha256_text(task)}
                check_human(provenance, "background",
                            "enqueue a background job",
                            payload=payload)
                require_human(provenance, "background",
                              "enqueue a background job",
                              payload=payload)
            else:
                self._worker(worker, worker_token)
            return self.queue.enqueue(task, citations=citations,
                                      ts=audit_ts)

    def claim(self, job_id, worker, worker_token=None, ts=None):
        audit_ts = self._audit_ts(ts)
        worker = self._worker(worker, worker_token)
        with _seam_lock(self.path):
            job = self.queue.store.get(job_id)
            if job["status"] != "queued":
                raise PatternError(
                    f"job {job_id} is {job['status']}, not queued")
            return self.queue.claim(job_id, worker, ts=audit_ts)

    def _claimed_job(self, job_id, worker):
        job = self.queue.store.get(job_id)
        if job["status"] != "running":
            raise PatternError(
                f"job {job_id} is {job['status']}, not running")
        if job.get("worker") != worker:
            raise PatternError(
                "only the claiming worker may finish this job")
        return job

    def complete(self, job_id, worker, result, citations,
                 worker_token=None, ts=None):
        result = clean(result, "result", 20000)
        audit_ts = self._audit_ts(ts)
        worker = self._worker(worker, worker_token)
        with _seam_lock(self.path):
            self._claimed_job(job_id, worker)
            verified = verify_citations(
                citations,
                trusted_registry=self.queue.trusted_registry,
                allow_unpinned_sources=
                self.queue.allow_unpinned_sources,
                ts=audit_ts)
            require_citation_support(result, verified, "job result")
            return self.queue.complete(job_id, result, citations,
                                       ts=audit_ts)

    def fail(self, job_id, worker, error, worker_token=None, ts=None):
        error = clean(error, "error", 2000)
        audit_ts = self._audit_ts(ts)
        worker = self._worker(worker, worker_token)
        with _seam_lock(self.path):
            self._claimed_job(job_id, worker)
            return self.queue.fail(job_id, error, ts=audit_ts)

    def list(self, status=None, provenance=None):
        if status is not None and status not in (
                "queued", "running", "done", "failed"):
            raise PatternError("unknown job status filter")
        require_human(provenance, "background",
                      "list background jobs",
                      payload={"action": "list", "status": status})
        return self.queue.list(status=status)

    def verify_audit(self):
        return self.queue.verify_audit()


class Proactivity(HostClock):
    """Heartbeat (delta-only) + cron seam; host supplies the clock.

    Registering checks/jobs is human-gated inside the v0.5.0
    stores; the wrapper additionally binds the stamp to the exact
    registration and validates before the stamp is consumed.
    ``tick`` decides what is due/changed; speaking and executing
    stay with the caller. No daemon is started here.
    """

    label = "decision layer only — no daemon, host calls tick()"

    def __init__(self, directory, clock=None):
        HostClock.__init__(self, clock)
        root = pathlib.Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        self.heartbeat = Heartbeat(root / "heartbeat.json")
        self.cron = CronScheduler(root / "cron.json")

    def register_check(self, name, interval_seconds=None,
                       daily_utc=None, provenance=None, ts=None):
        name = clean(name, "check name", 120)
        if bool(interval_seconds) == bool(daily_utc):
            raise PatternError(
                "give exactly one of interval_seconds / daily_utc")
        if interval_seconds is not None and (
                isinstance(interval_seconds, bool)
                or not isinstance(interval_seconds, (int, float))
                or interval_seconds < 60):
            raise PatternError("interval_seconds must be >= 60")
        if daily_utc is not None:
            if not isinstance(daily_utc, str):
                raise PatternError("daily_utc must be 'HH:MM'")
            parts = daily_utc.split(":")
            if len(parts) != 2 or not all(p.isdigit() for p in parts) \
                    or not (0 <= int(parts[0]) < 24
                            and 0 <= int(parts[1]) < 60):
                raise PatternError("daily_utc must be 'HH:MM'")
            daily_utc = f"{int(parts[0]):02d}:{int(parts[1]):02d}"
        audit_ts = self._audit_ts(ts)
        payload = {"action": "register_check", "name": name,
                   "interval_seconds": interval_seconds,
                   "daily_utc": daily_utc}
        check_human(provenance, "heartbeat",
                    "register a heartbeat check", payload=payload)
        return self.heartbeat.register(
            name, interval_seconds=interval_seconds,
            daily_utc=daily_utc, provenance=provenance, ts=audit_ts)

    def register_job(self, name, handler, payload=None,
                     interval_seconds=None, cron=None, daily_utc=None,
                     created_by=None, provenance=None, ts=None,
                     **kwargs):
        name = clean(name, "job name", 120)
        handler = clean(handler, "handler", 120)
        created_by = clean(created_by, "created_by", 120)
        if sum([bool(interval_seconds), bool(cron),
                bool(daily_utc)]) != 1:
            raise PatternError(
                "give exactly one of interval_seconds / cron / "
                "daily_utc ('HH:MM')")
        try:
            json.dumps(payload or {})
        except (TypeError, ValueError) as exc:
            raise PatternError(
                f"cron payload must be JSON-serializable: {exc}")
        if any(j["name"] == name and j["status"] != "removed"
               for j in self.cron.jobs()):
            raise PatternError(f"cron job {name!r} already exists")
        audit_ts = self._audit_ts(ts)
        # The stamp binds the exact schedule + payload + kwargs
        # (C-16): a stamp minted for one interval/payload cannot
        # register another (confused deputy inside the scope).
        stamp_payload = schedule_stamp_payload(
            name, handler, payload, interval_seconds, cron,
            daily_utc,
            misfire=kwargs.get("misfire", "run_once"),
            max_catchup=kwargs.get("max_catchup", 10),
            grace_seconds=kwargs.get("grace_seconds", 900),
            created_by=created_by)
        check_human(provenance, "cron", "schedule a recurring job",
                    payload=stamp_payload)
        return self.cron.schedule(
            name, handler, payload=payload,
            interval_seconds=interval_seconds, cron=cron,
            daily_utc=daily_utc, created_by=created_by,
            provenance=provenance, ts=audit_ts, **kwargs)

    def tick(self, states=None, ts=None):
        return {"heartbeat": self.heartbeat.tick(states or {}, ts=ts),
                "cron": self.cron.tick(ts=ts),
                "label": self.label}

    def verify_audit(self):
        return self.heartbeat.verify_audit() and self.cron.verify_audit()


def pattern_status():
    """The Lane H map: what is real, what is a labelled seam."""
    return {
        "feed": "implemented (store+schedule, authenticated "
                "proof-supported publishing; generator is a seam)",
        "ideas": "implemented (save/act/dismiss; act executes nothing)",
        "spaces": "implemented (versioned registry+authenticated "
                  "grants; live host runtime is a seam)",
        "voice_note": "implemented (transcript sense packet, "
                      "untrusted data)",
        "voice_call": "seam (session state machine; " + DEMO_LABEL + ")",
        "paired_devices": "implemented registry+secret-authenticated "
                          "grants; transport is a seam",
        "wallet": "implemented gate (spending always asks); "
                  "execution is a seam, no transaction possible",
        "option_cards": "implemented (composes v0.5.0 decisions)",
        "reactions": "implemented",
        "side_chats": "implemented (composes v0.5.0 threads, "
                      "authenticated authors)",
        "background_handoffs": "implemented queue (composes v0.5.0, "
                               "authenticated workers); worker "
                               "runtime is a seam",
        "proactivity": "implemented decision layer (composes v0.5.0 "
                       "heartbeat+cron); daemon is a seam",
        "avatar_persona": "implemented settings; avatar generation "
                          "is a seam",
        "library": "implemented (hash-pinned registry, "
                   "authenticated reads)",
        "memory_search": "implemented (scoped, proof-carrying, "
                         "provenance)",
    }
