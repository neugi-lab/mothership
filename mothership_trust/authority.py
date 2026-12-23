"""HumanAuthority stamps (v0.5.4, audit P0-1).

Provenance is not a string a caller can claim. Every human gate in
the harness now requires a stamp minted by harness code that has
verified a human act (interactive CLI prompt / explicit flag /
verified channel identity): an HMAC-SHA256 over {scope, target,
payload_hash, actor, expires_at, nonce} under a harness-held key
(env ``NEUGI_HUMAN_AUTHORITY_KEY`` or a mode-0600 key file,
``NEUGI_HUMAN_AUTHORITY_KEY_FILE`` or ``~/.neugi/human-authority.key``).

A bare ``"human"`` string, a forged dict, an expired stamp, a stamp
minted for another scope/target/payload, or a replayed nonce all
fail closed. A nonce is spent globally, per stamp — not per
(nonce, scope) pair — so a wildcard stamp is single-use across
every gate, never reusable scope after scope (audit v0.5.5 P1-7).
Spent nonces are persisted (mode-0600 file beside the key file,
``NEUGI_HUMAN_AUTHORITY_SPENT_FILE`` overrides the path, entries
pruned at stamp expiry) under an inter-process file lock, so
single-use holds across CLI processes too, not just in-process
(audit v0.6.0 P1-5); a spent store that cannot be read, locked
or written fails closed rather than letting a replay through.
Scope ``"*"`` is a break-glass wildcard, default-denied at
both ends and bound to exactly one action: minting it requires
``break_glass=True`` plus an explicit ``bound_scope``, ``target``
and ``payload`` (see ``mint_break_glass_stamp``), verifying it
requires the operator opt-in ``NEUGI_ALLOW_WILDCARD_STAMP=1`` in
the environment and a gate that names that exact scope, target
and payload, its TTL is capped at 300 seconds at mint and at
verify, and every mint and every signature-valid presentation
is appended to a mode-0600 audit log
(``NEUGI_HUMAN_AUTHORITY_AUDIT_FILE`` overrides the path beside
the spent-nonce store); an audit log that cannot be written
fails closed. Binding is fail-closed for every stamp, wildcard
included: a gate that passes ``target``/``payload`` refuses a
stamp that does not carry that exact binding, and a wildcard
stamp presented at a gate that does not name the full action
(scope + target + payload) is refused rather than bypassing
the missing binding. The human path for gates whose payload is
constructed inside the gate is a bound stamp factory
(``bound_stamp_factory``): the gate presents the exact action,
the factory's approval callback decides, and only then is a
scoped, target/payload-bound stamp minted and verified.

Honest boundary: code running inside the harness process with read
access to the key file can mint stamps — the stamp separates
*data/model/tool text* from *harness-verified human acts*, it is not
a sandbox against the harness process itself. Key-file permissions
(mode 0600 on POSIX, no symlink) are enforced on read and
creation. On Windows (os.name == "nt") st_mode is synthesized
(0666 files / 0777 dirs) and carries no ACL information, so the
POSIX mode checks below are skipped there and the user-profile
ACL is the boundary; every other check stays fail-closed.
"""
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import hashlib
import hmac
import json
import math
import os
import pathlib
import secrets
import stat
import tempfile
import threading
import time

KEY_ENV = "NEUGI_HUMAN_AUTHORITY_KEY"
KEY_FILE_ENV = "NEUGI_HUMAN_AUTHORITY_KEY_FILE"
SPENT_FILE_ENV = "NEUGI_HUMAN_AUTHORITY_SPENT_FILE"
AUDIT_FILE_ENV = "NEUGI_HUMAN_AUTHORITY_AUDIT_FILE"
WILDCARD_OPT_IN_ENV = "NEUGI_ALLOW_WILDCARD_STAMP"
WILDCARD_SCOPE = "*"
WILDCARD_MAX_TTL_SECONDS = 300
_KIND = "human_authority"
_spent = {}  # nonce -> expires_at, consumed in-process
_spent_lock = threading.Lock()


class AuthorityError(ValueError):
    """A human-authority stamp was missing or invalid."""


def _key_path():
    raw = os.environ.get(KEY_FILE_ENV)
    if raw:
        return pathlib.Path(raw).expanduser()
    return pathlib.Path.home() / ".neugi" / "human-authority.key"


def _spent_path():
    raw = os.environ.get(SPENT_FILE_ENV)
    if raw:
        return pathlib.Path(raw).expanduser()
    if os.environ.get(KEY_FILE_ENV):
        return _key_path().with_name("human-authority-spent.json")
    return pathlib.Path.home() / ".neugi" / \
        "human-authority-spent.json"


def _audit_path():
    raw = os.environ.get(AUDIT_FILE_ENV)
    if raw:
        return pathlib.Path(raw).expanduser()
    return _spent_path().with_name("human-authority-audit.jsonl")


def _private_owner_ok(info):
    """Key/audit/spent files must belong to this euid.

    Mode 0600 alone does not stop a file planted by another
    local user in a shared directory from being trusted (or a
    pre-created audit/spent file from being followed). A root
    euid may read a file owned by anyone (root can anyway);
    a non-root euid requires exact ownership.
    """
    geteuid = getattr(os, "geteuid", None)
    if geteuid is None:
        return True
    euid = geteuid()
    return euid == 0 or info.st_uid == euid


def _ensure_authority_parent(path):
    """Create the authority state folder private (0700), and
    self-heal the default folder when an older build created
    it under a loose umask.

    Root cause of an environment-dependent approval failure:
    the key mint created ``~/.neugi`` with the ambient umask
    (0770 under umask 0007, 0775 under the common umask 0002),
    the first stamp verified because the spent store did not
    exist yet, and every later verify then failed closed on
    the group-writable parent. The user saw a misleading
    "needs your approval tap" for an approval just given.
    Creating with an explicit 0700 mode is umask-proof (umask
    only removes bits). A pre-existing default folder is
    tightened to 0700; a caller-chosen folder elsewhere is
    never chmodded, it stays fail-closed if too broad.
    """
    parent = path.parent
    if not parent.exists():
        parent.mkdir(parents=True, mode=0o700)
        return
    try:
        default_dir = pathlib.Path.home() / ".neugi"
        if (not parent.is_symlink()
                and parent.resolve() == default_dir.resolve()):
            mode = stat.S_IMODE(parent.lstat().st_mode)
            # nt: synthesized 0777, chmod cannot set an ACL; skip.
            if os.name != "nt" and mode & 0o077:
                os.chmod(parent, 0o700)
    except OSError:
        pass


def _parent_dir_ok(path):
    """Refuse authority state under a group/world-writable dir.

    A writable parent lets another local user replace the key,
    spent-nonce store or audit log between checks. The parent
    must exist, be a real directory (no symlink), and not be
    group- or world-writable.
    """
    parent = path.parent
    try:
        info = parent.lstat()
    except OSError:
        return False
    if parent.is_symlink() or not stat.S_ISDIR(info.st_mode):
        return False
    if os.name == "nt":
        # Synthesized 0777 would always fail 0o022; the
        # user-profile ACL, not st_mode, is the boundary.
        return True
    return not (stat.S_IMODE(info.st_mode) & 0o022)


def _audit_wildcard(event, actor, requested_scope, target,
                    expires_at, nonce, consume, bound_scope=None,
                    payload_hash=None):
    """Append one break-glass audit record; False fails closed.

    The record never carries the stamp or the full nonce (a
    SHA-256 prefix correlates mint and use without replay value).
    A symlinked, non-regular or broadly-readable audit file is
    refused rather than followed or widened.
    """
    path = _audit_path()
    lock_fd = None
    try:
        parent = path.parent
        _ensure_authority_parent(path)
        if path.is_symlink():
            return False
        if not _parent_dir_ok(path):
            return False
        if path.exists():
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                return False
            if os.name != "nt" and stat.S_IMODE(info.st_mode) & 0o077:
                return False
            if not _private_owner_ok(info):
                return False
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
        if hasattr(os, "O_NOFOLLOW"):
            flags |= O_NOFOLLOW
        lock_fd = os.open(
            path.with_name(path.name + ".lock"),
            os.O_RDWR | os.O_CREAT
            | O_NOFOLLOW,
            0o600)
        try:
            flock_exclusive(lock_fd)
        except ImportError:
            pass
        record = {
            "event": event, "ts": time.time(), "actor": actor,
            "requested_scope": requested_scope,
            "target": target, "expires_at": expires_at,
            "consume": bool(consume),
            "bound_scope": bound_scope,
            "payload_hash": payload_hash,
            "nonce_sha256": hashlib.sha256(
                str(nonce).encode()).hexdigest()[:16],
        }
        fd = os.open(path, flags, 0o600)
        try:
            fchmod_if_available(fd, 0o600)
            os.write(fd, (json.dumps(record, sort_keys=True)
                          + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        return True
    except (OSError, ValueError):
        return False
    finally:
        if lock_fd is not None:
            try:
                os.close(lock_fd)
            except OSError:
                pass


def _spend_nonce_persistent(nonce, expires_at, consume):
    """Check (and, when consuming, record) a spent nonce on disk.

    True only when the nonce was not already spent and — for a
    consuming verify — the spend is durably recorded before the
    gate opens. Any store problem (symlink, broad mode, corrupt
    JSON, unwritable directory) returns False: fail closed, a
    replay must never ride a broken store (P1-5).
    """
    path = _spent_path()
    lock_fd = None
    try:
        parent = path.parent
        _ensure_authority_parent(path)
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_NOFOLLOW"):
            flags |= O_NOFOLLOW
        lock_fd = os.open(
            path.with_name(path.name + ".lock"), flags, 0o600)
        try:
            flock_exclusive(lock_fd)
        except ImportError:  # non-POSIX: still persistent
            pass
        now = time.time()
        data = {}
        if path.exists() or path.is_symlink():
            # Regular file only (v0.6.9 lane A): a FIFO spent
            # store blocked read_text forever.
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                return False
            if not _private_owner_ok(info):
                return False
            if not _parent_dir_ok(path):
                return False
            mode = stat.S_IMODE(info.st_mode)
            if os.name != "nt" and mode & 0o077:
                return False
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not all(
                    isinstance(k, str)
                    and isinstance(v, (int, float))
                    and not isinstance(v, bool)
                    and math.isfinite(v)
                    for k, v in data.items()):
                return False
            data = {k: v for k, v in data.items() if v > now}
        if nonce in data:
            return False  # replay, possibly from another process
        if not consume:
            return True
        data[nonce] = expires_at
        fd, tmp = tempfile.mkstemp(
            dir=str(parent), prefix=path.name + ".", suffix=".tmp")
        try:
            try:
                fchmod_if_available(fd, 0o600)
                os.write(fd, json.dumps(
                    data, sort_keys=True).encode())
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        os.chmod(path, 0o600)
        return True
    except (OSError, ValueError):
        return False
    finally:
        if lock_fd is not None:
            try:
                os.close(lock_fd)  # releases the flock
            except OSError:
                pass


def _resolve_key(create=False):
    env = os.environ.get(KEY_ENV)
    if env:
        if len(env.encode()) < 16:
            raise AuthorityError(f"{KEY_ENV} too short (>=16 bytes)")
        return env.encode()
    path = _key_path()
    if path.exists() or path.is_symlink():
        # Regular file only (v0.6.9 lane A): FIFO blocked,
        # directory crashed with a raw OSError.
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise AuthorityError(
                "human-authority key file is not a regular file")
        mode = stat.S_IMODE(info.st_mode)
        if os.name != "nt" and mode & 0o077:
            raise AuthorityError(
                f"human-authority key file mode {mode:03o} is "
                "broader than 600; refusing")
        if not _private_owner_ok(info):
            raise AuthorityError(
                "human-authority key file is not owned by this "
                "user; refusing")
        if info.st_size > 4096:
            raise AuthorityError(
                "human-authority key file looks oversized")
        raw = path.read_bytes().strip()
        if len(raw) < 16:
            raise AuthorityError("human-authority key file too short")
        return raw
    if not create:
        return None
    _ensure_authority_parent(path)
    raw = secrets.token_hex(32).encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, raw + b"\n")
    finally:
        os.close(fd)
    return raw


def _typed(value):
    """Type-tagged canonical form: {1: "a"} and {"1": "a"}, 1 and
    1.0 and True, [1] and (1,) must not hash alike (P1-7)."""
    if value is None:
        return ["null"]
    if isinstance(value, bool):
        return ["bool", value]
    if isinstance(value, int):
        return ["int", str(value)]
    if isinstance(value, float):
        return ["float", value.hex()]
    if isinstance(value, str):
        return ["str", value]
    if isinstance(value, (bytes, bytearray)):
        return ["bytes", bytes(value).hex()]
    if isinstance(value, list):
        return ["list", [_typed(v) for v in value]]
    if isinstance(value, tuple):
        return ["tuple", [_typed(v) for v in value]]
    if isinstance(value, (set, frozenset)):
        return ["set", sorted((_typed(v) for v in value),
                               key=lambda v: json.dumps(v))]
    if isinstance(value, dict):
        pairs = [[_typed(k), _typed(v)] for k, v in value.items()]
        pairs.sort(key=lambda p: json.dumps(p[0], sort_keys=True))
        return ["dict", pairs]
    return ["obj", type(value).__qualname__, str(value)]


# Public alias: other digest sites (connector body hash, MCP
# approver digest) must use the same type-tagged canonical
# form, or {1,2} and "{1, 2}" hash alike (v0.6.8 lane A P3).
typed_canonical = _typed


def _payload_hash(payload):
    if payload is None:
        return None
    return hashlib.sha256(json.dumps(
        _typed(payload), sort_keys=True, ensure_ascii=False,
        separators=(",", ":")).encode()).hexdigest()


def _material(scope, target, payload_hash, actor, expires_at, nonce,
              break_glass=False, bound_scope=None):
    return {"v": 2, "kind": _KIND, "scope": scope, "target": target,
            "payload_hash": payload_hash, "actor": actor,
            "expires_at": expires_at, "nonce": nonce,
            "break_glass": bool(break_glass),
            "bound_scope": bound_scope}


def _seal(key, material):
    blob = json.dumps({"domain": "human-authority",
                       "body": material}, sort_keys=True,
                      ensure_ascii=False,
                      separators=(",", ":")).encode()
    return hmac.new(key, blob, hashlib.sha256).hexdigest()


def mint_human_stamp(scope, target=None, payload=None, actor="human",
                     ttl_seconds=300, ts=None, break_glass=False,
                     bound_scope=None):
    """Mint a stamp. Harness-only: call after a verified human act.

    ``scope`` is required and names the gate class (e.g.
    ``"approvals"``, ``"connector_grant"``). The wildcard scope
    ``"*"`` is break-glass for exactly one action: it requires
    ``break_glass=True`` and an explicit ``bound_scope`` (the one
    gate scope it may pass), ``target`` and ``payload`` (the one
    action it may authorize). An unbound or partially bound
    wildcard is refused at mint, capped at
    ``WILDCARD_MAX_TTL_SECONDS``, and audit-logged before the
    stamp is returned. Creating the key file (mode 0600)
    happens here, never on the verify path.
    """
    if not isinstance(scope, str) or not scope.strip():
        raise AuthorityError("stamp scope is required")
    if not isinstance(actor, str) or not actor.strip():
        raise AuthorityError("stamp actor is required")
    if target is not None and not isinstance(target, str):
        raise AuthorityError("stamp target must be a string")
    if not (isinstance(ttl_seconds, (int, float))
            and not isinstance(ttl_seconds, bool)
            and math.isfinite(ttl_seconds) and ttl_seconds > 0):
        raise AuthorityError("ttl_seconds must be positive finite")
    if scope == WILDCARD_SCOPE and break_glass is not True:
        raise AuthorityError(
            "wildcard stamp is break-glass only: pass "
            "break_glass=True explicitly or mint a scoped stamp")
    if break_glass is True and scope != WILDCARD_SCOPE:
        raise AuthorityError(
            "break_glass=True is only meaningful for the "
            "wildcard scope")
    if bound_scope is not None and scope != WILDCARD_SCOPE:
        raise AuthorityError(
            "bound_scope is only meaningful for the wildcard "
            "scope; mint a scoped stamp instead")
    if scope == WILDCARD_SCOPE:
        if not isinstance(bound_scope, str) \
                or not bound_scope.strip() \
                or bound_scope == WILDCARD_SCOPE:
            raise AuthorityError(
                "wildcard stamp must bind exactly one gate "
                "scope: pass bound_scope=<scope> (or use "
                "mint_break_glass_stamp)")
        if not isinstance(target, str) or not target:
            raise AuthorityError(
                "wildcard stamp must bind exactly one target: "
                "pass target=<action target>")
        if payload is None:
            raise AuthorityError(
                "wildcard stamp must bind exactly one payload: "
                "pass payload=<action payload>")
    if scope == WILDCARD_SCOPE and \
            ttl_seconds > WILDCARD_MAX_TTL_SECONDS:
        raise AuthorityError(
            "wildcard stamp TTL is capped at "
            f"{WILDCARD_MAX_TTL_SECONDS} seconds")
    key = _resolve_key(create=True)
    expires_at = (ts if ts is not None else time.time()) + ttl_seconds
    material = _material(scope, target, _payload_hash(payload),
                         actor, expires_at, secrets.token_hex(16),
                         break_glass=break_glass is True,
                         bound_scope=bound_scope)
    stamp = dict(material, stamp=_seal(key, material))
    if scope == WILDCARD_SCOPE and not _audit_wildcard(
            "wildcard_mint", actor, scope, target, expires_at,
            material["nonce"], consume=False,
            bound_scope=bound_scope,
            payload_hash=material["payload_hash"]):
        raise AuthorityError(
            "wildcard stamp refused: break-glass audit log "
            "could not be written (fail closed)")
    return stamp


def mint_break_glass_stamp(bound_scope, target, payload,
                           actor="human", ttl_seconds=300,
                           ts=None):
    """Mint a break-glass stamp bound to exactly one action.

    This is the only wildcard mint path: ``bound_scope`` is the
    one gate scope, ``target``/``payload`` the one action. The
    stamp is single-use, TTL-capped, audit-logged at mint and
    at verify, and honoured only when the operator has set
    ``NEUGI_ALLOW_WILDCARD_STAMP=1`` in the verifying process.
    A leaked stamp therefore authorizes at most that one
    already-named action, once, inside its TTL.
    """
    return mint_human_stamp(
        WILDCARD_SCOPE, target=target, payload=payload,
        actor=actor, ttl_seconds=ttl_seconds, ts=ts,
        break_glass=True, bound_scope=bound_scope)


class _BoundStampFactory:
    """Callable provenance: mint a bound stamp per presented action.

    Gates construct the exact (scope, target, payload) for the
    action they are about to perform and present it to the
    factory; the approval callback decides with that action in
    view; only on approval is a scoped stamp bound to exactly
    that action minted, and ``verify_human_stamp`` then checks
    the binding strictly. A factory is harness code, never
    data: JSON/model/tool text cannot supply one, and only
    factories built by ``bound_stamp_factory`` are invoked.
    """

    _neugi_bound_stamp_factory = True

    def __init__(self, actor, approve, ttl_seconds=300):
        self.actor = actor
        self.approve = approve
        self.ttl_seconds = ttl_seconds

    def __call__(self, scope=None, target=None, payload=None):
        if not isinstance(scope, str) or not scope \
                or scope == WILDCARD_SCOPE:
            return None
        try:
            approved = self.approve(scope, target, payload)
        except Exception:
            return None  # approval path error fails closed
        if approved is not True:
            return None
        stamp = mint_human_stamp(
            scope, target=target, payload=payload,
            actor=self.actor, ttl_seconds=self.ttl_seconds)
        # Factory mints are audited like break-glass mints: a
        # human approval that cannot be recorded does not open
        # the gate.
        if not _audit_wildcard(
                "factory_mint", self.actor, scope, target,
                stamp["expires_at"], stamp["nonce"],
                consume=False, bound_scope=scope,
                payload_hash=stamp["payload_hash"]):
            return None
        return stamp


def bound_stamp_factory(actor, approve, ttl_seconds=300):
    """Build a bound stamp factory (see _BoundStampFactory).

    ``approve(scope, target, payload)`` must return True only
    after a verified human act that saw that exact action
    (interactive prompt, verified channel button, test human).
    """
    if not isinstance(actor, str) or not actor.strip():
        raise AuthorityError("stamp factory actor is required")
    if not callable(approve):
        raise AuthorityError("stamp factory approve must be callable")
    return _BoundStampFactory(actor, approve, ttl_seconds)


def interactive_stamp_factory(actor="human", ttl_seconds=300,
                              input_fn=None, output_fn=None):
    """Bound stamp factory that prompts on the terminal per action.

    The prompt names the exact scope, target and payload; only
    typing ``approve`` mints the bound stamp. Anything else, EOF
    or a non-terminal stdin refuses (fail closed).
    """
    def approve(scope, target, payload):
        write = output_fn or (lambda text: print(text, flush=True))
        read = input_fn or input
        write("Human approval requested for exactly one action:")
        write(f"  scope:   {scope}")
        write(f"  target:  {target!r}")
        write("  payload: " + json.dumps(
            payload, sort_keys=True, ensure_ascii=False,
            default=repr)[:2000])
        try:
            answer = read("Type 'approve' to authorize: ")
        except (EOFError, KeyboardInterrupt):
            return False
        return isinstance(answer, str) \
            and answer.strip() == "approve"
    return bound_stamp_factory(actor, approve, ttl_seconds)


def verify_human_stamp(stamp, scope=None, target=None, payload=None,
                       ts=None, consume=True):
    """True only for a harness-minted, unexpired, in-scope stamp.

    ``stamp`` may be a bound stamp factory: it is invoked with
    the exact (scope, target, payload) this gate is checking,
    and the stamp it returns is then verified with the same
    strict binding as any presented stamp.
    """
    if getattr(stamp, "_neugi_bound_stamp_factory", False):
        stamp = stamp(scope=scope, target=target, payload=payload)
    if not isinstance(stamp, dict) or stamp.get("kind") != _KIND:
        return False  # bare "human" string is not authority
    expires_at = stamp.get("expires_at")
    if not (isinstance(expires_at, (int, float))
            and not isinstance(expires_at, bool)
            and math.isfinite(expires_at)):
        return False
    # Expiry is judged by the wall clock, never caller-supplied ts:
    # a past ts must not resurrect an expired stamp.
    if expires_at <= time.time():
        return False
    stamp_scope = stamp.get("scope")
    if not isinstance(stamp_scope, str) or not stamp_scope \
            or not isinstance(stamp.get("actor"), str) \
            or (stamp.get("target") is not None
                and not isinstance(stamp.get("target"), str)):
        return False
    if scope is not None and stamp_scope not in (scope, "*"):
        return False
    if stamp_scope == WILDCARD_SCOPE:
        # Default deny: a wildcard stamp is honoured only when
        # it was minted as explicit break-glass AND the operator
        # has opted in for this process. Either missing refuses,
        # however valid the signature is. The remaining lifetime
        # is capped too, so a long-lived wildcard minted before
        # the cap (or by another build) cannot ride along.
        if stamp.get("break_glass") is not True:
            return False
        if os.environ.get(WILDCARD_OPT_IN_ENV) != "1":
            return False
        if expires_at - time.time() > WILDCARD_MAX_TTL_SECONDS:
            return False
        # Bound to exactly one action, checked in full: the
        # gate must name the bound scope, target and payload,
        # and all three must match the mint-time binding. A
        # scope-only gate (target/payload not named) refuses a
        # wildcard stamp instead of letting it bypass the
        # binding the gate did not state.
        bound_scope = stamp.get("bound_scope")
        if not isinstance(bound_scope, str) \
                or bound_scope == WILDCARD_SCOPE \
                or scope != bound_scope:
            return False
        if target is None or payload is None:
            return False
        if stamp.get("target") != target:
            return False
        if not isinstance(stamp.get("payload_hash"), str) \
                or stamp["payload_hash"] != _payload_hash(payload):
            return False
    # Fail-closed binding (v0.6.8 lane A, audit A4): when the
    # gate names a target/payload, every stamp -- scoped or
    # wildcard break-glass -- must carry that exact binding.
    # A scope-only stamp (mint_human_stamp("vault")) used to
    # pass every vault gate for any key/action, and an unbound
    # wildcard used to bypass target/payload entirely; both
    # are refused now. Gates that pass no target/payload keep
    # accepting scope stamps (their binding, if any, is the
    # gate's own responsibility to pass), but never wildcard
    # stamps (checked above).
    if target is not None and stamp.get("target") != target:
        return False
    if payload is not None and (
            not isinstance(stamp.get("payload_hash"), str)
            or not stamp["payload_hash"]
            or stamp["payload_hash"] != _payload_hash(payload)):
        return False
    nonce = stamp.get("nonce")
    if not isinstance(nonce, str) or not nonce:
        return False
    try:
        key = _resolve_key(create=False)
    except AuthorityError:
        return False
    if key is None:
        return False
    material = _material(stamp_scope, stamp.get("target"),
                         stamp.get("payload_hash"),
                         stamp.get("actor"), expires_at, nonce,
                         break_glass=stamp.get("break_glass")
                         is True,
                         bound_scope=stamp.get("bound_scope"))
    if not hmac.compare_digest(str(stamp.get("stamp") or ""),
                               _seal(key, material)):
        return False
    if stamp_scope == WILDCARD_SCOPE and not _audit_wildcard(
            "wildcard_verify", stamp.get("actor"), scope, target,
            expires_at, nonce, consume=consume,
            bound_scope=stamp.get("bound_scope"),
            payload_hash=stamp.get("payload_hash")):
        return False  # unaudited break-glass use fails closed
    # Spent per nonce, globally (P1-7): a wildcard stamp used at
    # one gate is dead at every other gate too. The in-process
    # lock makes check-and-spend atomic under concurrent presses;
    # the persistent store (P1-5) makes it hold across processes
    # (every CLI invocation is a new process, so in-memory-only
    # single-use was replayable for the stamp's whole TTL).
    with _spent_lock:
        now = time.time()
        if _spent.get(nonce, 0) > now:
            return False  # replay, any scope
        if not _spend_nonce_persistent(nonce, expires_at, consume):
            return False
        if consume:
            if len(_spent) >= 512:
                # Amortized prune (audit #42): the file store
                # already pruned at expiry; memory must too.
                for old in [n for n, exp in _spent.items()
                            if exp <= now]:
                    del _spent[old]
            _spent[nonce] = expires_at
    return True


def is_human(provenance, scope=None, target=None, payload=None,
             ts=None, consume=True):
    return verify_human_stamp(provenance, scope=scope, target=target,
                              payload=payload, ts=ts, consume=consume)


def require_human(provenance, scope, target=None, payload=None,
                  ts=None):
    if not is_human(provenance, scope=scope, target=target,
                    payload=payload, ts=ts):
        raise AuthorityError(
            "human authority stamp required (a claimed 'human' "
            f"string is data, not authority) for scope {scope!r}")
    return True


def provenance_label(provenance):
    """Safe label for logs/errors; never echoes the stamp itself."""
    if getattr(provenance, "_neugi_bound_stamp_factory", False):
        return "human-stamp-factory"
    if isinstance(provenance, dict) \
            and provenance.get("kind") == _KIND:
        return f"human-stamp:{provenance.get('scope')}"
    return repr(provenance)[:60]
