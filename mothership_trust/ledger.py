"""Outcome ledger (v0.5.0 leap 2).

Raw event log beats compressed memory: every trajectory outcome is
appended to a hash-chained, append-only JSONL log, and all reports
are derived views (SQLite, rebuilt from the log on demand). Evidence
cannot be collapsed: there is deliberately no delete, update or
summarize-in-place API, and ``collapse()`` raises. Compression, if
ever wanted, happens at query time over the intact log.

Repeat-mistake detection: the same failure signature
``(action_sig, error_sig)`` failing again in a later trajectory (or
again after a lesson was recorded for it) is flagged with counts,
trajectory ids and first/last timestamps — the hive can prove it
repeated a mistake instead of vaguely "learning".
"""
import contextlib
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import hashlib
import json
import math
import os
import pathlib
import sqlite3
import threading
import time

from mothership_organism._log import HashChainLog

from .firewall import (SealError, hmac_seal, hmac_verify,
                       normalize_key, store_hmac_key)

OUTCOMES = ("success", "failure", "blocked")


class LedgerError(ValueError):
    pass


_SIG_STOPWORDS = {"the", "a", "an", "to", "of", "for", "in",
                  "on", "and", "or", "after", "with"}


def _sig(text):
    """Repeat-mistake signature (D-11): numbers and stopwords are
    normalised so "deploy service / timeout after 30s" and
    "deploy the service / timeout after 60s" are the same
    signature -- real failures vary in exactly those tokens."""
    import re as _re
    tokens = []
    for token in _re.findall(r"[^\W_]+|\d+(?:\.\d+)?",
                             normalize_key(text), _re.UNICODE):
        if token in _SIG_STOPWORDS:
            continue
        if any(c.isdigit() for c in token):
            token = _re.sub(r"\d+(?:\.\d+)?", "#", token)
        tokens.append(token)
    return hashlib.sha256(" ".join(tokens).encode()
                          ).hexdigest()[:16]


GENESIS = "0" * 64


class OutcomeLedger:
    def __init__(self, path, anchor_path=None, hmac_key=None,
                 key_path=None):
        """``path`` is the append-only JSONL log; views live beside it.

        Tail truncation is invisible to a hash chain alone (a
        shortened chain still verifies), so every append also
        updates an external anchor — entry count + head hash,
        HMAC-sealed under env/key-file key (mode 0600) — beside the
        log (or at ``anchor_path``, ideally a different directory).
        ``verify()`` requires chain AND anchor to agree; a missing
        anchor for a non-empty log, a forged anchor, or a truncated
        tail all fail closed, and appending to a ledger that does
        not verify is refused (no laundering a truncation by
        re-anchoring it).
        """
        self.path = pathlib.Path(path)
        self.anchor_path = pathlib.Path(anchor_path) if anchor_path \
            else pathlib.Path(str(self.path) + ".anchor.json")
        self.log = HashChainLog(self.path)
        self._key_error = None
        try:
            self._key = store_hmac_key(
                self.path, key=hmac_key, key_path=key_path,
                create=False)
        except SealError as exc:
            self._key, self._key_error = None, str(exc)
        entries = self._safe_entries()
        if not entries and not self.path.exists() \
                and not self.anchor_path.exists() \
                and self._key_error is None:
            # Brand-new ledger ONLY (no log file at all): mint key
            # (if needed) + genesis anchor. An existing-but-empty
            # log with a missing anchor is a truncation/deletion,
            # never a fresh start to re-anchor (lane A item 4).
            try:
                with self._locked():
                    if not self.path.exists() \
                            and not self.anchor_path.exists():
                        if self._key is None:
                            self._key = store_hmac_key(
                                self.path, key=hmac_key,
                                key_path=key_path, create=True)
                        self._write_anchor(0, GENESIS)
            except (SealError, OSError, LedgerError) as exc:
                self._key_error = str(exc)

    # -- external anchor ------------------------------------------------
    def _safe_entries(self):
        try:
            return self.log.entries()
        except (ValueError, UnicodeDecodeError, OSError):
            return None

    @contextlib.contextmanager
    def _locked(self, required=True):
        """Exclusive ledger transaction lock (lane A item 4).

        Verify + log append + anchor update are ONE locked
        transaction: without it, concurrent appends serialized
        inside HashChainLog but raced their anchor writes, and a
        slower smaller-count anchor could land last, leaving the
        anchor behind the chain. flock on a fresh open contends
        across threads and processes alike. ``required=False``
        (read-only verify on a read-only directory) degrades to
        an unlocked read instead of failing to answer at all.
        """
        lock_path = pathlib.Path(str(self.path) + ".ledger.lock")
        try:
            if lock_path.is_symlink():
                lock_path.unlink()
            fd = os.open(lock_path,
                         os.O_RDWR | os.O_CREAT | O_NOFOLLOW,
                         0o600)
        except OSError as exc:
            if required:
                raise LedgerError(
                    f"cannot lock ledger {self.path}: {exc}") \
                    from exc
            yield
            return
        with os.fdopen(fd, "r+", encoding="utf-8", newline="\n") as lock:
            flock_exclusive(lock)
            yield

    def _write_anchor(self, count, head):
        body = {"v": 1, "count": count, "head": head,
                "log": self.path.name}
        doc = dict(body, seal=hmac_seal(
            self._key, "ledger-anchor", body))
        self.anchor_path.parent.mkdir(parents=True, exist_ok=True)
        # Unique tmp + O_NOFOLLOW: a planted symlink at a
        # predictable .tmp path must not redirect the write.
        tmp = pathlib.Path(
            f"{self.anchor_path}.tmp.{os.getpid()}."
            f"{threading.get_ident()}")
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(doc, sort_keys=True))
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(self.anchor_path)
        try:  # durability of the rename itself, best effort
            dir_fd = os.open(self.anchor_path.parent, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass

    def _anchor_ok(self, entries):
        if entries is None or self._key is None:
            return False
        if not self.anchor_path.exists():
            # Missing anchor is refused outright (lane A item 4):
            # never migrated, never re-anchored, even for an
            # empty log. Genesis is written only at creation,
            # when no log file existed at all.
            return False
        try:
            doc = json.loads(self.anchor_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError, OSError):
            return False
        if not isinstance(doc, dict):
            return False
        body = {k: doc.get(k) for k in ("v", "count", "head", "log")}
        if not hmac_verify(self._key, "ledger-anchor", body,
                           doc.get("seal")):
            return False
        head = entries[-1].get("hash") if entries else GENESIS
        return body["count"] == len(entries) and body["head"] == head

    def anchor(self):
        """Current anchor state, for external pinning/reporting."""
        entries = self._safe_entries()
        return {"count": len(entries) if entries is not None else None,
                "head": (entries[-1].get("hash")
                         if entries else GENESIS),
                "anchor_path": str(self.anchor_path),
                "anchored": self._anchor_ok(entries)}

    def recover_anchor(self, actor, provenance=None, reason=""):
        """Human recovery for crash-between-append-and-anchor.

        Only when the chain itself verifies and the anchor is
        BEHIND the log (never ahead = truncation, which stays
        refused). Re-anchors, then records the recovery as a
        ledger event so the gap is audited, not erased.
        """
        from .authority import is_human
        if not is_human(provenance, "ledger_recovery",
                        target=self.anchor_path.name,
                        payload={"actor": actor, "reason": reason}):
            raise LedgerError(
                "human authority stamp required for ledger recovery")
        if not str(actor or "").strip() or not str(reason or "").strip():
            raise LedgerError("actor and reason are required")
        # One locked transaction, same as append: a missing
        # anchor is unreadable here and stays refused -- recovery
        # is only for an anchor that exists, seal-verifies, and
        # is exactly behind a fully verified chain (its head a
        # true chain prefix). A forged anchor with a lowered
        # count used to pass the count check alone.
        with self._locked():
            entries = self.log.chain_entries()
            if entries is None:
                raise LedgerError(
                    "chain does not verify; no recovery")
            if self._anchor_ok(entries) \
                    and self.log.verify():
                return {"recovered": False,
                        "reason": "anchor already ok"}
            if self._key is None \
                    or not self.anchor_path.exists():
                raise LedgerError(
                    "anchor missing or no HMAC key; recovery "
                    "refused (deletion has no prefix evidence)")
            try:
                doc = json.loads(self.anchor_path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError,
                    OSError) as exc:
                raise LedgerError(
                    f"anchor unreadable; recovery refused: "
                    f"{exc}") from exc
            if not isinstance(doc, dict):
                raise LedgerError(
                    "anchor corrupt; recovery refused")
            body = {k: doc.get(k)
                    for k in ("v", "count", "head", "log")}
            if not hmac_verify(self._key, "ledger-anchor",
                               body, doc.get("seal")):
                raise LedgerError(
                    "anchor seal mismatch (forged anchor); "
                    "recovery refused")
            anchored_count = body["count"]
            if isinstance(anchored_count, bool) \
                    or not isinstance(anchored_count, int) \
                    or anchored_count < 0 \
                    or anchored_count > len(entries):
                raise LedgerError(
                    "anchor ahead of log (truncation?); "
                    "recovery refused")
            prefix_head = entries[anchored_count - 1]["hash"] \
                if anchored_count else GENESIS
            if body["head"] != prefix_head:
                raise LedgerError(
                    "anchor head is not a chain prefix; "
                    "recovery refused")
            log_state, _log_anchor = self.log.anchor_state(
                entries)
            if entries and log_state == "refused":
                raise LedgerError(
                    "log anchor missing, forged, ahead, or "
                    "non-prefix; recovery refused")
            if log_state == "behind":
                self.log.recover_anchor()
            head = entries[-1]["hash"] if entries else GENESIS
            self._write_anchor(len(entries), head)
            self._append_locked(
                "ledger_anchor_recovered", "recovery",
                actor=actor, reason=reason,
                anchored_count=anchored_count,
                recovered_count=len(entries))
            return {"recovered": True,
                    "from_count": anchored_count,
                    "to_count": len(entries)}

    # -- append (the only write path) ---------------------------------
    _RESERVED_EVENTS = ("trajectory_started", "step_outcome",
                        "trajectory_finished", "lesson_recorded")

    def record(self, event, trajectory_id, ts=None, **detail):
        # v0.6.9 lane D: reserved outcome events enter only via
        # the typed methods below (outcome validation, signature
        # derivation, lifecycle checks). A generic record() with
        # a reserved name used to mint a step_outcome with a
        # fabricated signature/outcome the views then trusted.
        if event in self._RESERVED_EVENTS:
            raise LedgerError(
                f"{event} is a reserved ledger event; use the "
                "typed method so outcome/signature/lifecycle "
                "validation cannot be bypassed")
        return self._append(event, trajectory_id, ts=ts, **detail)

    def _append(self, event, trajectory_id, ts=None, **detail):
        # Append + anchor update as one locked transaction
        # (lane A item 4): concurrent writers can no longer
        # interleave verify/append/anchor and leave the anchor
        # behind or overwritten by a stale count.
        with self._locked():
            return self._append_locked(event, trajectory_id,
                                       ts=ts, **detail)

    def _append_locked(self, event, trajectory_id, ts=None,
                       **detail):
        if not str(trajectory_id or "").strip():
            raise LedgerError("trajectory_id is required")
        # D-11: bound the effective timestamp both ways. A
        # far-future ts (9999999999) used to brick every later
        # explicit-ts append as "backdated", while ts=None
        # appends bypassed monotonicity entirely. Simulated-time
        # callers get a generous future allowance; absurd future
        # and any effective-ts regression are refused.
        effective_ts = ts if ts is not None else time.time()
        if isinstance(effective_ts, bool) \
                or not isinstance(effective_ts, (int, float)) \
                or not math.isfinite(effective_ts):
            raise LedgerError("ts must be a finite timestamp")
        if effective_ts > time.time() + 366 * 86400:
            raise LedgerError(
                "ledger ts is implausibly far in the future; "
                "refusing to brick append-only time")
        entries = self._safe_entries()
        if entries and effective_ts < entries[-1].get(
                "ts", effective_ts):
            raise LedgerError(
                "backdated ledger entry refused: ts precedes "
                "the last entry (append-only time)")
        ts = effective_ts
        if not self._verify_locked():
            raise LedgerError(
                "ledger does not verify (chain/anchor mismatch: "
                "tamper or tail truncation); refusing to append "
                "and re-anchor it")
        detail = dict(detail)
        detail["trajectory_id"] = trajectory_id
        # D-11: the ledger proves the log was not edited, not
        # that outcomes happened; label caller-asserted outcomes.
        # v0.6.9 lane D: forced, not setdefault -- a caller
        # passing outcome_authority="human-verified" used to
        # dress its own assertion in verified clothing. The
        # stored key is outcome_label: "outcome_authority"
        # contains the log redactor's "auth" substring, so the
        # D-11 label was being stored as "[redacted]".
        detail.pop("outcome_authority", None)
        detail["outcome_label"] = "caller-asserted"
        record = self.log.append(event, detail, ts=ts)
        count = len(self._safe_entries() or [])
        self._write_anchor(count, record["hash"])
        return record

    def _trajectory_events(self, trajectory_id):
        return [e["event"] for e in (self._safe_entries() or [])
                if (e.get("detail") or {}).get("trajectory_id")
                == trajectory_id
                and e.get("event") in ("trajectory_started",
                                       "trajectory_finished")]

    def trajectory_started(self, trajectory_id, goal, ts=None):
        if not str(goal or "").strip():
            raise LedgerError("trajectory goal is required")
        # v0.6.9 lane D: one start, one finish per trajectory.
        # A second start/finish used to rewrite the derived
        # view (finish failure, then finish success flipped the
        # reported outcome -- append-only log, mutable verdict).
        if "trajectory_started" in self._trajectory_events(
                trajectory_id):
            raise LedgerError(
                f"trajectory {trajectory_id!r} already started; "
                "a second start would rewrite its history")
        return self._append("trajectory_started", trajectory_id,
                            ts=ts, goal=goal)

    def step_outcome(self, trajectory_id, step_key, action, outcome,
                     error=None, ts=None):
        if outcome not in OUTCOMES:
            raise LedgerError(f"outcome must be one of {OUTCOMES}")
        if not str(action or "").strip():
            raise LedgerError(
                "step action is required (an empty action "
                "signature collides with every other empty one)")
        # v0.7.0 lane C (P1-7): a step after the trajectory
        # verdict is locked inflates the step success rate
        # behind a finished outcome; refuse it. A step_key
        # re-recorded with a DIFFERENT outcome is a flip, not
        # a repeat (same-outcome repeats stay countable as
        # repeat mistakes). Steps for a never-started
        # trajectory remain recordable for legacy/replay
        # callers but are labelled orphan_steps in report().
        if "trajectory_finished" in self._trajectory_events(
                trajectory_id):
            raise LedgerError(
                f"trajectory {trajectory_id!r} already "
                "finished; step outcomes after the verdict "
                "would rewrite its step success rate")
        for entry in self._safe_entries() or []:
            detail = entry.get("detail") or {}
            if entry.get("event") == "step_outcome" \
                    and detail.get("trajectory_id") \
                    == trajectory_id \
                    and detail.get("step_key") == step_key \
                    and detail.get("outcome") != outcome:
                raise LedgerError(
                    f"step {step_key!r} already recorded as "
                    f"{detail.get('outcome')!r} for trajectory "
                    f"{trajectory_id!r}; a flipped outcome is "
                    "not a repeat")
        return self._append(
            "step_outcome", trajectory_id, ts=ts, step_key=step_key,
            action=action, action_sig=_sig(action), outcome=outcome,
            error=error, error_sig=_sig(error) if error else None)

    def trajectory_finished(self, trajectory_id, outcome, ts=None):
        if outcome not in OUTCOMES:
            raise LedgerError(f"outcome must be one of {OUTCOMES}")
        events = self._trajectory_events(trajectory_id)
        if "trajectory_started" not in events:
            raise LedgerError(
                f"trajectory {trajectory_id!r} never started; "
                "a finish without a start is not an outcome")
        if "trajectory_finished" in events:
            raise LedgerError(
                f"trajectory {trajectory_id!r} already finished; "
                "the recorded outcome cannot be re-decided")
        return self._append("trajectory_finished", trajectory_id,
                            ts=ts, outcome=outcome)

    def lesson_recorded(self, trajectory_id, action, error, lesson,
                        ts=None):
        """A lesson tied to a failure signature; later repeats of the
        same signature count as repeat-after-lesson."""
        if not str(action or "").strip() \
                or not str(error or "").strip() \
                or not str(lesson or "").strip():
            raise LedgerError(
                "lesson needs action, error and lesson text")
        return self._append(
            "lesson_recorded", trajectory_id, ts=ts,
            action_sig=_sig(action), error_sig=_sig(error),
            lesson=lesson)

    def collapse(self, *args, **kwargs):
        raise LedgerError(
            "outcome evidence cannot be collapsed: the ledger is "
            "append-only; derive views at query time instead")

    def verify(self):
        # Serialized with append transactions so a verify racing
        # a legitimate append cannot observe the log ahead of
        # its anchor and report a false tamper.
        with self._locked(required=False):
            return self._verify_locked()

    def _verify_locked(self):
        entries = self._safe_entries()
        if entries is None:
            return False
        try:
            if not self.log.verify():
                return False
        except (ValueError, UnicodeDecodeError, OSError):
            return False
        return self._anchor_ok(entries)

    def entries(self):
        return self.log.entries()

    # -- derived views (SQLite rebuilt from the raw log) --------------
    def _views(self):
        db = sqlite3.connect(":memory:")
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE steps (
            trajectory_id TEXT, step_key TEXT, action TEXT,
            action_sig TEXT, outcome TEXT, error TEXT,
            error_sig TEXT, ts REAL)""")
        db.execute("""CREATE TABLE lessons (
            trajectory_id TEXT, action_sig TEXT, error_sig TEXT,
            lesson TEXT, ts REAL)""")
        db.execute("""CREATE TABLE trajectories (
            trajectory_id TEXT, goal TEXT, outcome TEXT,
            started REAL, finished REAL)""")
        for rec in self.entries():
            d, ts = rec["detail"], rec["ts"]
            if rec["event"] == "step_outcome":
                db.execute("INSERT INTO steps VALUES (?,?,?,?,?,?,?,?)",
                           (d["trajectory_id"], d.get("step_key"),
                            d.get("action"), d.get("action_sig"),
                            d.get("outcome"), d.get("error"),
                            d.get("error_sig"), ts))
            elif rec["event"] == "lesson_recorded":
                db.execute("INSERT INTO lessons VALUES (?,?,?,?,?)",
                           (d["trajectory_id"], d.get("action_sig"),
                            d.get("error_sig"), d.get("lesson"), ts))
            elif rec["event"] == "trajectory_started":
                db.execute("INSERT INTO trajectories VALUES (?,?,NULL,?,NULL)",
                           (d["trajectory_id"], d.get("goal"), ts))
            elif rec["event"] == "trajectory_finished":
                db.execute(
                    "UPDATE trajectories SET outcome=?, finished=? "
                    "WHERE trajectory_id=?",
                    (d.get("outcome"), ts, d["trajectory_id"]))
        return db

    def repeat_mistakes(self, min_failures=2):
        """Failure signatures that recurred, worst first."""
        # v0.6.9 lane D: min_failures=1 labelled a single
        # failure a "repeat mistake"; a repeat needs >= 2.
        if isinstance(min_failures, bool) \
                or not isinstance(min_failures, int) \
                or min_failures < 2:
            raise LedgerError("min_failures must be an int >= 2")
        db = self._views()
        try:
            return self._repeat_mistakes(db, min_failures)
        finally:
            db.close()

    def _repeat_mistakes(self, db, min_failures):
        rows = db.execute("""
            SELECT action, error, action_sig, error_sig,
                   COUNT(*) AS failures,
                   COUNT(DISTINCT trajectory_id) AS trajectories,
                   MIN(ts) AS first_ts, MAX(ts) AS last_ts
            FROM steps WHERE outcome='failure'
            GROUP BY action_sig, error_sig
            HAVING failures >= ? ORDER BY failures DESC, first_ts
        """, (min_failures,)).fetchall()
        repeats = []
        for row in rows:
            item = dict(row)
            lesson = db.execute(
                "SELECT MIN(ts) AS ts FROM lessons WHERE "
                "action_sig=? AND error_sig=?",
                (item["action_sig"], item["error_sig"])).fetchone()
            item["lesson_ts"] = lesson["ts"]
            item["repeat_after_lesson"] = 0
            if lesson["ts"] is not None:
                item["repeat_after_lesson"] = db.execute(
                    "SELECT COUNT(*) AS n FROM steps WHERE "
                    "outcome='failure' AND action_sig=? AND "
                    "error_sig=? AND ts > ?",
                    (item["action_sig"], item["error_sig"],
                     lesson["ts"])).fetchone()["n"]
            item["trajectory_ids"] = [r["trajectory_id"] for r in
                                      db.execute(
                "SELECT DISTINCT trajectory_id FROM steps WHERE "
                "outcome='failure' AND action_sig=? AND error_sig=? "
                "ORDER BY ts", (item["action_sig"], item["error_sig"]))]
            repeats.append(item)
        return repeats

    def report(self):
        db = self._views()
        try:
            return self._report(db)
        finally:
            db.close()

    def _report(self, db):
        totals = {r["outcome"]: r["n"] for r in db.execute(
            "SELECT outcome, COUNT(*) AS n FROM steps GROUP BY outcome")}
        traj = {r["outcome"]: r["n"] for r in db.execute(
            "SELECT outcome, COUNT(*) AS n FROM trajectories "
            "WHERE outcome IS NOT NULL GROUP BY outcome")}
        steps = sum(totals.values())
        started = {r["trajectory_id"] for r in db.execute(
            "SELECT trajectory_id FROM trajectories")}
        orphan_steps = sum(
            1 for r in db.execute(
                "SELECT trajectory_id FROM steps")
            if r["trajectory_id"] not in started)
        return {
            "orphan_steps": orphan_steps,
            "events": len(self.entries()),
            "chain_valid": self.verify(),
            "outcome_authority": "caller-asserted (chain proves "
                                 "the log was not edited, not "
                                 "that outcomes happened)",
            "anchor": self.anchor(),
            "steps": steps,
            "step_outcomes": totals,
            "step_success_rate": (round(totals.get("success", 0) / steps, 4)
                                  if steps else None),
            "trajectory_outcomes": traj,
            "repeat_mistakes": self.repeat_mistakes(),
        }

    def report_markdown(self):
        rep = self.report()
        lines = ["# Outcome ledger report", "",
                 f"- events (append-only): {rep['events']}",
                 f"- hash chain valid: {rep['chain_valid']}",
                 f"- steps: {rep['steps']} "
                 f"(success rate {rep['step_success_rate']})",
                 f"- trajectory outcomes: {rep['trajectory_outcomes']}",
                 "", "## Repeat mistakes"]
        if not rep["repeat_mistakes"]:
            lines.append("- none detected")
        for m in rep["repeat_mistakes"]:
            lines.append(
                f"- `{m['action']}` failed {m['failures']}x across "
                f"{m['trajectories']} trajectories "
                f"({m['error']}); repeat-after-lesson: "
                f"{m['repeat_after_lesson']}")
        return "\n".join(lines) + "\n"
