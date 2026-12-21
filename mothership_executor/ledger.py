"""Outcome ledger: append-only sqlite storage for executor outcomes.

NeuGI MotherShip v0.5.0, executor lane (product spec
). Every privileged-action decision and every
execution outcome can be recorded here so the swarm's blackboard
claims are backed by tamper-evident evidence, not just narration.

Design (stdlib-only):
- One sqlite file, WAL journal, synchronous=FULL: a recorded outcome
  survives a crash of the harness process.
- Append-only enforced in the database itself: BEFORE UPDATE and
  BEFORE DELETE triggers RAISE(ABORT). There is no update/delete API.
- Hash chain: entry_hash = sha256(prev_hash || canonical_json(entry)).
  verify_chain() recomputes the whole chain; editing history (even
  after dropping the triggers) breaks verification at the edited row.
- Detail payloads are redacted (secret/token/password-ish keys) and
  size-capped before storage: the ledger must never become a secret
  store or an unbounded blob sink.

Honest bound: this is tamper-EVIDENT, not tamper-proof. A same-uid
attacker who can write the sqlite file can rewrite the whole chain
from genesis; the chain only proves integrity against partial edits
and accidental corruption. Anchoring the head hash somewhere the
executor cannot write (board post, signed checkpoint) is the
caller's job -- head_hash() exists for exactly that.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sqlite3
import tempfile
import threading
import weakref
from datetime import datetime, timezone
from pathlib import Path

GENESIS_HASH = "0" * 64
_MAX_DETAIL_BYTES = 8192
_SECRET_KEY_RE = re.compile(
    r"(secret|token|password|passwd|api[_-]?key|credential|private|auth)",
    re.IGNORECASE)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS outcomes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_utc TEXT NOT NULL,
    task_id TEXT NOT NULL,
    principal TEXT NOT NULL,
    provenance TEXT NOT NULL,
    op TEXT NOT NULL,
    action_class TEXT NOT NULL,
    status TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    evidence_sha256 TEXT,
    prev_hash TEXT NOT NULL,
    entry_hash TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_outcomes_task ON outcomes(task_id);
CREATE INDEX IF NOT EXISTS idx_outcomes_status ON outcomes(status);
CREATE TRIGGER IF NOT EXISTS outcomes_no_update
BEFORE UPDATE ON outcomes
BEGIN SELECT RAISE(ABORT, 'outcome ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS outcomes_no_delete
BEFORE DELETE ON outcomes
BEGIN SELECT RAISE(ABORT, 'outcome ledger is append-only'); END;
"""


_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|"
    r"xox[baprs]-[A-Za-z0-9\-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"Bearer\s+[A-Za-z0-9._\-]{16,})")


def _redact(value):
    if isinstance(value, dict):
        return {k: ("[redacted]" if _SECRET_KEY_RE.search(str(k))
                    else _redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return _SECRET_VALUE_RE.sub("[redacted]", value)
    return value


def _canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str)


class LedgerError(RuntimeError):
    pass


class OutcomeLedger:
    """Append-only, hash-chained record of decisions and outcomes."""

    def __init__(self, path):
        self.path = Path(path)
        if str(path) != ":memory:":
            if self.path.is_symlink():
                raise ValueError(
                    "ledger path is a symlink; refusing to "
                    "open a database through a link")
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # R4: isolation_level=None puts transaction control in our
        # hands; record() takes BEGIN IMMEDIATE so the prev-hash
        # read, the insert and the anchor write are serialized
        # across PROCESSES, not just threads of this instance.
        # busy_timeout makes a contending writer wait for the lock
        # instead of failing with "database is locked".
        self._db = sqlite3.connect(str(path), check_same_thread=False,
                                   isolation_level=None, timeout=30.0)
        self._db.row_factory = sqlite3.Row
        self._closed = False
        # WinError 32 hygiene (reaudit v0.10.14): an open
        # sqlite handle blocks deleting/moving the file on
        # Windows. Explicit close() is the contract; this
        # finalizer is the safety net for owners dropped
        # without close (failed __init__, leaked test app,
        # interpreter exit), closing before a surrounding
        # TemporaryDirectory finalizer registered earlier.
        self._finalizer = weakref.finalize(
            self, self._db.close)
        try:
            self._init_schema(path)
        except BaseException:
            self.close()
            raise

    def _init_schema(self, path):
        self._db.execute("PRAGMA busy_timeout=30000")
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(_SCHEMA)
        self._anchor_path = None if str(path) == ":memory:" else \
            Path(str(self.path) + ".anchor.json")
        if self._anchor_path is not None \
                and not self._anchor_path.exists():
            # Genesis anchor under the same write lock: two first
            # openers must not both write it (last-writer-wins).
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if not self._anchor_path.exists():
                    self._write_anchor()
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    # -- writing ------------------------------------------------------
    def _anchor_key(self, create=False):
        from mothership_trust.firewall import store_hmac_key
        return store_hmac_key(self.path, create=create)

    def _write_anchor(self):
        if self._anchor_path is None:
            return
        from mothership_trust.firewall import hmac_seal
        body = {"kind": "executor_ledger", "count": self.count(),
                "head": self.head_hash()}
        body["anchor_hmac"] = hmac_seal(
            self._anchor_key(create=True), "executor-ledger-anchor",
            body)
        # Savant run1 P1: predictable "<anchor>.tmp" opened
        # O_TRUNC without O_NOFOLLOW let a planted symlink
        # truncate/overwrite its target with anchor JSON.
        # mkstemp is random + O_EXCL, replace swaps the
        # anchor name itself, never a link target.
        fd, tmp = tempfile.mkstemp(
            dir=str(self._anchor_path.parent),
            prefix=self._anchor_path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                if hasattr(os, "fchmod"):  # absent on Windows
                    os.fchmod(handle.fileno(), 0o600)
                handle.write(json.dumps(body, sort_keys=True))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self._anchor_path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _anchor_ok(self):
        if self._anchor_path is None:
            return True
        if not self._anchor_path.exists():
            return self.count() == 0
        from mothership_trust.firewall import hmac_verify
        try:
            anchor = json.loads(self._anchor_path.read_text(encoding="utf-8"))
            key = self._anchor_key(create=False)
        except Exception:
            return False
        body = {k: v for k, v in anchor.items()
                if k != "anchor_hmac"}
        return bool(key) and hmac_verify(
            key, "executor-ledger-anchor", body,
            anchor.get("anchor_hmac")) \
            and anchor.get("count") == self.count() \
            and anchor.get("head") == self.head_hash()

    def record(self, *, task_id, op, action_class, status,
               principal, provenance,
               detail=None, evidence_sha256=None) -> dict:
        """Append one entry. Principal/provenance are required and
        explicit — no authority label by default (P1-7)."""
        if not str(principal or "").strip() \
                or not str(provenance or "").strip():
            raise LedgerError(
                "principal and provenance are required explicitly")
        detail = _redact(detail or {})
        detail_json = _canonical(detail)
        if len(detail_json.encode("utf-8")) > _MAX_DETAIL_BYTES:
            detail_json = _canonical({
                "truncated": True,
                "original_bytes": len(detail_json.encode("utf-8")),
                "head": detail_json[:1024],
            })
        ts = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        with self._lock:
            # R4: BEGIN IMMEDIATE takes the sqlite write lock
            # BEFORE reading prev_hash. Without it two processes
            # read the same prev and fork the chain; the anchor
            # file then races last-writer-wins outside any lock.
            self._db.execute("BEGIN IMMEDIATE")
            try:
                return self._record_locked(ts, task_id, op,
                                           action_class, status,
                                           principal, provenance,
                                           detail_json, evidence_sha256)
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def _record_locked(self, ts, task_id, op, action_class, status,
                       principal, provenance, detail_json,
                       evidence_sha256):
        """record() body; caller holds BEGIN IMMEDIATE. Commits."""
        if True:
            row = self._db.execute(
                "SELECT entry_hash FROM outcomes ORDER BY id DESC LIMIT 1"
            ).fetchone()
            prev_hash = row["entry_hash"] if row else GENESIS_HASH
            body = {
                "ts_utc": ts, "task_id": str(task_id),
                "principal": str(principal), "provenance": str(provenance),
                "op": str(op), "action_class": str(action_class),
                "status": str(status), "detail_json": detail_json,
                "evidence_sha256": evidence_sha256, "prev_hash": prev_hash,
            }
            entry_hash = hashlib.sha256(
                (prev_hash + _canonical(body)).encode("utf-8")).hexdigest()
            try:
                cur = self._db.execute(
                    "INSERT INTO outcomes (ts_utc, task_id, principal,"
                    " provenance, op, action_class, status, detail_json,"
                    " evidence_sha256, prev_hash, entry_hash)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (ts, body["task_id"], body["principal"],
                     body["provenance"], body["op"], body["action_class"],
                     body["status"], detail_json, evidence_sha256,
                     prev_hash, entry_hash))
            except sqlite3.Error as e:
                raise LedgerError(f"ledger record failed: {e}") from e
            # Anchor BEFORE commit, still under the write lock:
            # count()/head_hash() on this connection see the
            # uncommitted row, so the anchor names exactly the
            # head being committed, and no other process can
            # interleave an older anchor over it. Anchor failure
            # rolls the insert back with it (caller ROLLBACK).
            # Crash between anchor and commit leaves anchor ahead
            # of the db: verify_chain fails closed, never silently
            # accepts a shorter chain.
            self._write_anchor()
            self._db.execute("COMMIT")
            return {"id": cur.lastrowid, **body, "entry_hash": entry_hash,
                    "detail": json.loads(detail_json)}

    # -- reading --------------------------------------------------------
    def query(self, *, task_id=None, op=None, status=None,
              action_class=None, limit=100) -> list:
        clauses, params = [], []
        for col, val in (("task_id", task_id), ("op", op),
                         ("status", status), ("action_class", action_class)):
            if val is not None:
                clauses.append(f"{col} = ?")
                params.append(val)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self._db.execute(
            f"SELECT * FROM outcomes {where} ORDER BY id ASC LIMIT ?",
            (*params, int(limit))).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["detail"] = json.loads(d.pop("detail_json"))
            out.append(d)
        return out

    def count(self) -> int:
        return self._db.execute(
            "SELECT COUNT(*) AS n FROM outcomes").fetchone()["n"]

    def head_hash(self) -> str:
        row = self._db.execute(
            "SELECT entry_hash FROM outcomes ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return row["entry_hash"] if row else GENESIS_HASH

    def verify_chain(self) -> tuple:
        """Recompute the hash chain. Returns (ok, first_bad_id|None)."""
        prev = GENESIS_HASH
        rows = self._db.execute(
            "SELECT * FROM outcomes ORDER BY id ASC").fetchall()
        for r in rows:
            if r["prev_hash"] != prev:
                return (False, r["id"])
            body = {k: r[k] for k in (
                "ts_utc", "task_id", "principal", "provenance", "op",
                "action_class", "status", "detail_json",
                "evidence_sha256", "prev_hash")}
            expect = hashlib.sha256(
                (prev + _canonical(body)).encode("utf-8")).hexdigest()
            if expect != r["entry_hash"]:
                return (False, r["id"])
            prev = r["entry_hash"]
        if not self._anchor_ok():
            # Tail truncation (trigger dropped + rows deleted)
            # leaves a valid shorter chain; anchor catches it.
            return (False, rows[-1]["id"] if rows else 0)
        return (True, None)

    def export_jsonl(self) -> str:
        lines = []
        for entry in self.query(limit=10 ** 9):
            lines.append(_canonical(entry))
        return "\n".join(lines) + ("\n" if lines else "")

    def close(self) -> None:
        """Idempotent; safe to call from any teardown."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._finalizer.detach()
            self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
