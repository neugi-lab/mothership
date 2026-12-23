"""Hash-chained append-only log shared by the organism stores.

Every organism state change (memory added/superseded/archived/deleted,
skill proposed/promoted/demoted, session event, evolution cycle) lands
in one of these logs so the user can audit exactly what the organism
did to itself, in order, with tamper evidence. Secret-looking values
are redacted before writing; the log never carries credentials.
"""
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import hashlib
import os
import hmac as _hmac
import json
import re
import pathlib
import time

_SECRET_KEYS = ("token", "secret", "password", "passwd",
                "api_key", "api-key", "apikey", "authorization",
                "credential", "private_key", "auth", "bearer",
                "cookie", "session_key")


_SECRET_VALUE_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{16,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|"
    r"github_pat_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z_\-]{20,}|"
    r"xox[baprs]-[A-Za-z0-9\-]{10,}|"
    # v0.6.3 P1: the whole PEM block, not just its header -- the
    # base64 body is the key and used to survive redaction.
    r"-----BEGIN [A-Z ]*PRIVATE KEY(?: BLOCK)?-----.*?"
    r"(?:-----END [A-Z ]*PRIVATE KEY(?: BLOCK)?-----|$)|"
    # v0.6.4 lane B: modern provider token shapes.
    r"glpat-[A-Za-z0-9_\-]{20,}|hf_[A-Za-z0-9]{30,}|"
    r"npm_[A-Za-z0-9]{30,}|ya29\.[A-Za-z0-9_\-]{20,}|"
    r"pypi-[A-Za-z0-9_\-]{20,}|"
    r"Bearer\s+[A-Za-z0-9._\-]{16,}|"
    r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\."
    r"[A-Za-z0-9_\-]{5,}|"
    r"(?i:password|api[_-]?key|secret|token)\s*[:=]\s*\S+)",
    re.DOTALL)


def redact(value):
    if isinstance(value, dict):
        return {k: ("[redacted]" if isinstance(k, str) and any(
                        s in k.lower() for s in _SECRET_KEYS)
                    else redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return [redact(v) for v in sorted(value, key=repr)]
    if isinstance(value, str) and _SECRET_VALUE_RE.search(value):
        return _SECRET_VALUE_RE.sub("[redacted]", value)
    return value


class HashChainLog:
    def __init__(self, path, seal_key=None):
        """``seal_key`` (bytes, >=16) HMAC-seals every record
        (v0.5.8 P1-1): a plain hash chain is forgeable by anyone
        who can write the file; a sealed chain is not, without
        the key. Sealed logs refuse unsealed records on verify."""
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.seal_key = bytes(seal_key) if seal_key else None
        if self.seal_key is not None and len(self.seal_key) < 16:
            raise ValueError("seal_key must be >= 16 bytes")
        self._prev = "0" * 64
        # (size, mtime_ns, anchor head/count) of the last state
        # this instance fully verified or wrote (C-29): append
        # re-verifies in full only when the file changed under
        # it, instead of O(n) verify + O(n) count per append.
        self._verified_stamp = None
        self._count_cached = 0
        if self.path.exists():
            last = self._last_line()
            if last:
                try:
                    self._prev = json.loads(last)["hash"]
                except (ValueError, KeyError, TypeError):
                    pass  # corrupt tail: verify() fails closed

    def _last_line(self):
        # Tail read: only the final record, not the whole log.
        try:
            with open(self.path, "rb") as handle:
                handle.seek(0, 2)
                size = handle.tell()
                handle.seek(max(0, size - 65536))
                tail = handle.read().decode(
                    "utf-8", "replace").splitlines()
        except OSError:
            return None
        lines = [ln for ln in tail if ln.strip()]
        return lines[-1] if lines else None

    def _stamp(self):
        try:
            stat = self.path.stat()
            anchor = json.loads(self.path.with_suffix(
                self.path.suffix + ".anchor").read_text(encoding="utf-8"))
            return (stat.st_size, stat.st_mtime_ns,
                    anchor.get("head"), anchor.get("count"))
        except (OSError, ValueError):
            return None

    def append(self, event, detail=None, ts=None):
        # Reload head under lock: two live instances must not fork
        # the chain from a stale cached prev (P1-1/P1-7).
        lock_path = self.path.with_suffix(
            self.path.suffix + ".lock")
        # O_NOFOLLOW: a planted symlink must not truncate its
        # target (v0.5.9 P1-9). Mode 600 on lock and log.
        fd = os.open(lock_path,
                     os.O_RDWR | os.O_CREAT | O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+", encoding="utf-8", newline="\n") as lock:
            flock_exclusive(lock)
            return self._append_locked(event, detail, ts)

    def _append_locked(self, event, detail=None, ts=None):
        # Fail-closed history (v0.6.0 lane C, C-07): never append
        # onto a truncated / anchor-less / tampered chain -- the
        # fresh anchor written below would launder the truncation
        # into a valid-looking log. A brand-new log (no file, no
        # anchor) is the only unverified state append may start.
        anchor_path = self.path.with_suffix(
            self.path.suffix + ".anchor")
        if self.path.exists() or anchor_path.exists():
            stamp = self._stamp()
            if stamp is None or stamp != self._verified_stamp:
                if not self.verify():
                    raise ValueError(
                        f"hash-chain log {self.path} does not "
                        "verify (truncated, anchor missing, or "
                        "tampered); refusing to append onto "
                        "broken history")
            # else: unchanged since this instance verified/wrote
            # it — the chain state is already proven (C-29).
        if self.path.exists():
            last = self._last_line()
            if last:
                try:
                    self._prev = json.loads(last)["hash"]
                except (ValueError, KeyError, TypeError):
                    pass  # corrupt tail: verify() fails closed
        record = {
            "ts": round(ts if ts is not None else time.time(), 3),
            "event": event,
            "detail": redact(detail or {}),
            "prev": self._prev,
        }
        record["hash"] = hashlib.sha256(json.dumps(
            record, sort_keys=True).encode()).hexdigest()
        if self.seal_key is not None:
            record["hmac"] = _hmac.new(
                self.seal_key, json.dumps(
                    {"domain": "hash-chain-log", "body": record},
                    sort_keys=True).encode(),
                hashlib.sha256).hexdigest()
        fd = os.open(self.path,
                     os.O_WRONLY | os.O_CREAT | os.O_APPEND
                     | O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        self._prev = record["hash"]
        # Anchor head+count beside the log so tail truncation is
        # detectable by verify() (v0.5.9 P1-9). The anchor itself
        # is only as trustworthy as the directory; sealed logs
        # additionally HMAC every record. A crash between the
        # fsynced append above and this anchor write leaves the
        # anchor exactly behind a valid chain: recover_anchor()
        # is the explicit, authorized way back (never load).
        self._write_anchor(record["hash"],
                           self._count_cached + 1)
        self._verified_stamp = self._stamp()
        return record

    def _anchor_path(self):
        return self.path.with_suffix(
            self.path.suffix + ".anchor")

    def _write_anchor(self, head, count):
        anchor = {"head": head, "count": count}
        if self.seal_key is not None:
            anchor["hmac"] = _hmac.new(
                self.seal_key, json.dumps(
                    {"domain": "hash-chain-anchor",
                     "body": {k: anchor[k]
                              for k in ("head", "count")}},
                    sort_keys=True).encode(),
                hashlib.sha256).hexdigest()
        anchor_path = self._anchor_path()
        tmp = anchor_path.with_suffix(".anchor.tmp")
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        _fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                      | O_NOFOLLOW, 0o600)
        with os.fdopen(_fd, "w", encoding="utf-8", newline="\n") as _h:
            _h.write(json.dumps(anchor))
            _h.flush()
            os.fsync(_h.fileno())
        os.replace(tmp, anchor_path)
        self._count_cached = count
        return anchor

    def _count(self):
        if not self.path.exists():
            return 0
        return sum(1 for ln in self.path.read_text(
            encoding="utf-8").splitlines()
                   if ln.strip())

    def entries(self):
        if not self.path.exists():
            return []
        return [json.loads(ln) for ln in
                self.path.read_text(
                    encoding="utf-8").splitlines() if ln.strip()]

    def chain_entries(self):
        """Entries iff the hash chain itself recomputes exactly
        (prev links, record hashes, record HMACs), ignoring the
        anchor; None on any break or unreadable line. This is
        the evidence recover_anchor() stands on: a crash after
        append leaves a valid chain with a behind anchor, while
        an edited interior breaks the chain itself."""
        if not self.path.exists():
            return []
        try:
            entries = self.entries()
        except (ValueError, UnicodeDecodeError, OSError):
            return None
        prev = "0" * 64
        for record in entries:
            if not isinstance(record, dict) \
                    or record.get("prev") != prev:
                return None
            digest = hashlib.sha256(json.dumps(
                {k: v for k, v in record.items()
                 if k not in ("hash", "hmac")},
                sort_keys=True).encode()).hexdigest()
            if digest != record.get("hash"):
                return None
            if self.seal_key is not None:
                body = {k: v for k, v in record.items()
                        if k != "hmac"}
                expected = _hmac.new(
                    self.seal_key, json.dumps(
                        {"domain": "hash-chain-log", "body": body},
                        sort_keys=True).encode(),
                    hashlib.sha256).hexdigest()
                if not _hmac.compare_digest(
                        str(record.get("hmac") or ""), expected):
                    return None
            prev = record["hash"]
        return entries

    def anchor_state(self, entries):
        """``exact`` | ``behind`` | ``refused`` for the on-disk
        anchor against a chain-verified ``entries`` list.

        ``behind`` is the one recoverable shape: the anchor
        exists, its seal (when sealed) verifies, its count is
        strictly below the chain length, and its head is
        exactly the hash at that position in the chain (a true
        prefix, so the tail is appends the anchor never saw,
        not a rewritten history). Missing/corrupt/forged
        anchors, an anchor ahead of the chain (truncation),
        and a non-prefix head are all ``refused``: deleting or
        forging the anchor must never become recoverable."""
        anchor_path = self._anchor_path()
        if not anchor_path.exists():
            return "refused", None
        try:
            anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError, OSError):
            return "refused", None
        if not isinstance(anchor, dict):
            return "refused", None
        count, head = anchor.get("count"), anchor.get("head")
        if isinstance(count, bool) \
                or not isinstance(count, int) or count < 0 \
                or not isinstance(head, str):
            return "refused", None
        if self.seal_key is not None:
            expected = _hmac.new(
                self.seal_key, json.dumps(
                    {"domain": "hash-chain-anchor",
                     "body": {"head": head, "count": count}},
                    sort_keys=True).encode(),
                hashlib.sha256).hexdigest()
            if not _hmac.compare_digest(
                    str(anchor.get("hmac") or ""), expected):
                return "refused", None
        if count > len(entries):
            return "refused", anchor
        prefix_head = entries[count - 1].get("hash") \
            if count else "0" * 64
        if head != prefix_head:
            return "refused", anchor
        return ("exact" if count == len(entries)
                else "behind"), anchor

    def recover_anchor(self):
        """Re-anchor a crash-behind log to its verified tail.

        Caller must already hold authorization (human stamp at
        the JsonStore/ledger layer); this method only enforces
        the cryptographic shape. Raises ValueError, writing
        nothing, unless the chain verifies in full and the
        anchor is exactly behind it (see anchor_state). An
        already-exact anchor is a no-op. Returns
        {recovered, from_count, to_count}."""
        lock_path = self.path.with_suffix(
            self.path.suffix + ".lock")
        fd = os.open(lock_path,
                     os.O_RDWR | os.O_CREAT | O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+", encoding="utf-8", newline="\n") as lock:
            flock_exclusive(lock)
            entries = self.chain_entries()
            if entries is None or not entries:
                raise ValueError(
                    f"hash-chain log {self.path} does not "
                    "verify; anchor recovery refused")
            state, anchor = self.anchor_state(entries)
            if state == "exact":
                self._count_cached = len(entries)
                self._verified_stamp = self._stamp()
                return {"recovered": False,
                        "from_count": len(entries),
                        "to_count": len(entries)}
            if state != "behind":
                raise ValueError(
                    f"hash-chain log {self.path} anchor is "
                    "missing, forged, ahead of the chain, or "
                    "not a chain prefix; anchor recovery "
                    "refused")
            self._write_anchor(entries[-1]["hash"],
                               len(entries))
            self._prev = entries[-1]["hash"]
            self._verified_stamp = self._stamp()
            return {"recovered": True,
                    "from_count": anchor["count"],
                    "to_count": len(entries)}

    def verify(self):
        # Anchor is mandatory once a log exists (v0.6.0 lane C,
        # C-07): previously truncating the log to zero entries, or
        # truncating the tail and deleting the anchor, verified
        # True. Only a log that never existed (no file, no anchor)
        # verifies as fresh/empty. A crash-behind anchor also
        # verifies False here: load never auto-recovers, the
        # explicit recover_anchor() path does.
        anchor_path = self._anchor_path()
        if not self.path.exists() and not anchor_path.exists():
            return True
        if not self.path.exists() or not anchor_path.exists():
            return False
        entries = self.chain_entries()
        if not entries:
            return False
        state, _anchor = self.anchor_state(entries)
        if state != "exact":
            return False
        self._count_cached = len(entries)
        self._verified_stamp = self._stamp()
        return True
