"""MotherShip core sesi bersama (lane-core, siap integrasi, bukan canon).

Satu core/state untuk composer web, TUI, dan CLI: model, effort, mode
Plan/Build/Hybrid/Discuss, lane discuss/build, scope_hash, seq monoton,
idempotency, approval pending, cancel token, dan trace JSONL teredaksi.

Semantik Hybrid (SPEC-HYBRID 15 Des 2026, SPEC-TURN6 16 Des 2026):
- Lane Build pemilik tunggal scope beku per turn, satu-satunya lane tulis,
  eksekusi hanya lewat approval yang dikonsumsi sekali.
- Lane Discuss read-only: tanpa tool tulis, tanpa mutasi state Build,
  tidak bisa menerbitkan approval. Jembatan satu-satunya adalah promote()
  eksplisit oleh user menjadi usulan build dengan provenance.
- Enter = discuss, direct ke Build lewat approval card
  (route_key/parse_tui_input memetakan Ctrl+Enter untuk surface raw/
  web; loop TUI CLI berbasis baris memakai perintah /build karena
  tidak bisa membedakan Ctrl+Enter, dan footer-nya berkata begitu).
  Di mode Build, Enter juga direct. Di mode Plan/Discuss, direct ditolak
  fail-closed (bukan diam-diam jadi discuss).
- Verdict opsi terikat option_id + lane + scope_hash. Scope basi, lane
  tidak cocok, atau option_id tak dikenal: ditolak, nol eksekusi.
  Verdict preferensi (execute=False) tercatat di discuss saja; verdict
  eksekusi (execute=True) masuk Build dan tetap butuh approval.
- Chip status dari state machine runtime, bukan teks model, satu
  kosakata tampilan di semua surface (STATUS_LABELS):
  DISCUSS / QUEUED / APPROVED / RUNNING / DONE / REJECTED / CANCELLED.
  Nilai internal ItemStatus tidak ditampilkan mentah ke user.
  Item discuss tidak pernah bisa APPROVED/RUNNING (anti false completion).

Race (GAP butir 8): seq, peta idempotency, konsumsi approval, konsumsi
verdict eksekusi, dan append trace semuanya di bawah lock, jadi dua thread
tidak bisa double-spend approval atau memecah seq. Ini lock in-process;
antar-proses tetap urusan lock file portabel canon.

Browser: helper gate pola propose/approve/execute dengan kosakata aksi
satu (Turn6). Tanpa provider nyata, status jujur unavailable dan execute
menolak: nol aksi, bukan drawer kosong yang diklaim browser use.

Stdlib saja, tanpa dependency baru. Python 3.10+.
"""
# Localization: Indonesian user-facing status vocabulary (ID+EN).


from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional
from urllib.parse import urlsplit

__all__ = [
    "Approval",
    "ApprovalError",
    "BrowserGateWiring",
    "BrowserProposal",
    "BrowserUnavailableError",
    "CancelToken",
    "CancelledError",
    "CoreError",
    "CoreSession",
    "Effort",
    "EFFORT_BUDGETS",
    "Envelope",
    "IdempotencyConflictError",
    "ItemStatus",
    "Lane",
    "LaneViolationError",
    "MODE_VALUES",
    "Mode",
    "Option",
    "QueueFullError",
    "Route",
    "STATUS_LABELS",
    "StaleVerdictError",
    "StateError",
    "TraceLog",
    "TuiEvent",
    "compute_scope_hash",
    "parse_tui_input",
    "redact_obj",
    "redact_text",
    "render_tui",
    "route_key",
    "status_label",
]


# ---------------------------------------------------------------- errors

class CoreError(Exception):
    """Basis semua error core sesi."""


class LaneViolationError(CoreError):
    """Aksi tulis/direct dicoba dari lane atau mode read-only."""


class StaleVerdictError(CoreError):
    """Verdict opsi basi, salah lane, atau option_id tak dikenal."""


class ApprovalError(CoreError):
    """Approval tak dikenal atau sudah dikonsumsi."""


class IdempotencyConflictError(CoreError):
    """Idempotency key sama dipakai untuk payload berbeda."""


class QueueFullError(CoreError):
    """Antrean discuss mencapai cap."""


class StateError(CoreError):
    """Transisi status item tidak sah."""


class CancelledError(CoreError):
    """Operasi dibatalkan lewat cancel token."""


class BrowserUnavailableError(CoreError):
    """Browser provider belum terpasang; aksi tidak dijalankan."""


# ---------------------------------------------------------------- enums

class Effort(str, Enum):
    DEFAULT = "default"
    LOW = "low"
    HIGH = "high"
    MAX = "max"

    @classmethod
    def parse(cls, value: "Effort | str") -> "Effort":
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).strip().lower())
        except ValueError:
            raise CoreError(f"unknown effort: {value!r}") from None


# Cap token generik per effort; None = default provider. Integrator memetakan
# angka ini ke parameter provider (max_tokens / reasoning budget) dan routing.
EFFORT_BUDGETS: dict[Effort, Optional[int]] = {
    Effort.LOW: 4096,
    Effort.DEFAULT: None,
    Effort.HIGH: 32768,
    Effort.MAX: 65536,
}


class Mode(str, Enum):
    PLAN = "plan"
    BUILD = "build"
    HYBRID = "hybrid"      # default: Enter discuss, Ctrl+Enter direct
    DISCUSS = "discuss"    # discuss saja, direct ditolak

    @classmethod
    def parse(cls, value: "Mode | str") -> "Mode":
        if isinstance(value, cls):
            return value
        try:
            return cls(str(value).strip().lower())
        except ValueError:
            raise CoreError(f"unknown mode: {value!r}") from None


# Satu daftar mode untuk app/core/TUI/CLI: surface lain mengimpor
# ini, bukan menyalin tuple-nya sendiri.
MODE_VALUES: tuple[str, ...] = tuple(m.value for m in Mode)


class Lane(str, Enum):
    DISCUSS = "discuss"
    BUILD = "build"


class ItemStatus(str, Enum):
    DISKUSI = "diskusi"        # preferensi tercatat, belum/tidak dieksekusi
    ANTRE = "antre"            # menunggu giliran / approval
    DISETUJUI = "disetujui"    # approval lolos, siap jalan (build saja)
    DIJALANKAN = "dijalankan"  # sedang dieksekusi (build saja)
    DONE = "selesai"
    DITOLAK = "ditolak"
    DIBATALKAN = "dibatalkan"

    @property
    def chip(self) -> str:
        return STATUS_LABELS[self]


# Satu kosakata status tampilan untuk CLI/TUI/inline/app. Nilai
# internal ItemStatus (diskusi/antre/...) adalah detail state
# machine, tidak pernah dicetak mentah ke user.
STATUS_LABELS: dict[ItemStatus, str] = {
    ItemStatus.DISKUSI: "DISCUSS",
    ItemStatus.ANTRE: "QUEUED",
    ItemStatus.DISETUJUI: "APPROVED",
    ItemStatus.DIJALANKAN: "RUNNING",
    ItemStatus.DONE: "DONE",
    ItemStatus.DITOLAK: "REJECTED",
    ItemStatus.DIBATALKAN: "CANCELLED",
}

# Chip/nilai lama yang mungkin datang dari snapshot tersimpan.
_LEGACY_STATUS = {s.name: s for s in ItemStatus}
_LEGACY_STATUS.update({s.value: s for s in ItemStatus})
_LEGACY_STATUS.update({label: s for s, label in STATUS_LABELS.items()})


def status_label(value: "ItemStatus | str") -> str:
    """Label status tampilan tunggal dari ItemStatus, nilai
    internal, atau chip lama. Tak dikenal: kembalikan apa adanya
    dalam huruf besar, jangan mengarang status baru."""
    if isinstance(value, ItemStatus):
        return STATUS_LABELS[value]
    key = str(value).strip()
    found = _LEGACY_STATUS.get(key) or _LEGACY_STATUS.get(key.upper()) \
        or _LEGACY_STATUS.get(key.lower())
    return STATUS_LABELS[found] if found else key.upper()


class Route(str, Enum):
    DISCUSS = "discuss"
    DIRECT = "direct"


# ---------------------------------------------------------------- redaksi

_SECRET_PATTERNS = [
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-+/=]{8,}"), r"\1 [REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"), "[REDACTED]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{8,}"), "[REDACTED]"),
    (re.compile(r"\bAKIA[0-9A-Z]{12,}"), "[REDACTED]"),
    (re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|auth[_-]?token|token|"
                r"password|passwd|secret|cookie|authorization)\b(\s*[:=]\s*)"
                r"[^\s,;\"']+"), r"\1\2[REDACTED]"),
    (re.compile(r"(https?://)[^/@\s]+:[^/@\s]+@"), r"\1[REDACTED]@"),
]
_SECRET_KEY = re.compile(
    r"(?i)(api[_-]?key|access[_-]?token|auth|token|password|passwd|secret|cookie)")


def strip_terminal(text: str) -> str:
    """Strip terminal escape sequences atomically (OSC52/OSC8/
    DCS/APC/CSI/C1, unterminated to end of line). Fail-closed:
    payload never reaches a terminal or trace."""
    out, i, n = [], 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "\x1b" or "\x80" <= ch <= "\x9f":
            if ch == "\x1b" and i + 1 >= n:
                break
            nxt = text[i + 1] if ch == "\x1b" else ch
            start = i + (2 if ch == "\x1b" else 1)
            if nxt in "]PX^_" or ch in "\x90\x98\x9d\x9e\x9f":
                j = start
                while j < n:
                    if text[j] in "\x07\x9c":
                        j += 1
                        break
                    if text[j] == "\x1b" and j + 1 < n and \
                            text[j + 1] == "\\":
                        j += 2
                        break
                    if text[j] == "\n":
                        break
                    j += 1
                i = j
                continue
            if nxt == "[" or ch == "\x9b":
                j = start
                while j < n and not ("@" <= text[j] <= "~"):
                    j += 1
                i = min(n, j + 1)
                continue
            j = start
            while j < n and " " <= text[j] <= "/":
                j += 1
            i = min(n, j + 1) if ch == "\x1b" else start
            continue
        if ord(ch) < 0x20 and ch not in "\n\t":
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def redact_text(text: str) -> str:
    """Redaksi secret sederhana untuk trace/summary. Bukan pengganti
    redactor kanonis canon; cukup supaya trace core tidak membocorkan
    pola secret yang umum."""
    out = strip_terminal(str(text))
    for pattern, repl in _SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


def redact_obj(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {
            str(k): ("[REDACTED]" if _SECRET_KEY.search(str(k))
                     else redact_obj(v))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact_obj(v) for v in value]
    return value


def compute_scope_hash(scope: Any) -> str:
    """Hash scope beku: string apa adanya, struktur lain JSON kanonis."""
    if isinstance(scope, str):
        raw = scope.encode("utf-8")
    else:
        raw = json.dumps(scope, sort_keys=True, ensure_ascii=False,
                         default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


# ---------------------------------------------------------------- cancel

class CancelToken:
    """Token cancel kooperatif, aman antar-thread. Pengecekan dilakukan
    pemanggil di antar step (checkpoint), tidak di tengah write."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def raise_if_cancelled(self) -> None:
        if self._event.is_set():
            raise CancelledError("operasi dibatalkan")

    def wait(self, timeout: Optional[float] = None) -> bool:
        return self._event.wait(timeout)


# ---------------------------------------------------------------- trace

class TraceLog:
    """Trace JSONL satu skema: ts, event, lane, aksi/target/hasil/error
    terstruktur, model/effort bila diberikan pemanggil. Semua field
    diredaksi sebelum ditulis. Append di bawah lock (anti fork antar-thread).
    path=None berarti in-memory saja (untuk tes / UI event stream)."""

    def __init__(self, path: "str | Path | None" = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._path = Path(path) if path is not None else None
        self._clock = clock
        self._lock = threading.Lock()
        self._records: list[dict[str, Any]] = []
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def path(self) -> Optional[Path]:
        return self._path

    def emit(self, event: str, **fields: Any) -> dict[str, Any]:
        record: dict[str, Any] = {"ts": self._clock(), "event": str(event)}
        record.update(redact_obj(fields))
        line = json.dumps(record, ensure_ascii=False, sort_keys=True,
                          default=str)
        with self._lock:
            self._records.append(record)
            if self._path is not None:
                with self._path.open("a", encoding="utf-8", newline="\n") as fh:
                    fh.write(line + "\n")
                    fh.flush()
        return record

    def records(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._records]


# ---------------------------------------------------------------- envelope

@dataclass
class Envelope:
    """Satu item pesan/perintah: {lane, turn_id, scope_hash, seq,
    idempotency_key} + status chip runtime. Skema discuss dan build
    dibedakan lane-nya; build tanpa approval tidak pernah DISETUJUI."""

    item_id: str
    lane: Lane
    turn_id: str
    scope_hash: str
    seq: int
    idempotency_key: str
    kind: str                      # discuss_msg | build_cmd | verdict | browser
    text: str
    status: ItemStatus = ItemStatus.ANTRE
    created_at: float = 0.0
    provenance: dict[str, Any] = field(default_factory=dict)
    reply: Optional[str] = None
    result: Any = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "lane": self.lane.value,
            "turn_id": self.turn_id,
            "scope_hash": self.scope_hash,
            "seq": self.seq,
            "idempotency_key": self.idempotency_key,
            "kind": self.kind,
            "text": redact_text(self.text),
            "status": self.status.value,
            "chip": self.status.chip,
            "created_at": self.created_at,
            "provenance": redact_obj(self.provenance),
            "reply": redact_text(self.reply) if self.reply else None,
        }


@dataclass
class Approval:
    approval_id: str
    item_id: str
    kind: str                      # build_cmd | verdict | browser
    summary: str
    scope_hash: str
    created_at: float = 0.0
    ref: Optional[str] = None      # mis. proposal_id browser
    consumed: bool = False
    decision: Optional[str] = None  # approved | rejected | cancelled

    def snapshot(self) -> dict[str, Any]:
        return {
            "approval_id": self.approval_id,
            "item_id": self.item_id,
            "kind": self.kind,
            "summary": redact_text(self.summary),
            "scope_hash": self.scope_hash,
            "created_at": self.created_at,
            "ref": self.ref,
            "consumed": self.consumed,
            "decision": self.decision,
        }


@dataclass
class Option:
    """Opsi yang ditawarkan model, terikat lane + scope_hash saat ditawarkan."""

    option_id: str
    label: str
    lane: Lane
    scope_hash: str
    turn_id: str
    consumed: bool = False         # verdict eksekusi mengonsumsi sekali

    def snapshot(self) -> dict[str, Any]:
        return {
            "option_id": self.option_id,
            "label": redact_text(self.label),
            "lane": self.lane.value,
            "scope_hash": self.scope_hash,
            "turn_id": self.turn_id,
            "consumed": self.consumed,
        }


# ---------------------------------------------------------------- browser

# Kosakata aksi satu, gabungan spec Turn6. Mutating selalu minta approval;
# read-only tetap dicek origin-nya.
BROWSER_READONLY_ACTIONS = frozenset({"navigate", "scroll", "screenshot", "dom"})
BROWSER_MUTATING_ACTIONS = frozenset({
    "click", "type", "select", "submit", "upload", "download",
    "login", "send", "payment", "delete", "settings",
})
BROWSER_ACTIONS = BROWSER_READONLY_ACTIONS | BROWSER_MUTATING_ACTIONS


@dataclass
class BrowserProposal:
    proposal_id: str
    action: str
    url: str
    origin: str
    target: str = ""
    requires_approval: bool = True
    status: str = "proposed"       # proposed|approved|rejected|executed|unavailable
    receipt_hash: Optional[str] = None

    def snapshot(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "action": self.action,
            "url": redact_text(self.url),
            "origin": self.origin,
            "target": redact_text(self.target),
            "requires_approval": self.requires_approval,
            "status": self.status,
            "receipt_hash": self.receipt_hash,
        }


class BrowserGateWiring:
    """Gate browser pola propose/approve/execute, tanpa provider nyata
    secara default. Provider adalah callable(action, url, target) -> dict
    yang dipasang integrator (CDP/Playwright di canon nanti). Selama
    provider None: status unavailable jujur, execute menolak, nol aksi.
    Approval ditolak atau belum diberikan pada aksi mutating: nol aksi.
    Origin: https saja, private/loopback/metadata ditolak kecuali
    allow_localhost eksplisit untuk preview dev (hanya loopback)."""

    def __init__(
        self,
        provider: Optional[Callable[[str, str, str], dict[str, Any]]] = None,
        *,
        allow_localhost: bool = False,
        allowed_origins: Optional[Iterable[str]] = None,
        trace: Optional[TraceLog] = None,
    ) -> None:
        self._provider = provider
        self._allow_localhost = allow_localhost
        self._allowed = ({o.rstrip("/").lower() for o in allowed_origins}
                         if allowed_origins is not None else None)
        self._trace = trace
        self._lock = threading.RLock()
        self._proposals: dict[str, BrowserProposal] = {}

    @property
    def available(self) -> bool:
        return self._provider is not None

    def status(self) -> dict[str, Any]:
        if self.available:
            return {"available": True, "reason": "provider installed"}
        return {"available": False,
                "reason": "browser provider unavailable: no real "
                          "provider is installed, so no browser "
                          "action can run"}

    def _check_url(self, url: str) -> str:
        parts = urlsplit(str(url).strip())
        if parts.username or parts.password:
            raise CoreError("browser URL must not contain credentials")
        host = (parts.hostname or "").lower()
        if not host:
            raise CoreError(f"invalid browser URL: {url!r}")
        is_loopback_name = host in ("localhost",) or host.endswith(".localhost")
        ip = None
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            pass
        is_loopback = is_loopback_name or (ip is not None and ip.is_loopback)
        if parts.scheme == "http" and not (self._allow_localhost and is_loopback):
            raise CoreError("browser URL must use https (http only "
                            "for loopback with explicit "
                            "allow_localhost)")
        if parts.scheme not in ("https", "http"):
            raise CoreError(f"browser URL scheme refused: {parts.scheme!r}")
        if ip is not None and (ip.is_private or ip.is_loopback
                               or ip.is_link_local or ip.is_reserved
                               or ip.is_multicast or ip.is_unspecified):
            if not (self._allow_localhost and ip.is_loopback):
                raise CoreError(f"private/loopback browser target refused: {host}")
        if is_loopback_name and not self._allow_localhost:
            raise CoreError(f"loopback browser target refused: {host}")
        if host.endswith(".local") or host.endswith(".internal"):
            raise CoreError(f"internal browser target refused: {host}")
        origin = f"{parts.scheme}://{host}"
        if parts.port:
            origin += f":{parts.port}"
        if self._allowed is not None and origin not in self._allowed:
            raise CoreError(f"browser origin not in allowlist: {origin}")
        return origin

    def propose(self, action: str, url: str, target: str = "") -> BrowserProposal:
        action = str(action).strip().lower()
        if action not in BROWSER_ACTIONS:
            raise CoreError(f"unknown browser action: {action!r}")
        origin = self._check_url(url)
        proposal = BrowserProposal(
            proposal_id="bp_" + uuid.uuid4().hex[:12],
            action=action, url=str(url), origin=origin, target=str(target),
            requires_approval=action in BROWSER_MUTATING_ACTIONS,
        )
        if not proposal.requires_approval:
            proposal.status = "approved"   # read-only: gate origin sudah lolos
        with self._lock:
            self._proposals[proposal.proposal_id] = proposal
        if self._trace:
            self._trace.emit("browser_propose", action=action, origin=origin,
                             target=target, requires_approval=proposal.requires_approval,
                             provider_available=self.available)
        return proposal

    def _get(self, proposal_id: str) -> BrowserProposal:
        proposal = self._proposals.get(proposal_id)
        if proposal is None:
            raise ApprovalError(f"unknown browser proposal: {proposal_id!r}")
        return proposal

    def approve(self, proposal_id: str) -> BrowserProposal:
        with self._lock:
            proposal = self._get(proposal_id)
            if proposal.status != "proposed":
                raise ApprovalError(
                    f"proposal {proposal_id} is already {proposal.status}; "
                    "an approval can be consumed only once")
            proposal.status = "approved"
        if self._trace:
            self._trace.emit("browser_approve", action=proposal.action,
                             origin=proposal.origin)
        return proposal

    def reject(self, proposal_id: str) -> BrowserProposal:
        with self._lock:
            proposal = self._get(proposal_id)
            if proposal.status in ("executed", "rejected"):
                raise ApprovalError(f"proposal {proposal_id} is already {proposal.status}")
            proposal.status = "rejected"
        if self._trace:
            self._trace.emit("browser_reject", action=proposal.action,
                             origin=proposal.origin)
        return proposal

    def execute(self, proposal_id: str) -> dict[str, Any]:
        with self._lock:
            proposal = self._get(proposal_id)
            if proposal.status == "rejected":
                raise ApprovalError("browser proposal was rejected: no action taken")
            if proposal.status == "executed":
                raise ApprovalError("browser proposal already executed once")
            if proposal.requires_approval and proposal.status != "approved":
                raise ApprovalError(
                    "mutating browser action is not approved yet: no action taken")
            if self._provider is None:
                proposal.status = "unavailable"
                if self._trace:
                    self._trace.emit("browser_unavailable",
                                     action=proposal.action,
                                     origin=proposal.origin,
                                     error="provider unavailable")
                raise BrowserUnavailableError(self.status()["reason"])
            result = self._provider(proposal.action, proposal.url,
                                    proposal.target)
            proposal.status = "executed"
            receipt = {"proposal": proposal.snapshot(),
                       "result": redact_obj(result)}
            proposal.receipt_hash = hashlib.sha256(
                json.dumps(receipt, sort_keys=True, default=str)
                .encode("utf-8")).hexdigest()
        if self._trace:
            self._trace.emit("browser_execute", action=proposal.action,
                             origin=proposal.origin, result=result,
                             receipt_hash=proposal.receipt_hash)
        return {"proposal_id": proposal.proposal_id, "action": proposal.action,
                "origin": proposal.origin, "result": redact_obj(result),
                "receipt_hash": proposal.receipt_hash}


# ---------------------------------------------------------------- routing

_ENTER_KEYS = {"enter", "return", "\r"}
_CTRL_ENTER_KEYS = {"ctrl+enter", "ctrl-enter", "ctrl_return", "\n",
                    "\x1b[13;5u", "\x1b[13;5~"}


def route_key(key: str, mode: "Mode | str" = Mode.HYBRID) -> Route:
    """Semantik Enter vs Ctrl+Enter sebagai fungsi murni.

    Enter (\\r di raw terminal) = discuss, kecuali mode Build = direct.
    Ctrl+Enter = direct; di raw terminal umumnya terkirim sebagai \\n
    (LF) atau CSI-u \\x1b[13;5u, dua-duanya diterima. Di mode Plan/Discuss
    route tetap DIRECT supaya submit() menolaknya fail-closed dan terlihat,
    bukan diam-diam mengubahnya jadi discuss."""
    mode = Mode.parse(mode)
    k = str(key)
    if k in _CTRL_ENTER_KEYS or k.strip().lower() in _CTRL_ENTER_KEYS:
        return Route.DIRECT
    if k in _ENTER_KEYS or k.strip().lower() in _ENTER_KEYS:
        return Route.DIRECT if mode is Mode.BUILD else Route.DISCUSS
    raise CoreError(f"unknown send key: {key!r}")


# ---------------------------------------------------------------- session

class CoreSession:
    """Core sesi bersama web/TUI/CLI. Semua mutasi di bawah satu RLock."""

    def __init__(
        self,
        *,
        model: str = "default",
        effort: "Effort | str" = Effort.DEFAULT,
        mode: "Mode | str" = Mode.HYBRID,
        trace_path: "str | Path | None" = None,
        trace: Optional[TraceLog] = None,
        discuss_queue_cap: int = 50,
        browser_provider: Optional[Callable[[str, str, str],
                                            dict[str, Any]]] = None,
        allow_localhost_browser: bool = False,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if discuss_queue_cap < 1:
            raise CoreError("discuss_queue_cap minimal 1")
        self._clock = clock
        self._lock = threading.RLock()
        self._model = "" if model is None else self._valid_model(model)
        self._effort = Effort.parse(effort)
        self._mode = Mode.parse(mode)
        self.trace_log = trace if trace is not None else TraceLog(trace_path, clock)
        self._discuss_cap = discuss_queue_cap
        self._turn_id = "turn_0"
        self._turn_no = 0
        self._scope_hash = compute_scope_hash("")
        self._seq = 0
        self._items: dict[str, Envelope] = {}
        self._by_idempotency: dict[str, str] = {}
        self._approvals: dict[str, Approval] = {}
        self._options: dict[str, Option] = {}
        self._promoted: set[str] = set()
        self.cancel_token = CancelToken()
        self.browser = BrowserGateWiring(
            browser_provider, allow_localhost=allow_localhost_browser,
            trace=self.trace_log)

    # -- konfigurasi ------------------------------------------------------

    @staticmethod
    def _valid_model(model: str) -> str:
        name = str(model).strip()
        if not name:
            raise CoreError("model name is empty")
        if len(name) > 200 or any(
                c.isspace() or ord(c) < 0x20 or
                0x7f <= ord(c) <= 0x9f for c in name):
            raise CoreError(
                "invalid model name: spaces/control characters refused")
        return name

    @property
    def model(self) -> str:
        return self._model

    @property
    def effort(self) -> Effort:
        return self._effort

    @property
    def effort_budget(self) -> Optional[int]:
        return EFFORT_BUDGETS[self._effort]

    @property
    def mode(self) -> Mode:
        return self._mode

    @property
    def scope_hash(self) -> str:
        return self._scope_hash

    @property
    def turn_id(self) -> str:
        return self._turn_id

    @property
    def seq(self) -> int:
        return self._seq

    def set_model(self, model: str) -> str:
        with self._lock:
            self._model = self._valid_model(model)
            self._trace("set_model", model=self._model)
            return self._model

    def set_effort(self, effort: "Effort | str") -> Effort:
        with self._lock:
            self._effort = Effort.parse(effort)
            self._trace("set_effort", effort=self._effort.value,
                        effort_budget=self.effort_budget)
            return self._effort

    def set_mode(self, mode: "Mode | str") -> Mode:
        with self._lock:
            self._mode = Mode.parse(mode)
            self._trace("set_mode", mode=self._mode.value)
            return self._mode

    def begin_turn(self, scope: Any) -> str:
        """Bekukan scope turn baru; opsi/verdict turn lama otomatis basi.
        Seq tidak di-reset supaya replay lama tidak bisa menyamar baru."""
        with self._lock:
            self._turn_no += 1
            self._turn_id = f"turn_{self._turn_no}"
            self._scope_hash = compute_scope_hash(scope)
            self.cancel_token = CancelToken()
            self._trace("begin_turn", scope_hash=self._scope_hash)
            return self._scope_hash

    # -- trace ------------------------------------------------------------

    def _trace(self, event: str, **fields: Any) -> dict[str, Any]:
        base = {"lane": fields.pop("lane", None), "model": self._model,
                "effort": self._effort.value, "mode": self._mode.value,
                "turn_id": self._turn_id, "scope_hash": self._scope_hash,
                "seq": self._seq}
        base.update(fields)
        return self.trace_log.emit(event, **base)

    def trace(self, event: str, **fields: Any) -> dict[str, Any]:
        with self._lock:
            return self._trace(event, **fields)

    # -- submit -----------------------------------------------------------

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _check_idempotency(self, key: str, lane: Lane,
                           text: str) -> Optional[Envelope]:
        item_id = self._by_idempotency.get(key)
        if item_id is None:
            return None
        existing = self._items[item_id]
        if existing.lane is not lane or existing.text != text:
            raise IdempotencyConflictError(
                f"idempotency_key {key!r} was already used with a different payload")
        return existing

    def _new_item(self, lane: Lane, kind: str, text: str,
                  idempotency_key: Optional[str],
                  provenance: Optional[dict[str, Any]] = None) -> Envelope:
        seq = self._next_seq()
        item = Envelope(
            item_id=f"item_{seq}_{uuid.uuid4().hex[:8]}",
            lane=lane, turn_id=self._turn_id, scope_hash=self._scope_hash,
            seq=seq,
            idempotency_key=idempotency_key or f"auto_{seq}_{uuid.uuid4().hex[:8]}",
            kind=kind, text=str(text), created_at=self._clock(),
            provenance=dict(provenance or {}),
        )
        self._items[item.item_id] = item
        self._by_idempotency[item.idempotency_key] = item.item_id
        return item

    def _new_approval(self, item: Envelope, kind: str, summary: str,
                      ref: Optional[str] = None) -> Approval:
        approval = Approval(
            approval_id="ap_" + uuid.uuid4().hex[:12],
            item_id=item.item_id, kind=kind, summary=summary,
            scope_hash=self._scope_hash, created_at=self._clock(), ref=ref)
        self._approvals[approval.approval_id] = approval
        return approval

    def submit(self, text: str, *, direct: bool = False,
               idempotency_key: Optional[str] = None) -> Envelope:
        """Kirim pesan composer. direct=False jalur Enter, direct=True
        jalur Ctrl+Enter. Routing mengikuti mode; lihat route_key()."""
        text = str(text)
        if not text.strip():
            raise CoreError("message is empty")
        with self._lock:
            self.cancel_token.raise_if_cancelled()
            if self._mode in (Mode.PLAN, Mode.DISCUSS) and direct:
                self._trace("submit_rejected", lane=Lane.BUILD.value,
                            error="direct refused in read-only mode")
                raise LaneViolationError(
                    f"mode {self._mode.value} is read-only: direct to "
                    "Build refused; switch mode first")
            lane = Lane.BUILD if (direct or self._mode is Mode.BUILD) \
                else Lane.DISCUSS
            if idempotency_key:
                existing = self._check_idempotency(idempotency_key, lane, text)
                if existing is not None:
                    return existing
            if lane is Lane.DISCUSS:
                pending = sum(1 for i in self._items.values()
                              if i.lane is Lane.DISCUSS
                              and i.status is ItemStatus.ANTRE)
                if pending >= self._discuss_cap:
                    self._trace("discuss_queue_full", lane=lane.value,
                                pending=pending, cap=self._discuss_cap)
                    raise QueueFullError(
                        f"discuss queue full ({pending}/"
                        f"{self._discuss_cap}); wait for a reply or "
                        "cancel a queued item")
                item = self._new_item(lane, "discuss_msg", text, idempotency_key)
            else:
                item = self._new_item(lane, "build_cmd", text, idempotency_key)
                self._new_approval(item, "build_cmd", text)
            self._trace("submit", lane=lane.value, item_id=item.item_id,
                        kind=item.kind, text=text, item_seq=item.seq,
                        status=item.status.value)
            return item

    def submit_key(self, text: str, key: str,
                   idempotency_key: Optional[str] = None) -> Envelope:
        """submit() lewat semantik tombol: Enter discuss, Ctrl+Enter direct."""
        route = route_key(key, self._mode)
        return self.submit(text, direct=route is Route.DIRECT,
                           idempotency_key=idempotency_key)

    # -- discuss read-only --------------------------------------------------

    def discuss_projection(self) -> dict[str, Any]:
        """Satu-satunya yang boleh dilihat lane discuss dari Build:
        proyeksi read-only (salinan, mutasi di sini tidak menyentuh core)."""
        with self._lock:
            build_items = [i.snapshot() for i in self._ordered_items()
                           if i.lane is Lane.BUILD]
            return {
                "turn_id": self._turn_id,
                "scope_hash": self._scope_hash,
                "model": self._model,
                "effort": self._effort.value,
                "mode": self._mode.value,
                "build_items": build_items,
                "approval_pending": [a.snapshot()
                                     for a in self.approval_pending()],
                "options": [o.snapshot() for o in self._options.values()
                            if o.scope_hash == self._scope_hash],
                "cancelled": self.cancel_token.cancelled,
            }

    def guard_write(self, item_id: str) -> Envelope:
        """Gerbang tool tulis: hanya item build berstatus DISETUJUI atau
        DIJALANKAN. Item discuss selalu ditolak, apa pun isi pesannya."""
        with self._lock:
            item = self._get_item(item_id)
            if item.lane is not Lane.BUILD:
                self._trace("write_rejected", lane=item.lane.value,
                            item_id=item_id, error="lane discuss read-only")
                raise LaneViolationError(
                    "discuss lane is read-only: it has no write tools")
            if item.status not in (ItemStatus.DISETUJUI,
                                   ItemStatus.DIJALANKAN):
                raise LaneViolationError(
                    f"build item is not approved yet (status "
                    f"{item.status.value}): write refused")
            self.cancel_token.raise_if_cancelled()
            return item

    def promote(self, item_id: str) -> Envelope:
        """Jembatan satu-satunya discuss ke Build: user promote eksplisit
        item discuss jadi usulan build turn ini, dengan provenance.
        Tetap lewat approval. Satu item hanya bisa di-promote sekali."""
        with self._lock:
            source = self._get_item(item_id)
            if source.lane is not Lane.DISCUSS:
                raise LaneViolationError("only a discuss item can be promoted")
            if item_id in self._promoted:
                raise StateError(f"item {item_id} was already promoted once")
            if self._mode in (Mode.PLAN, Mode.DISCUSS):
                raise LaneViolationError(
                    f"mode {self._mode.value} is read-only: promote refused")
            self._promoted.add(item_id)
            item = self._new_item(
                Lane.BUILD, "build_cmd", source.text, None,
                provenance={"promoted_from": source.item_id,
                            "promoted_at": self._clock(),
                            "source_seq": source.seq})
            self._new_approval(item, "build_cmd", source.text)
            self._trace("promote", lane=Lane.BUILD.value, item_id=item.item_id,
                        promoted_from=source.item_id)
            return item

    # -- opsi dan verdict ---------------------------------------------------

    def offer_options(self, labels: Iterable[str],
                      lane: Lane = Lane.DISCUSS) -> list[Option]:
        with self._lock:
            options = []
            for label in labels:
                option = Option(
                    option_id="opt_" + uuid.uuid4().hex[:12],
                    label=str(label), lane=lane,
                    scope_hash=self._scope_hash, turn_id=self._turn_id)
                self._options[option.option_id] = option
                options.append(option)
            self._trace("offer_options", lane=lane.value,
                        option_ids=[o.option_id for o in options])
            return options

    def verdict(self, option_id: str, scope_hash: str, *,
                execute: bool = False,
                lane: Optional[Lane] = None) -> Envelope:
        """Verdict user atas opsi model. Basi/salah lane/tak dikenal:
        StaleVerdictError, nol perubahan state eksekusi (fail-closed).
        execute=False: preferensi tercatat di discuss, nol approval.
        execute=True: item build antre approval, opsi dikonsumsi sekali."""
        with self._lock:
            option = self._options.get(option_id)
            reason = None
            if option is None:
                reason = "unknown option_id"
            elif scope_hash != option.scope_hash:
                reason = "verdict scope_hash does not match the option"
            elif option.scope_hash != self._scope_hash:
                reason = "stale option scope_hash; the turn scope changed"
            elif lane is not None and lane is not option.lane:
                reason = "verdict lane does not match the option lane"
            elif execute and option.consumed:
                reason = "option was already consumed by an execute verdict"
            if reason is not None:
                self._trace("verdict_rejected", option_id=option_id,
                            execute=execute, error=reason)
                raise StaleVerdictError(f"verdict refused: {reason}")
            assert option is not None
            if not execute:
                item = self._new_item(
                    Lane.DISCUSS, "verdict", f"preference: {option.label}",
                    None, provenance={"option_id": option.option_id})
                item.status = ItemStatus.DISKUSI
                self._trace("verdict_preference", lane=Lane.DISCUSS.value,
                            item_id=item.item_id, option_id=option.option_id)
                return item
            if self._mode in (Mode.PLAN, Mode.DISCUSS):
                self._trace("verdict_rejected", option_id=option_id,
                            execute=True, error="mode read-only")
                raise LaneViolationError(
                    f"mode {self._mode.value} is read-only: execute "
                    "verdict refused")
            option.consumed = True
            item = self._new_item(
                Lane.BUILD, "verdict", f"run option: {option.label}",
                None, provenance={"option_id": option.option_id})
            self._new_approval(item, "verdict", option.label)
            self._trace("verdict_execute", lane=Lane.BUILD.value,
                        item_id=item.item_id, option_id=option.option_id)
            return item

    # -- approval -----------------------------------------------------------

    def approval_pending(self) -> list[Approval]:
        with self._lock:
            return [a for a in self._approvals.values() if not a.consumed]

    def _consume_approval(self, approval_id: str, decision: str) -> Approval:
        approval = self._approvals.get(approval_id)
        if approval is None:
            raise ApprovalError(f"unknown approval: {approval_id!r}")
        if approval.consumed:
            raise ApprovalError(
                f"approval {approval_id} was already consumed "
                f"({approval.decision}); double-spend refused")
        if approval.scope_hash != self._scope_hash:
            raise ApprovalError(
                "stale approval: the turn scope changed; request a new approval")
        approval.consumed = True
        approval.decision = decision
        return approval

    def approve(self, approval_id: str) -> Envelope:
        with self._lock:
            approval = self._consume_approval(approval_id, "approved")
            item = self._get_item(approval.item_id)
            if approval.kind == "browser" and approval.ref:
                self.browser.approve(approval.ref)
            item.status = ItemStatus.DISETUJUI
            self._trace("approve", lane=item.lane.value, item_id=item.item_id,
                        approval_id=approval_id, kind=approval.kind)
            return item

    def reject(self, approval_id: str) -> Envelope:
        with self._lock:
            approval = self._consume_approval(approval_id, "rejected")
            item = self._get_item(approval.item_id)
            if approval.kind == "browser" and approval.ref:
                self.browser.reject(approval.ref)
            item.status = ItemStatus.DITOLAK
            self._trace("reject", lane=item.lane.value, item_id=item.item_id,
                        approval_id=approval_id, kind=approval.kind)
            return item

    # -- transisi item --------------------------------------------------------

    def _get_item(self, item_id: str) -> Envelope:
        item = self._items.get(item_id)
        if item is None:
            raise StateError(f"unknown item: {item_id!r}")
        return item

    def get_item(self, item_id: str) -> Envelope:
        with self._lock:
            return self._get_item(item_id)

    def _ordered_items(self) -> list[Envelope]:
        return sorted(self._items.values(), key=lambda i: i.seq)

    def items(self, lane: Optional[Lane] = None) -> list[Envelope]:
        with self._lock:
            return [i for i in self._ordered_items()
                    if lane is None or i.lane is lane]

    def mark_running(self, item_id: str) -> Envelope:
        with self._lock:
            item = self.guard_write(item_id)
            if item.status is not ItemStatus.DISETUJUI:
                raise StateError(
                    f"item {item_id} has status {item.status.value}; "
                    "only an APPROVED item can run")
            item.status = ItemStatus.DIJALANKAN
            self._trace("running", lane=item.lane.value, item_id=item_id)
            return item

    def complete(self, item_id: str, result: Any = None,
                 reply: Optional[str] = None) -> Envelope:
        """Build: DIJALANKAN/DISETUJUI -> DONE. Discuss: ANTRE -> DONE
        dengan reply; discuss tidak pernah melewati DIJALANKAN."""
        with self._lock:
            item = self._get_item(item_id)
            if item.lane is Lane.DISCUSS:
                if item.status not in (ItemStatus.ANTRE, ItemStatus.DISKUSI):
                    raise StateError(
                        f"discuss item with status {item.status.value} "
                        "cannot be completed")
            elif item.status not in (ItemStatus.DIJALANKAN,
                                     ItemStatus.DISETUJUI):
                raise StateError(
                    f"build item with status {item.status.value} "
                    "cannot be completed")
            item.status = ItemStatus.DONE
            item.result = result
            if reply is not None:
                item.reply = str(reply)
            self._trace("complete", lane=item.lane.value, item_id=item_id,
                        result=result, reply=reply)
            return item

    def cancel_item(self, item_id: str) -> Envelope:
        with self._lock:
            item = self._get_item(item_id)
            if item.status in (ItemStatus.DONE, ItemStatus.DITOLAK,
                               ItemStatus.DIBATALKAN):
                raise StateError(f"item {item_id} is already {item.status.value}")
            item.status = ItemStatus.DIBATALKAN
            for approval in self._approvals.values():
                if approval.item_id == item_id and not approval.consumed:
                    approval.consumed = True
                    approval.decision = "cancelled"
            self._trace("cancel_item", lane=item.lane.value, item_id=item_id)
            return item

    def cancel(self) -> None:
        """Stop: set cancel token dan batalkan yang masih antre/menunggu
        approval. Yang DIJALANKAN berhenti di checkpoint berikutnya lewat
        token (guard_write / raise_if_cancelled), bukan di tengah write."""
        with self._lock:
            self.cancel_token.cancel()
            for item in self._items.values():
                if item.status in (ItemStatus.ANTRE, ItemStatus.DISETUJUI):
                    item.status = ItemStatus.DIBATALKAN
            for approval in self._approvals.values():
                if not approval.consumed:
                    approval.consumed = True
                    approval.decision = "cancelled"
            self._trace("cancel")

    def reset_cancel(self) -> CancelToken:
        with self._lock:
            self.cancel_token = CancelToken()
            self._trace("reset_cancel")
            return self.cancel_token

    # -- browser wiring -------------------------------------------------------

    def browser_propose(self, action: str, url: str,
                        target: str = "") -> BrowserProposal:
        """Propose aksi browser; aksi mutating masuk approval pending sesi
        yang sama dengan build (satu pintu approval card)."""
        with self._lock:
            proposal = self.browser.propose(action, url, target)
            if proposal.requires_approval:
                item = self._new_item(
                    Lane.BUILD, "browser",
                    f"browser {proposal.action} {proposal.origin} {target}".strip(),
                    None, provenance={"proposal_id": proposal.proposal_id})
                self._new_approval(item, "browser", item.text,
                                   ref=proposal.proposal_id)
            self._trace("browser_propose_session", lane=Lane.BUILD.value,
                        action=proposal.action, origin=proposal.origin,
                        proposal_id=proposal.proposal_id,
                        provider_available=self.browser.available)
            return proposal

    def browser_execute(self, proposal_id: str) -> dict[str, Any]:
        with self._lock:
            self.cancel_token.raise_if_cancelled()
            return self.browser.execute(proposal_id)

    # -- state bersama --------------------------------------------------------

    def state(self) -> dict[str, Any]:
        """Snapshot satu core untuk web/TUI/CLI. Semua teks teredaksi."""
        with self._lock:
            return {
                "model": self._model,
                "effort": self._effort.value,
                "effort_budget": self.effort_budget,
                "mode": self._mode.value,
                "turn_id": self._turn_id,
                "scope_hash": self._scope_hash,
                "seq": self._seq,
                "cancelled": self.cancel_token.cancelled,
                "items": [i.snapshot() for i in self._ordered_items()],
                "approval_pending": [a.snapshot()
                                     for a in self.approval_pending()],
                "options": [o.snapshot() for o in self._options.values()],
                "browser": self.browser.status(),
            }


# ---------------------------------------------------------------- TUI

@dataclass
class TuiEvent:
    kind: str   # text|enter|ctrl_enter|backspace|ctrl_c|ctrl_d|tab|
                # shift_tab|arrow_up|arrow_down|arrow_left|arrow_right|
                # escape|unknown
    text: str = ""


_CSI_KEYS = {
    "[A": "arrow_up", "[B": "arrow_down", "[C": "arrow_right",
    "[D": "arrow_left", "[Z": "shift_tab",
    "[13;5u": "ctrl_enter", "[13;5~": "ctrl_enter",
    "[13;2u": "enter",
}


def parse_tui_input(data: "bytes | str") -> list[TuiEvent]:
    """Parse byte raw terminal jadi event. \\r = Enter, \\n = Ctrl+Enter
    (konvensi raw mode), CSI-u Ctrl+Enter juga dikenali. Urutan tak
    dikenal jadi event unknown, tidak pernah crash."""
    if isinstance(data, bytes):
        text = data.decode("utf-8", errors="replace")
    else:
        text = str(data)
    events: list[TuiEvent] = []
    buf: list[str] = []

    def flush() -> None:
        if buf:
            events.append(TuiEvent("text", "".join(buf)))
            buf.clear()

    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\x1b":
            flush()
            rest = text[i + 1:]
            matched = None
            for seq, kind in _CSI_KEYS.items():
                if rest.startswith(seq):
                    matched = (seq, kind)
                    break
            if matched:
                events.append(TuiEvent(matched[1]))
                i += 1 + len(matched[0])
            elif rest.startswith("["):
                m = re.match(r"\[[0-9;]*[~A-Za-z]", rest)
                raw = m.group(0) if m else rest
                events.append(TuiEvent("unknown", "\x1b" + raw))
                i += 1 + len(raw)
            elif rest:
                events.append(TuiEvent("escape"))
                i += 1
            else:
                events.append(TuiEvent("escape"))
                i += 1
            continue
        simple = {"\r": "enter", "\n": "ctrl_enter", "\x7f": "backspace",
                  "\x08": "backspace", "\x03": "ctrl_c", "\x04": "ctrl_d",
                  "\t": "tab"}
        if ch in simple:
            flush()
            events.append(TuiEvent(simple[ch]))
        elif ord(ch) < 0x20:
            flush()
            events.append(TuiEvent("unknown", ch))
        else:
            buf.append(ch)
        i += 1
    flush()
    return events


_ANSI = {"reset": "\x1b[0m", "bold": "\x1b[1m", "dim": "\x1b[2m",
         "green": "\x1b[32m", "yellow": "\x1b[33m", "red": "\x1b[31m",
         "cyan": "\x1b[36m",
         "accent": "\x1b[38;2;255;122;26m"}  # GUI --accent #ff7a1a
_CHIP_COLOR = {"DISCUSS": "cyan", "QUEUED": "yellow",
               "APPROVED": "green", "RUNNING": "green",
               "DONE": "dim", "REJECTED": "red",
               "CANCELLED": "red"}


def _clip(text: str, width: int) -> str:
    """Potong ke width dengan penanda ellipsis, bukan memotong
    diam-diam di tengah nilai sampai terbaca sebagai data utuh."""
    if len(text) <= width:
        return text
    return text[:max(1, width - 1)].rstrip() + "…"


def _wrap_fields(fields: list[str], width: int) -> list[str]:
    """Susun field header per baris utuh; field yang lebih panjang
    dari width di-clip berellipsis, field lain pindah baris."""
    lines: list[str] = []
    current = ""
    for field in fields:
        field = _clip(field, width)
        candidate = f"{current}  {field}" if current else field
        if len(candidate) <= width:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = field
    if current:
        lines.append(current)
    return lines or [""]


def render_tui(state: Mapping[str, Any], width: int = 80,
               height: int = 24, ansi: bool = True) -> str:
    """Render state core jadi layar TUI ANSI stdlib. Murni fungsi dari
    state() yang sama dengan web; resize aman lewat width/height.

    Kejujuran surface: footer hanya menjanjikan tombol yang benar-
    benar ditangani loop input CLI (Enter, /build, q); tidak ada
    klaim Ctrl+Enter karena loop baris tidak bisa membedakannya.
    Prompt tidak digambar di sini, loop CLI pemilik satu-satunya
    prompt. ansi=False (stdout bukan tty) = nol kode escape."""
    width = max(20, int(width))
    height = max(6, int(height))

    def paint(text: str, *styles: str) -> str:
        text = _clip(strip_terminal(text), width)
        if not ansi or not styles:
            return text
        return "".join(_ANSI[s] for s in styles) + text + _ANSI["reset"]

    id_lang = str(state.get("language", "")).lower().startswith(
        ("id", "bahasa", "indonesia"))
    scope = str(state.get("scope_hash", ""))[:8]
    model = state.get("model")
    if model in (None, "", "None"):
        model = (
        "belum dipilih" if id_lang else "not selected")
    mode = str(state.get("mode") or Mode.HYBRID.value)
    title = "MotherShip"
    if state.get("version"):
        title = f"MotherShip v{state['version']}"
    head = [paint(line, "bold", "accent") for line in _wrap_fields(
        [title, f"model={model}",
         f"effort={state.get('effort', '-')}", f"mode={mode}",
         f"scope={scope}", f"seq={state.get('seq', 0)}"], width)]
    head.append(paint("fleet: MotherShip captain · Drone one-shot · "
                      "Wingman lane (design)", "dim"))
    if state.get("cancelled"):
        head.append(paint(
            "STOP: sesi dibatalkan, aksi berikutnya berhenti"
            if id_lang else
            "STOP: session cancelled, next actions halted",
                           "bold", "red"))
    browser = state.get("browser") or {}
    head.append(paint(
        "browser: " + (
            ("tersedia" if id_lang else "available")
            if browser.get("available") else
            ("tidak tersedia (provider belum terpasang)"
             if id_lang else
             "unavailable (provider not installed)")), "dim"))
    head.append(paint("-" * min(width, 72), "dim"))

    body: list[str] = []
    items = list(state.get("items") or [])
    queued = 0
    for item in items:
        chip = status_label(item.get("chip") or item.get("status")
                            or "?")
        if chip == STATUS_LABELS[ItemStatus.ANTRE]:
            queued += 1
        lane = str(item.get("lane", "?"))
        badge = "Discuss" if lane == "discuss" else "Build"
        text = redact_text(str(item.get("text", ""))).replace("\n", " ")
        body.append(paint(f"[{chip}] ({badge}) {text}",
                          _CHIP_COLOR.get(chip, "dim")))
        if item.get("reply"):
            reply = redact_text(str(item["reply"])).replace("\n", " ")
            body.append(paint(f"  -> {reply}", "dim"))
    if queued:
        body.append(paint(
            f"QUEUED: {queued} item belum berjalan "
            "(menunggu jawaban/approval)" if id_lang else
            f"QUEUED: {queued} item(s) not running "
            "(waiting for reply/approval)", "yellow"))

    pending = list(state.get("approval_pending") or [])
    if pending:
        body.append(paint(f"Approval pending: {len(pending)}", "bold",
                          "yellow"))
        for approval in pending[:3]:
            summary = redact_text(str(approval.get("summary", "")))
            body.append(paint(
                f"  ? {approval.get('kind', '')}: {summary} "
                f"[{approval.get('approval_id', '')}]", "yellow"))

    if mode == Mode.BUILD.value:
        footer = ("Enter: Direct ke Build (approval) · q+Enter: Keluar"
                  if id_lang else
                  "Enter: Direct to Build (approval) · q+Enter: Quit")
    elif mode in (Mode.PLAN.value, Mode.DISCUSS.value):
        footer = ("Enter: Diskusi (read-only) · q+Enter: Keluar"
                  if id_lang else
                  "Enter: Discuss (read-only) · q+Enter: Quit")
    else:
        footer = ("Enter: Diskusi · /build <teks>: Direct ke Build "
                  "(approval) · q+Enter: Keluar" if id_lang else
                  "Enter: Discuss · /build <text>: Direct to Build "
                  "(approval) · q+Enter: Quit")
    foot = [paint("-" * min(width, 72), "dim"),
            paint(footer, "dim")]
    # Footer selalu terlihat: body yang dipangkas, bukan footer.
    budget = max(0, height - len(head) - len(foot))
    if len(body) > budget:
        body = body[len(body) - budget:] if budget else []
    return "\n".join(head + body + foot) + "\n"
