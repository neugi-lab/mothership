"""Persistent product sessions: resume, fork, decision history.

Pattern adopted from the top-10 research (Claude Code / Gemini CLI
resume+fork, OpenHands EventStream): each session is an append-only,
hash-chained event stream on disk. Resume replays the stream to
rebuild state (workspace context, task, decisions with their proof);
fork copies the stream up to a chosen event into a new session that
remembers its parent. Nothing is rewritten in place, so the decision
history a user audits is the history that actually happened.
"""
import json
import pathlib
import re
import time
import uuid

from ._log import HashChainLog


class SessionError(ValueError):
    pass


class SessionStore:
    def __init__(self, root):
        self.root = pathlib.Path(root)
        (self.root / "sessions").mkdir(parents=True, exist_ok=True)

    def _dir(self, session_id):
        # v0.6.3 P2: strict id shape + no symlinked session dir
        # (a planted link made resume/append read/write outside
        # the store root).
        if not isinstance(session_id, str) or not re.fullmatch(
                r"ses_[A-Za-z0-9_\-]+", session_id):
            raise SessionError(f"invalid session id: {session_id!r}")
        directory = self.root / "sessions" / session_id
        if directory.is_symlink():
            raise SessionError(
                f"session {session_id} is a symlink; refusing")
        return directory

    def create(self, workspace, task, parent=None, forked_at=None):
        session_id = "ses_" + time.strftime(
            "%Y%m%d", time.gmtime()) + "_" + uuid.uuid4().hex[:8]
        directory = self._dir(session_id)
        directory.mkdir(parents=True)
        meta = {"id": session_id, "workspace": str(workspace),
                "task": task, "parent": parent,
                "forked_at_event": forked_at,
                "created_at": time.time()}
        (directory / "session.json").write_text(
            json.dumps(meta, indent=1), encoding="utf-8", newline="\n")
        log = HashChainLog(directory / "events.jsonl")
        # Meta is bound into the hash-chained first event so a
        # later edit of session.json (workspace/task/parent) is
        # detectable at resume/fork (v0.6.0 lane C, C-05).
        log.append("session_created",
                   {"workspace": str(workspace), "task": task,
                    "parent": parent, "forked_at_event": forked_at})
        return session_id

    def _meta(self, session_id):
        path = self._dir(session_id) / "session.json"
        if not path.exists():
            raise SessionError(f"session not found: {session_id}")
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise SessionError(
                f"corrupt session metadata {session_id}: {exc}"
            ) from exc
        if not isinstance(meta, dict):
            raise SessionError(
                f"corrupt session metadata {session_id}: "
                "not an object")
        return meta

    def _verified_log(self, session_id):
        """Fail-closed history (C-05): a tampered/truncated chain
        must not be extended or forked -- appending/forking used
        to launder edited decisions into a fresh valid chain."""
        log = HashChainLog(self._dir(session_id) / "events.jsonl")
        if not log.verify():
            raise SessionError(
                f"session {session_id} event chain does not "
                "verify (tampered or truncated); refusing to "
                "extend or fork broken history")
        if not self._meta_matches_log(session_id, log.entries()):
            raise SessionError(
                f"session {session_id} metadata disagrees with "
                "its hash-chained session_created event; "
                "refusing to extend or fork")
        return log

    def _meta_matches_log(self, session_id, events):
        meta = self._meta(session_id)
        created = next((e["detail"] for e in events
                        if e["event"] == "session_created"), None)
        if created is None:
            return False
        # forked_at_event is bound too (v0.6.4 lane B: editing it
        # in session.json used to verify clean).
        return created.get("workspace") == meta.get("workspace") \
            and created.get("task") == meta.get("task") \
            and created.get("parent") == meta.get("parent") \
            and created.get("forked_at_event") == \
            meta.get("forked_at_event")

    # Events only the store itself may mint; letting callers
    # append them forged a second session_created / a "cited"
    # decision that never went through record_decision (v0.6.3).
    _RESERVED_EVENTS = ("session_created", "session_forked",
                        "decision")

    def append_event(self, session_id, event, detail=None):
        if event in self._RESERVED_EVENTS or \
                not isinstance(event, str) or not event.strip():
            raise SessionError(
                f"event {event!r} is reserved or invalid; use "
                "record_decision/fork for those")
        return self._append_event(session_id, event, detail)

    def _append_event(self, session_id, event, detail=None):
        self._meta(session_id)
        log = self._verified_log(session_id)
        return log.append(event, detail or {})

    def record_decision(self, session_id, decision, citations=None):
        """A decision enters history with its proof attached.

        Citations, when supplied, must be shaped like proof
        ({quote, source_ref}); an uncited decision is recorded
        honestly as ``proof: uncited`` rather than silently
        looking proven."""
        citations = citations or []
        if not isinstance(citations, list) or any(
                not isinstance(c, dict)
                or not str(c.get("quote") or "").strip()
                for c in citations):
            raise SessionError(
                "decision citations must be a list of objects "
                "carrying a non-empty quote")
        if not isinstance(decision, str) or not decision.strip():
            raise SessionError("decision text is required")
        # v0.6.3: "cited" only when every citation names its
        # source; a bare quote is labelled quote-only, not proof.
        proof = "uncited"
        if citations:
            proof = "cited_unverified" if all(
                str(c.get("source_ref") or "").strip()
                for c in citations) else "quote_only_unverified"
        return self._append_event(session_id, "decision", {
            "decision": decision, "citations": citations,
            "proof": proof})

    def events(self, session_id):
        self._meta(session_id)
        return HashChainLog(
            self._dir(session_id) / "events.jsonl").entries()

    def resume(self, session_id):
        """Replay the event stream into resumable state.
        Corrupt metadata reads as unverified with decisions
        withheld (v0.6.4 lane B), never a crash that takes
        heartbeat down with it."""
        try:
            meta = self._meta(session_id)
        except SessionError:
            if not isinstance(session_id, str) or not re.fullmatch(
                    r"ses_[A-Za-z0-9_\-]+", session_id) \
                    or not (self.root / "sessions" / session_id
                            / "session.json").exists():
                raise  # unknown/invalid id still refuses
            return {
                "id": session_id, "workspace": None, "task": None,
                "parent": None, "created_at": None,
                "event_count": 0, "last_event": None,
                "decisions": [], "chain_verified": False,
                "meta_verified": False,
                "decisions_withheld": True,
            }
        try:
            events = self.events(session_id)
        except (ValueError, UnicodeDecodeError, OSError,
                KeyError, TypeError):
            # Audit v0.10.23 P1: corrupt event JSON reads as
            # unverified with decisions withheld, never crash.
            return {
                "id": session_id,
                "workspace": meta.get("workspace"),
                "task": meta.get("task"),
                "parent": meta.get("parent"),
                "created_at": meta.get("created_at"),
                "event_count": 0, "last_event": None,
                "decisions": [], "chain_verified": False,
                "meta_verified": False,
                "decisions_withheld": True,
            }
        chain_verified = HashChainLog(
            self._dir(session_id) / "events.jsonl").verify()
        meta_verified = chain_verified and \
            self._meta_matches_log(session_id, events)
        verified = chain_verified and meta_verified
        decisions = [e["detail"] for e in events
                     if e["event"] == "decision"] if verified else []
        return {
            "id": session_id, "workspace": meta.get("workspace"),
            "task": meta.get("task"), "parent": meta.get("parent"),
            "created_at": meta.get("created_at"),
            "event_count": len(events),
            "last_event": events[-1]["event"] if events else None,
            "decisions": decisions,
            "chain_verified": verified,
            "meta_verified": meta_verified,
            "decisions_withheld": (not verified),
        }

    def fork(self, session_id, at_event=None):
        """New session inheriting events up to ``at_event`` (index,
        inclusive; default: all). The parent stream is untouched."""
        meta = self._meta(session_id)
        # C-05: fork must not launder a tampered decision into a
        # fresh valid chain; verify before copying anything.
        self._verified_log(session_id)
        events = self.events(session_id)
        if at_event is not None and (
                isinstance(at_event, bool)
                or not isinstance(at_event, int)):
            raise SessionError("fork at_event must be an int index")
        cut = len(events) if at_event is None else at_event + 1
        if cut < 1 or cut > len(events):
            raise SessionError(
                f"fork point {at_event} outside 0..{len(events)-1}")
        new_id = self.create(meta["workspace"], meta["task"],
                             parent=session_id, forked_at=cut - 1)
        log = HashChainLog(self._dir(new_id) / "events.jsonl")
        for event in events[:cut]:
            if event["event"] == "session_created":
                continue
            log.append(event["event"], event["detail"],
                       ts=event["ts"])
        log.append("session_forked",
                   {"parent": session_id,
                    # session_created is re-minted, not inherited.
                    "events_inherited": cut - 1})
        return new_id

    def list(self):
        out = []
        for meta_path in sorted(
                (self.root / "sessions").glob("*/session.json")):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if not isinstance(meta, dict) or not meta.get("id"):
                    raise ValueError("metadata is not an object")
            except (OSError, ValueError):
                # One corrupt session is a tampered entry, not a
                # crash for every listing/heartbeat (v0.6.4).
                out.append({"id": meta_path.parent.name,
                            "task": None, "workspace": None,
                            "parent": None, "created_at": None,
                            "tampered": True})
                continue
            out.append({"id": meta["id"],
                        "task": meta.get("task"),
                        "workspace": meta.get("workspace"),
                        "parent": meta.get("parent"),
                        "created_at": meta.get("created_at")})
        return out
