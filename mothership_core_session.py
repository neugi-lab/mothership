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
Permukaan TUI menimpa status itu dengan provider nyata GUI
(BrowserController.provider_status) dan berkata jujur bahwa drawer
GUI yang mengemudi, bukan TUI.

State bersama: SharedSessionStore (composer-session.json di home
aplikasi yang sama dengan GUI) menyimpan antrean + mode/model/
effort lintas quit/restart; kartu persetujuan tetap milik
decision-cards.json GUI dan diputus lewat resolve_decision yang
sama, item build TUI tertaut ke kartunya lewat provenance.

Stdlib saja, tanpa dependency baru. Python 3.10+.
"""
# Localization: Indonesian user-facing status vocabulary (ID+EN).


from __future__ import annotations

import codecs
import contextlib
import hashlib
import ipaddress
import json
import os
import re
import threading
import time
import unicodedata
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
    "SHARED_SESSION_FILE",
    "STATUS_LABELS",
    "SharedSessionStore",
    "StaleVerdictError",
    "StateError",
    "MODE_CYCLE",
    "TUI_COMMANDS",
    "TraceLog",
    "TuiEditor",
    "TuiEvent",
    "next_mode",
    "checkpoint_systems",
    "compute_scope_hash",
    "decision_card_summary",
    "scope_label",
    "parse_tui_input",
    "redact_obj",
    "redact_text",
    "display_width",
    "render_tui",
    "render_tui_prompt",
    "tui_completions",
    "tui_left_width",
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
    pemanggil di antar step, tidak di tengah write. (Bukan project
    checkpoint dan bukan session resume; lihat checkpoint_systems.)"""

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

    # -- tautan kartu keputusan GUI ------------------------------------------
    # Item build TUI diantrekan di sini DAN dimint sebagai kartu
    # keputusan GUI (decision-cards.json, pemilik MotherShipApp).
    # provenance["decision_id"] adalah tautannya; verdict kartu
    # (dari permukaan mana pun) disinkronkan balik ke item ini
    # supaya antrean persisten tidak pernah mengklaim status yang
    # sudah diputuskan di GUI, atau sebaliknya.

    def link_decision(self, item_id: str, decision_id: str) -> Envelope:
        with self._lock:
            item = self._get_item(item_id)
            item.provenance["decision_id"] = str(decision_id)
            self._trace("link_decision", lane=item.lane.value,
                        item_id=item_id, decision_id=str(decision_id))
            return item

    def sync_decision(self, item_id: str, card_status: str, *,
                      reply: Optional[str] = None,
                      executed: bool = False) -> Envelope:
        """Samakan status item dengan verdict kartu GUI-nya.

        approved + executed (efek kartu benar-benar dijalankan
        jalur resolve GUI, apa pun hasil akhirnya) -> DONE dengan
        reply berisi hasil jujurnya. approved tanpa eksekusi
        (kartu generik, hanya tercatat) -> APPROVED menunggu
        eksekutor. rejected/expired -> REJECTED. Status kartu
        pending tidak mengubah apa pun. Idempoten: item terminal
        tidak pernah dihidupkan lagi."""
        with self._lock:
            item = self._get_item(item_id)
            if item.status in (ItemStatus.DONE, ItemStatus.DITOLAK,
                               ItemStatus.DIBATALKAN):
                return item
            status = str(card_status).strip().lower()
            if status == "pending":
                return item
            for approval in self._approvals.values():
                if approval.item_id == item_id \
                        and not approval.consumed:
                    approval.consumed = True
                    approval.decision = (
                        "approved" if status in ("approved", "consumed")
                        else "rejected")
            if status in ("approved", "consumed"):
                # Discuss items never reach APPROVED/RUNNING.
                if item.lane == Lane.DISCUSS or \
                        item.kind == "discuss_msg":
                    item.provenance["decision_status"] = status
                    return item
                item.status = ItemStatus.DONE if executed \
                    else ItemStatus.DISETUJUI
            elif status in ("rejected", "expired"):
                item.status = ItemStatus.DITOLAK
            else:
                return item
            if reply is not None:
                item.reply = str(reply)
            item.provenance["decision_status"] = status
            self._trace("sync_decision", lane=item.lane.value,
                        item_id=item_id, card_status=status,
                        executed=executed)
            return item

    # -- persistensi sesi bersama ---------------------------------------------
    # Snapshot untuk SharedSessionStore (composer-session.json di
    # home aplikasi yang sama dengan GUI). Antrean, mode/model/
    # effort, dan tautan kartu selamat quit/restart dan pindah
    # permukaan. Teks item/reply disimpan apa adanya (file 0600 di
    # home privat, sama seperti chat-sessions.json GUI); redaksi
    # tetap berlaku untuk tampilan/trace, bukan untuk ingatan user
    # sendiri. Item RUNNING saat proses berhenti tidak pernah
    # dihidupkan sebagai "running": ia dibatalkan dengan alasan
    # tercatat, user mengantre ulang secara sadar.

    _PERSIST_ITEM_CAP = 200

    def snapshot_persistent(self) -> dict[str, Any]:
        with self._lock:
            items = self._ordered_items()
            if len(items) > self._PERSIST_ITEM_CAP:
                live = [i for i in items if i.status in (
                    ItemStatus.ANTRE, ItemStatus.DISETUJUI,
                    ItemStatus.DIJALANKAN, ItemStatus.DISKUSI)]
                done = [i for i in items if i not in live]
                keep = live + done[-(self._PERSIST_ITEM_CAP
                                     - len(live)):] \
                    if len(live) < self._PERSIST_ITEM_CAP else live
                items = sorted(keep, key=lambda i: i.seq)
            keep_ids = {i.item_id for i in items}
            return {
                "model": self._model,
                "effort": self._effort.value,
                "mode": self._mode.value,
                "turn_no": self._turn_no,
                "turn_id": self._turn_id,
                "scope_hash": self._scope_hash,
                "seq": self._seq,
                "items": [{
                    "item_id": i.item_id, "lane": i.lane.value,
                    "turn_id": i.turn_id,
                    "scope_hash": i.scope_hash, "seq": i.seq,
                    "idempotency_key": i.idempotency_key,
                    "kind": i.kind, "text": i.text,
                    "status": i.status.value,
                    "created_at": i.created_at,
                    "provenance": dict(i.provenance),
                    "reply": i.reply,
                } for i in items],
                "approvals": [{
                    "approval_id": a.approval_id,
                    "item_id": a.item_id, "kind": a.kind,
                    "summary": a.summary,
                    "scope_hash": a.scope_hash,
                    "created_at": a.created_at, "ref": a.ref,
                    "consumed": a.consumed,
                    "decision": a.decision,
                } for a in self._approvals.values()
                    if a.item_id in keep_ids],
                "options": [{
                    "option_id": o.option_id, "label": o.label,
                    "lane": o.lane.value,
                    "scope_hash": o.scope_hash,
                    "turn_id": o.turn_id, "consumed": o.consumed,
                } for o in self._options.values()],
                "promoted": sorted(self._promoted & keep_ids),
            }

    @classmethod
    def restore_persistent(cls, data: Any, **kwargs: Any
                           ) -> "CoreSession":
        """Bangun sesi dari snapshot_persistent(). Fail-closed:
        bentuk apa pun yang tidak dikenal -> CoreError, tidak ada
        tebakan dan tidak ada state setengah jadi."""
        if not isinstance(data, dict):
            raise CoreError("shared session snapshot is not an object")
        try:
            session = cls(
                model=data.get("model") or None,
                effort=data.get("effort") or "default",
                mode=data.get("mode") or "hybrid", **kwargs)
            seq = data["seq"]
            turn_no = data["turn_no"]
            if not isinstance(seq, int) or isinstance(seq, bool) \
                    or seq < 0 or not isinstance(turn_no, int) \
                    or isinstance(turn_no, bool) or turn_no < 0:
                raise CoreError("shared session counters are invalid")
            items: dict[str, Envelope] = {}
            by_key: dict[str, str] = {}
            for raw in data["items"]:
                item = Envelope(
                    item_id=str(raw["item_id"]),
                    lane=Lane(str(raw["lane"])),
                    turn_id=str(raw["turn_id"]),
                    scope_hash=str(raw["scope_hash"]),
                    seq=int(raw["seq"]),
                    idempotency_key=str(raw["idempotency_key"]),
                    kind=str(raw["kind"]), text=str(raw["text"]),
                    status=ItemStatus(str(raw["status"])),
                    created_at=float(raw.get("created_at") or 0.0),
                    provenance=dict(raw.get("provenance") or {}),
                    reply=(str(raw["reply"])
                           if raw.get("reply") else None))
                if item.status is ItemStatus.DIJALANKAN:
                    item.status = ItemStatus.DIBATALKAN
                    item.provenance["interrupted_by_restart"] = True
                    if not item.reply:
                        item.reply = (
                            "Interrupted by a restart before the "
                            "outcome was recorded; nothing is "
                            "claimed done. Queue it again if it "
                            "is still wanted.")
                if item.item_id in items:
                    raise CoreError("duplicate item in shared session")
                items[item.item_id] = item
                by_key[item.idempotency_key] = item.item_id
            approvals: dict[str, Approval] = {}
            for raw in data["approvals"]:
                approval = Approval(
                    approval_id=str(raw["approval_id"]),
                    item_id=str(raw["item_id"]),
                    kind=str(raw["kind"]),
                    summary=str(raw["summary"]),
                    scope_hash=str(raw["scope_hash"]),
                    created_at=float(raw.get("created_at") or 0.0),
                    ref=raw.get("ref"),
                    consumed=bool(raw.get("consumed")),
                    decision=raw.get("decision"))
                approvals[approval.approval_id] = approval
            options: dict[str, Option] = {}
            for raw in data["options"]:
                option = Option(
                    option_id=str(raw["option_id"]),
                    label=str(raw["label"]),
                    lane=Lane(str(raw["lane"])),
                    scope_hash=str(raw["scope_hash"]),
                    turn_id=str(raw["turn_id"]),
                    consumed=bool(raw.get("consumed")))
                options[option.option_id] = option
            promoted = {str(p) for p in data.get("promoted") or []}
        except CoreError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise CoreError(
                f"shared session snapshot is malformed ({exc})"
            ) from None
        session._seq = seq
        session._turn_no = turn_no
        session._turn_id = str(data.get("turn_id")
                               or f"turn_{turn_no}")
        session._scope_hash = str(data.get("scope_hash")
                                  or compute_scope_hash(""))
        session._items = items
        session._by_idempotency = by_key
        session._approvals = approvals
        session._options = options
        session._promoted = promoted
        return session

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


# ---------------------------------------------------------------- store bersama
#
# Satu file di home aplikasi yang sama dengan GUI
# (~/.neugi-mothership): composer-session.json. Ini BUKAN salinan
# store GUI: antrean composer memang belum punya pemilik persisten
# (chat-sessions.json milik percakapan, decision-cards.json milik
# kartu persetujuan, settings.json milik pengaturan). File ini
# pemilik antrean + pilihan mode/model/effort + tautan sesi chat,
# supaya GUI bisa mengadopsinya tanpa migrasi. Tulis atomik
# (temp se-direktori + fsync + replace, mode 0600) di bawah lock
# antar-proses portabel yang sama dengan store lain; baca
# fail-closed: file rusak tidak pernah ditimpa diam-diam.

SHARED_SESSION_FILE = "composer-session.json"
_SHARED_SESSION_VERSION = 1


@contextlib.contextmanager
def _store_lock(path: Path):
    """Lock eksklusif antar-proses pada file lock pendamping.

    Memakai mothership_portable_lock (pemilik lock portabel repo
    ini) bila tersedia; core tetap bisa berdiri sendiri dengan
    fcntl/msvcrt. Tanpa keduanya: fail-closed, jangan jalan
    tanpa lock."""
    lock_path = path.with_suffix(path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    if lock_path.is_symlink():
        raise CoreError(
            f"shared session lock {lock_path} is a symlink; "
            "refusing to follow it")
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT
                 | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            from mothership_portable_lock import flock_exclusive
        except ImportError:
            flock_exclusive = None
        if flock_exclusive is not None:
            flock_exclusive(fd)
        else:
            try:
                import fcntl
            except ImportError:
                try:
                    import msvcrt
                except ImportError:
                    raise CoreError(
                        "no file-lock implementation on this "
                        "platform; refusing to save unlocked"
                    ) from None
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


class SharedSessionStore:
    """Pemilik persisten antrean composer + mode/model/effort.

    load() -> dokumen atau None (belum ada file; tidak membuat
    apa pun). save() menggabung item per item_id di bawah lock
    (union, penulis lokal menang per item) supaya dua TUI yang
    terbuka bersamaan tidak saling menghapus antrean; mode/
    model/effort penulis terakhir menang. Dokumen rusak di disk
    membuat save() menolak: file tidak ditimpa, pemanggil
    melaporkan dan jalan in-memory saja."""

    def __init__(self, home: "str | Path") -> None:
        self.home = Path(home).expanduser()
        self.path = self.home / SHARED_SESSION_FILE

    def load(self) -> Optional[dict[str, Any]]:
        if not self.path.exists():
            return None
        if self.path.is_symlink() or not self.path.is_file():
            raise CoreError(
                f"shared session store {self.path} is not a "
                "regular file; refusing to load it")
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise CoreError(
                f"shared session store is unreadable ({exc}); "
                "it was left untouched") from None
        if not isinstance(doc, dict) \
                or doc.get("version") != _SHARED_SESSION_VERSION \
                or not isinstance(doc.get("session"), dict):
            raise CoreError(
                "shared session store has an unknown shape; "
                "it was left untouched")
        return doc

    @staticmethod
    def _merge(old: Optional[dict[str, Any]],
               new: dict[str, Any]) -> dict[str, Any]:
        if not old:
            return new
        merged = dict(new)
        old_s = old.get("session") or {}
        new_s = dict(new.get("session") or {})
        items = {i["item_id"]: i
                 for i in old_s.get("items") or []
                 if isinstance(i, dict) and i.get("item_id")}
        _terminal = {"selesai", "ditolak", "dibatalkan",
                     "done", "rejected", "cancelled"}
        for item in new_s.get("items") or []:
            if isinstance(item, dict) and item.get("item_id"):
                old_item = items.get(item["item_id"])
                if old_item and str(old_item.get("status")) \
                        in _terminal and str(item.get("status")) \
                        not in _terminal:
                    continue
                items[item["item_id"]] = item
        new_s["items"] = sorted(
            items.values(),
            key=lambda i: (i.get("seq") or 0, i["item_id"]))
        approvals = {a["approval_id"]: a
                     for a in old_s.get("approvals") or []
                     if isinstance(a, dict)
                     and a.get("approval_id")}
        for approval in new_s.get("approvals") or []:
            if isinstance(approval, dict) \
                    and approval.get("approval_id"):
                old_a = approvals.get(approval["approval_id"])
                if old_a and old_a.get("consumed") \
                        and not approval.get("consumed"):
                    continue
                approvals[approval["approval_id"]] = approval
        new_s["approvals"] = list(approvals.values())
        options = {o["option_id"]: o
                   for o in old_s.get("options") or []
                   if isinstance(o, dict) and o.get("option_id")}
        for option in new_s.get("options") or []:
            if isinstance(option, dict) and option.get("option_id"):
                old_o = options.get(option["option_id"])
                if old_o and old_o.get("consumed") \
                        and not option.get("consumed"):
                    continue
                options[option["option_id"]] = option
        new_s["options"] = list(options.values())
        new_s["promoted"] = sorted(
            set(old_s.get("promoted") or [])
            | set(new_s.get("promoted") or []))
        new_s["seq"] = max(int(old_s.get("seq") or 0),
                           int(new_s.get("seq") or 0))
        merged["session"] = new_s
        if not merged.get("chat_session_id"):
            merged["chat_session_id"] = old.get("chat_session_id")
        return merged

    def save(self, session: CoreSession,
             chat_session_id: Optional[str] = None) -> None:
        doc = {"version": _SHARED_SESSION_VERSION,
               "session": session.snapshot_persistent(),
               "chat_session_id": chat_session_id}
        with _store_lock(self.path):
            merged = self._merge(self.load(), doc)
            text = json.dumps(merged, ensure_ascii=False,
                              sort_keys=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            if tmp.is_symlink():
                tmp.unlink()
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "w", encoding="utf-8",
                           newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            tmp.replace(self.path)
            if os.name != "nt":
                try:
                    dir_fd = os.open(self.path.parent, os.O_RDONLY)
                    try:
                        os.fsync(dir_fd)
                    finally:
                        os.close(dir_fd)
                except OSError:
                    pass


# ---------------------------------------------------------------- kartu manusia
#
# Kartu persetujuan GUI ditampilkan di TUI sebagai ringkasan
# manusia + scope + diff ringkas bila datanya ada, bukan ID
# mentah. View kartu datang dari MotherShipApp._decision_view
# (satu pemilik bentuk kartu); fungsi ini hanya menerjemahkan
# view itu ke baris teks, tidak membaca store sendiri.

_SCOPE_LABELS = {
    "workspace:file-write": "write one workspace file",
    "browser:external": "external browser action",
    "mcp:tool-call": "MCP tool call",
    "computer:desktop": "desktop action",
    "workspace:checkpoint-restore": "restore project checkpoint",
    "frigate:agent-run": "Frigate agent run (one model call)",
}


def scope_label(scope: str) -> str:
    """Nama manusia untuk scope kartu; scope tak dikenal
    ditampilkan apa adanya, tidak dikarang."""
    return _SCOPE_LABELS.get(str(scope), str(scope))


def decision_card_summary(view: Mapping[str, Any],
                          max_diff_lines: int = 6) -> list[str]:
    """Baris ringkasan satu kartu persetujuan untuk TUI.

    Baris pertama aksi manusianya, lalu scope, detail bila beda
    dari aksi, ringkasan diff file-write (path, +/-, potongan
    diff) atau argumen MCP teredaksi bila ada, dan efek jujur
    dari view. ID kartu tidak pernah jadi judul."""
    lines: list[str] = []
    action = redact_text(str(view.get("action") or "Approval"))
    lines.append(action)
    scope = str(view.get("scope") or "")
    if scope:
        label = scope_label(scope)
        project = view.get("project_name")
        lines.append(f"scope: {label}"
                     + (f" · project {project}" if project else ""))
    detail = redact_text(str(view.get("detail") or "")).strip()
    if detail and detail != action:
        lines.append(detail)
    write = view.get("file_write")
    if isinstance(write, Mapping):
        adds = write.get("additions")
        dels = write.get("deletions")
        counts = ""
        if isinstance(adds, int) and isinstance(dels, int):
            counts = f" · +{adds}/-{dels} lines"
        lines.append(
            f"file: {write.get('path') or 'proposed path'}"
            f" ({'new file' if write.get('is_new') else 'edit'}"
            f"{counts})")
        diff = str(write.get("diff") or "").splitlines()
        shown = [redact_text(line) for line in diff
                 if line[:1] in "+-" and line[:3] not in ("+++", "---")]
        for line in shown[:max_diff_lines]:
            lines.append(line)
        if len(shown) > max_diff_lines \
                or write.get("diff_truncated"):
            lines.append("diff truncated; full diff is on the "
                         "GUI card")
    mcp = view.get("mcp_call")
    if isinstance(mcp, Mapping):
        lines.append(
            f"tool: {mcp.get('tool') or 'tool'} on "
            f"{mcp.get('server_id') or 'server'}")
        args = mcp.get("arguments")
        if args:
            lines.append("arguments: " + redact_text(
                json.dumps(args, ensure_ascii=False,
                           sort_keys=True, default=str))[:300])
    restore = view.get("checkpoint_restore")
    if isinstance(restore, Mapping) and restore.get("label"):
        lines.append(
            f"project checkpoint: {restore['label']}")
    expires = view.get("expires_at")
    if isinstance(expires, (int, float)):
        import time as _time
        left = max(0, int(expires - _time.time()))
        lines.append(
            f"expires in {left // 60}:{left % 60:02d} · "
            "single-use")
    effect = redact_text(str(view.get("effect") or "")).strip()
    if effect:
        lines.append(effect)
    return lines


def checkpoint_systems() -> tuple[tuple[str, str], ...]:
    """Tiga sistem yang dulu bertabrakan di kata "checkpoint".

    Satu kosakata manusia untuk GUI/TUI/CLI: project checkpoint
    (shadow-git workspace, rewind proyek), evolution checkpoint
    (gerbang evolusi organism), session resume (sesi tersimpan
    yang dilanjutkan). Nama pendeknya tidak pernah dipakai
    sendirian di permukaan TUI."""
    return (
        ("project checkpoint",
         "shadow-git rewind timeline of one project; restore "
         "needs an approval card"),
        ("evolution checkpoint",
         "organism evolution gate snapshots; rollback stays "
         "in the evolution gate"),
        ("session resume",
         "saved conversations you can continue; not a "
         "checkpoint of files"),
    )


# ---------------------------------------------------------------- TUI
#
# Claude-Code-grade comfort, MotherShip semantics: one calm
# transcript, a boxed prompt pinned under it, a one-line status
# bar, slash commands with completion, history, multiline,
# shift+tab mode cycling and inline approval. No kitchen jargon
# on the face (scope hash, seq, fleet, raw approval ids stay in
# state/trace, not in the user's eyes). Honesty is unchanged:
# queued items are never called running, and the TUI never
# promises a key the active loop cannot receive.

@dataclass
class TuiEvent:
    kind: str   # text|enter|ctrl_enter|alt_enter|backspace|delete|
                # ctrl_c|ctrl_d|ctrl_a|ctrl_e|ctrl_k|ctrl_u|ctrl_w|
                # ctrl_l|tab|shift_tab|arrow_*|home|end|word_left|
                # word_right|paste|escape|unknown
    text: str = ""


_CSI_KEYS = {
    "[A": "arrow_up", "[B": "arrow_down", "[C": "arrow_right",
    "[D": "arrow_left", "[Z": "shift_tab",
    "[H": "home", "[F": "end", "[1~": "home", "[4~": "end",
    "[3~": "delete", "[3;5~": "delete_word",
    "[1;5C": "word_right", "[1;5D": "word_left",
    "[5C": "word_right", "[5D": "word_left",
    "[13;5u": "ctrl_enter", "[13;5~": "ctrl_enter",
    "[13;3u": "alt_enter", "[13;2u": "enter",
}
_CTRL_KEYS = {"\r": "enter", "\n": "ctrl_enter",
              "\x7f": "backspace", "\x08": "backspace",
              "\x03": "ctrl_c", "\x04": "ctrl_d", "\x01": "ctrl_a",
              "\x05": "ctrl_e", "\x0b": "ctrl_k", "\x15": "ctrl_u",
              "\x17": "ctrl_w", "\x0c": "ctrl_l", "\t": "tab"}


def parse_tui_input(data: "bytes | str") -> list[TuiEvent]:
    """Parse raw terminal bytes into events. \\r = Enter, \\n =
    Ctrl+Enter (raw-mode convention), CSI-u variants recognised,
    bracketed paste kept as one paste event, alt+enter / alt+b /
    alt+f recognised. Unknown sequences become unknown events,
    never a crash and never literal escape bytes in the buffer."""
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
            if rest.startswith("[200~"):
                end = rest.find("\x1b[201~", 5)
                if end < 0:
                    events.append(TuiEvent("paste", rest[5:]))
                    i = len(text)
                else:
                    events.append(TuiEvent("paste", rest[5:end]))
                    i += 1 + end + 6
                continue
            matched = None
            for seq, kind in sorted(_CSI_KEYS.items(),
                                    key=lambda kv: -len(kv[0])):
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
            elif rest[:1] in ("\r", "\n"):
                events.append(TuiEvent("alt_enter"))
                i += 2
            elif rest[:1] == "b":
                events.append(TuiEvent("word_left"))
                i += 2
            elif rest[:1] == "f":
                events.append(TuiEvent("word_right"))
                i += 2
            elif rest[:1] == "\x7f":
                events.append(TuiEvent("delete_word"))
                i += 2
            else:
                events.append(TuiEvent("escape"))
                i += 1
            continue
        if ch in _CTRL_KEYS:
            flush()
            events.append(TuiEvent(_CTRL_KEYS[ch]))
        elif ord(ch) < 0x20:
            flush()
            events.append(TuiEvent("unknown", ch))
        else:
            buf.append(ch)
        i += 1
    flush()
    return events


class TuiInputDecoder:
    """Stateful TUI input decoder (audit v0.10.23).

    Raw reads do not respect UTF-8 or escape-sequence
    boundaries; feed() holds an incomplete tail (split
    character, CSI prefix, bracketed paste) until the rest
    arrives or flush() is called on idle.
    """

    _PASTE_CAP = 1024 * 1024

    def __init__(self):
        self._utf8 = codecs.getincrementaldecoder(
            "utf-8")("replace")
        self._pending = ""

    def feed(self, data):
        if isinstance(data, bytes):
            text = self._pending + self._utf8.decode(data)
        else:
            text = self._pending + str(data)
        hold = ""
        start = text.find("\x1b[200~")
        if start >= 0 and "\x1b[201~" not in text[start:]:
            if len(text) - start <= self._PASTE_CAP:
                hold, text = text[start:], text[:start]
        else:
            match = re.search(r"\x1b(?:\[[0-9;]*)?$", text)
            if match:
                hold, text = match.group(0), text[:match.start()]
        self._pending = hold
        return parse_tui_input(text) if text else []

    def flush(self):
        text = self._pending + self._utf8.decode(b"", True)
        self._pending = ""
        self._utf8.reset()
        return parse_tui_input(text) if text else []


# Slash commands the TUI loop actually implements. One list for
# completion, /help and tests; a command not here is not promised.
TUI_COMMANDS: tuple[tuple[str, str], ...] = (
    ("/help", "show keys and commands"),
    ("/mode", "show or set mode: hybrid plan discuss build"),
    ("/model", "show or set the model name"),
    ("/effort", "show or set effort: low default high max"),
    ("/build", "queue a build item for approval"),
    ("/run", "run the oldest queued discuss item"),
    ("/approve", "approve the pending approval card"),
    ("/reject", "reject the pending approval card"),
    ("/status", "session, queue and approval summary"),
    ("/queue", "queued discuss/build items"),
    ("/activity", "queue, approvals with expiry, helper"),
    ("/modules", "installed custom apps"),
    ("/history", "this session's items"),
    ("/browser", "browser status"),
    ("/organism", "organism, memory, sessions status"),
    ("/memory", "stored memory count"),
    ("/checkpoint", "project/evolution checkpoints, session resume"),
    ("/clear", "clear the transcript view"),
    ("/quit", "leave the TUI"),
)


def tui_completions(buffer: str) -> list[tuple[str, str]]:
    """Slash-command completions for the current buffer. Only
    while typing the command word itself (no space yet)."""
    text = str(buffer)
    if not text.startswith("/") or " " in text or "\n" in text:
        return []
    return [(name, hint) for name, hint in TUI_COMMANDS
            if name.startswith(text)]


class TuiEditor:
    """Pure prompt editor: buffer, cursor, history, completion.
    The CLI loop owns the terminal; this owns the editing, so
    every key is unit-testable without a tty."""

    def __init__(self, history: Optional[list[str]] = None) -> None:
        self.buffer = ""
        self.cursor = 0
        self.history: list[str] = list(history or [])
        self._hist_at: Optional[int] = None
        self._draft = ""
        self.menu_at = 0

    # -- helpers ---------------------------------------------------
    def _set(self, text: str, cursor: Optional[int] = None) -> None:
        self.buffer = text
        self.cursor = len(text) if cursor is None else max(
            0, min(cursor, len(text)))
        self.menu_at = 0

    def insert(self, text: str) -> None:
        text = strip_terminal(str(text)).replace("\r\n", "\n") \
            .replace("\r", "\n")
        self._set(self.buffer[:self.cursor] + text +
                  self.buffer[self.cursor:],
                  self.cursor + len(text))
        self._hist_at = None

    def take(self) -> str:
        text = self.buffer.strip()
        if text and (not self.history or self.history[-1] != text):
            self.history.append(text)
        self._set("")
        self._hist_at = None
        return text

    def clear(self) -> bool:
        had = bool(self.buffer)
        self._set("")
        self._hist_at = None
        return had

    # -- key handling ----------------------------------------------
    def handle(self, event: TuiEvent) -> Optional[str]:
        """Apply one event. Returns an action for the loop:
        submit|submit_direct|quit|clear_screen|cycle_mode|
        menu_accept|None. Editing keys return None."""
        kind = event.kind
        buf, cur = self.buffer, self.cursor
        if kind in ("text", "paste"):
            self.insert(event.text)
        elif kind == "alt_enter":
            self.insert("\n")
        elif kind == "enter":
            if buf.endswith("\\") and not buf.endswith("\\\\"):
                self._set(buf[:-1] + "\n")
            elif self._menu_open() and self._menu_exact() is None:
                return "menu_accept"
            else:
                return "submit"
        elif kind == "ctrl_enter":
            return "submit_direct"
        elif kind == "backspace":
            if cur:
                self._set(buf[:cur - 1] + buf[cur:], cur - 1)
        elif kind == "delete":
            if cur < len(buf):
                self._set(buf[:cur] + buf[cur + 1:], cur)
        elif kind in ("delete_word", "ctrl_w"):
            start = self._word_left_at()
            self._set(buf[:start] + buf[cur:], start)
        elif kind == "arrow_left":
            self.cursor = max(0, cur - 1)
        elif kind == "arrow_right":
            self.cursor = min(len(buf), cur + 1)
        elif kind == "word_left":
            self.cursor = self._word_left_at()
        elif kind == "word_right":
            self.cursor = self._word_right_at()
        elif kind in ("home", "ctrl_a"):
            self.cursor = buf.rfind("\n", 0, cur) + 1
        elif kind in ("end", "ctrl_e"):
            nxt = buf.find("\n", cur)
            self.cursor = len(buf) if nxt < 0 else nxt
        elif kind == "ctrl_k":
            self._set(buf[:cur], cur)
        elif kind == "ctrl_u":
            self._set(buf[cur:], 0)
        elif kind == "ctrl_l":
            return "clear_screen"
        elif kind == "ctrl_c":
            if self.clear():
                return None
            return "quit"
        elif kind == "ctrl_d":
            if not buf:
                return "quit"
            if cur < len(buf):
                self._set(buf[:cur] + buf[cur + 1:], cur)
        elif kind == "shift_tab":
            return "cycle_mode"
        elif kind == "tab":
            self._complete()
        elif kind == "arrow_up":
            if self._menu_open():
                self.menu_at = max(0, self.menu_at - 1)
            else:
                self._history(-1)
        elif kind == "arrow_down":
            if self._menu_open():
                self.menu_at = min(len(tui_completions(buf)) - 1,
                                   self.menu_at + 1)
            else:
                self._history(1)
        elif kind == "escape":
            if self._menu_open():
                self._set(buf + " ")  # closes the menu, keeps text
            else:
                self.clear()
        return None

    def _word_left_at(self) -> int:
        i = self.cursor
        while i and self.buffer[i - 1] in " \n":
            i -= 1
        while i and self.buffer[i - 1] not in " \n":
            i -= 1
        return i

    def _word_right_at(self) -> int:
        i, n = self.cursor, len(self.buffer)
        while i < n and self.buffer[i] in " \n":
            i += 1
        while i < n and self.buffer[i] not in " \n":
            i += 1
        return i

    def _history(self, step: int) -> None:
        if not self.history:
            return
        if self._hist_at is None:
            if step > 0:
                return
            self._draft = self.buffer
            self._hist_at = len(self.history) - 1
        else:
            self._hist_at += step
            if self._hist_at >= len(self.history):
                self._hist_at = None
                self._set(self._draft)
                return
            self._hist_at = max(0, self._hist_at)
        self._set(self.history[self._hist_at])

    def _menu_open(self) -> bool:
        return bool(tui_completions(self.buffer)) and \
            self.buffer not in dict(TUI_COMMANDS)

    def _menu_exact(self) -> Optional[str]:
        names = [n for n, _ in tui_completions(self.buffer)]
        return self.buffer if self.buffer in names else None

    def _complete(self) -> None:
        options = tui_completions(self.buffer)
        if not options:
            return
        if len(options) == 1:
            self._set(options[0][0] + " ")
            return
        names = [n for n, _ in options]
        prefix = names[0]
        for name in names[1:]:
            while not name.startswith(prefix):
                prefix = prefix[:-1]
        if len(prefix) > len(self.buffer):
            self._set(prefix)
        else:
            picked = options[min(self.menu_at, len(options) - 1)][0]
            self._set(picked + " ")

    def accept_menu(self) -> None:
        options = tui_completions(self.buffer)
        if options:
            picked = options[min(self.menu_at, len(options) - 1)][0]
            self._set(picked + " ")


_ANSI = {"reset": "\x1b[0m", "bold": "\x1b[1m", "dim": "\x1b[2m",
         "green": "\x1b[32m", "yellow": "\x1b[33m", "red": "\x1b[31m",
         "cyan": "\x1b[36m",
         "accent": "\x1b[38;2;255;122;26m"}  # GUI --accent #ff7a1a
_CHIP_COLOR = {"DISCUSS": "cyan", "QUEUED": "yellow",
               "APPROVED": "green", "RUNNING": "green",
               "DONE": "dim", "REJECTED": "red",
               "CANCELLED": "red"}
# Shift+Tab cycle: everyday hybrid first, read-only next, build last.
MODE_CYCLE: tuple[str, ...] = ("hybrid", "plan", "discuss", "build")


def next_mode(mode: str) -> str:
    try:
        at = MODE_CYCLE.index(str(mode))
    except ValueError:
        return MODE_CYCLE[0]
    return MODE_CYCLE[(at + 1) % len(MODE_CYCLE)]


def _char_width(ch: str) -> int:
    """Terminal cells for one character: wide/fullwidth = 2,
    combining marks, variation selectors, ZWJ/ZWNJ and other
    format chars = 0, everything else = 1. Approximation of
    wcwidth with stdlib only; emoji ZWJ sequences count their
    parts, which errs on reserving space, never overflowing."""
    if unicodedata.combining(ch) or ch in "\u200c\u200d\ufe0e\ufe0f":
        return 0
    if unicodedata.category(ch) in ("Mn", "Me", "Cf"):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1


def display_width(text: str) -> int:
    """Width in terminal cells (ANSI already stripped by caller
    or strip_terminal). len() lies for CJK/emoji/combining text;
    every clip, pad and cursor column in the TUI uses this."""
    return sum(_char_width(ch) for ch in str(text)
               if ch not in "\n\t")


def _take_cells(text: str, cells: int) -> tuple[str, str]:
    """Split text into (head fitting in `cells`, rest). A wide
    char that would straddle the edge goes to the rest whole."""
    out, used = [], 0
    for at, ch in enumerate(text):
        w = _char_width(ch)
        if used + w > cells:
            return "".join(out), text[at:]
        out.append(ch)
        used += w
    return "".join(out), ""


def _pad(text: str, width: int) -> str:
    """ljust by terminal cells, not code points."""
    return text + " " * max(0, width - display_width(text))


def _clip(text: str, width: int) -> str:
    """Clip to width cells with an ellipsis marker, never
    silently mid-value as if the data were whole."""
    if display_width(text) <= width:
        return text
    head, _ = _take_cells(text, max(1, width - 1))
    return head.rstrip() + "…"


def _wrap(text: str, width: int, indent: str = "") -> list[str]:
    """Word-wrap plain text to width cells with a hanging
    indent. Long words are hard-split on cell boundaries;
    nothing is dropped."""
    width = max(10, width)
    indent_w = display_width(indent)
    lines: list[str] = []
    for raw in str(text).split("\n"):
        words = raw.split(" ")
        line = indent
        for word in words:
            while display_width(word) > width - indent_w:
                room = width - display_width(line)
                if room <= 0:
                    lines.append(line.rstrip())
                    line = indent
                    room = width - indent_w
                head, word = _take_cells(word, room)
                if not head:  # wide char, 1 cell left: break line
                    lines.append(line.rstrip())
                    line = indent
                    continue
                line += head
                lines.append(line.rstrip())
                line = indent
            cand = line + word if line.strip() == "" \
                else line + " " + word
            if display_width(cand) <= width:
                line = cand
            else:
                lines.append(line.rstrip())
                line = indent + word
        lines.append(line.rstrip())
    return lines or [indent.rstrip()]


def _id_lang(state: Mapping[str, Any]) -> bool:
    return str(state.get("language", "")).lower().startswith(
        ("id", "bahasa", "indonesia"))


def _model_label(state: Mapping[str, Any]) -> str:
    model = state.get("model")
    if model in (None, "", "None"):
        return "belum dipilih" if _id_lang(state) else "no model yet"
    return str(model)


def _transcript_lines(state: Mapping[str, Any], width: int,
                      paint: Callable[..., str],
                      notices: "list[str] | tuple[str, ...]" = (),
                      view_from: int = 0) -> list[str]:
    """Calm transcript: ❯ what you sent, ● what MotherShip did
    with it, one approval card when a decision is owed."""
    id_lang = _id_lang(state)
    lines: list[str] = []
    items = list(state.get("items") or [])[view_from:]
    for item in items:
        chip = status_label(item.get("chip") or item.get("status")
                            or "?")
        lane = str(item.get("lane", "?"))
        text = redact_text(str(item.get("text", "")))
        for at, part in enumerate(_wrap(text, width - 2, "  ")):
            lines.append(paint(("❯ " if at == 0 else "  ") +
                               part.strip(), "bold")
                         if at == 0 else paint(part))
        note = {
            "QUEUED": ("antre, belum berjalan" if id_lang
                       else "queued, not running"),
            "APPROVED": ("disetujui, menunggu eksekutor" if id_lang
                         else "approved, waiting for the executor"),
            "RUNNING": "berjalan" if id_lang else "running",
            "DONE": "selesai" if id_lang else "done",
            "REJECTED": "ditolak" if id_lang else "rejected",
            "CANCELLED": "dibatalkan" if id_lang else "cancelled",
            "DISCUSS": "diskusi" if id_lang else "discuss",
        }.get(chip, chip.lower())
        kind = "build" if lane == "build" else "discuss"
        glyph = _CHIP_GLYPH.get(chip, "●")
        lines.append(paint(f"  {glyph} {kind} · {note}",
                           _CHIP_COLOR.get(chip, "dim")))
        if item.get("reply"):
            reply = redact_text(str(item["reply"]))
            for at, part in enumerate(
                    _wrap(reply, width - 4, "    ")):
                lines.append(paint(
                    ("  ⎿ " + part.strip()) if at == 0 else part))
        lines.append("")
    for notice in notices:
        for part in _wrap(redact_text(str(notice)), width - 2, "  "):
            lines.append(paint(part, "dim"))
    if notices:
        lines.append("")
    pending = list(state.get("approval_pending") or [])
    if pending:
        first = pending[0]
        summary = redact_text(str(first.get("summary", "")))
        head = ("Perlu persetujuan" if id_lang
                else "Approval needed")
        if len(pending) > 1:
            head += f" ({len(pending)})"
        lines.append(paint(f"  {head}", "bold", "yellow"))
        for part in _wrap(summary, width - 4, "    "):
            lines.append(paint(part, "yellow"))
        # Ringkasan manusia kartu GUI (scope/detail/diff/efek)
        # bila pemanggil menyediakannya; kartu lokal lama hanya
        # punya summary dan tetap tampil apa adanya. Di layar
        # sempit efek dipotong ke kalimat pertamanya supaya
        # judul kartu dan tombol y/n tidak tergulir hilang;
        # efek penuh tetap di kartu GUI dan /status permukaan
        # lebar.
        detail_lines = [str(d) for d in
                        first.get("detail_lines") or []]
        if width < 56 and detail_lines \
                and len(detail_lines[-1]) > 80:
            detail_lines[-1] = detail_lines[-1].split(". ")[0] \
                .rstrip(".") + "."
        for detail in detail_lines:
            for part in _wrap(redact_text(detail),
                              width - 4, "    "):
                lines.append(paint(part, "dim"))
        action = ("y setujui · n tolak · nanti: /approve /reject"
                  if id_lang else
                  "y approve · n reject · later: /approve /reject")
        for part in _wrap(action, width - 4, "    "):
            lines.append(paint(part, "dim"))
        lines.append("")
    if state.get("cancelled"):
        lines.append(paint(
            "  STOP: sesi dibatalkan" if id_lang
            else "  STOP: session cancelled", "bold", "red"))
        lines.append("")
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def tui_left_width(width: int) -> int:
    """Main-chat column width: 2/3 on wide terminals (>= 100
    cols, the right 1/3 is the multifunction rail), full width
    when narrow so the chat never gets squeezed for decoration."""
    width = max(24, int(width))
    return width - width // 3 - 2 if width >= 100 else width


_CHIP_GLYPH = {"QUEUED": "○", "APPROVED": "◐", "RUNNING": "●",
               "DONE": "✓", "REJECTED": "✕", "CANCELLED": "⊘",
               "DISCUSS": "◇"}


def _rail_lines(state: Mapping[str, Any], rail_w: int,
                paint: Callable[..., str],
                max_rows: int = 999,
                interactive: bool = False) -> list[str]:
    """Multifunction rail panel, right third, full height.

    One fact, one place: mode lives on the prompt border,
    approval lives on its transcript card, keys live in this
    panel's bottom dock (wide screens have no footer line).
    The panel carries model/effort, queue tallies, recent
    activity (expands with height) and organism / memory /
    checkpoint facts ONLY when the caller put real data in
    state (never invented, browser-off is not news). One
    border language: dim frame, accent only on content.
    Symbols + short labels; sections drop lowest-value first
    when height is small, dock keys shrink last."""
    id_lang = _id_lang(state)
    items = list(state.get("items") or [])
    chips = [status_label(i.get("chip") or i.get("status") or "?")
             for i in items]
    queued = [i for i, c in zip(items, chips) if c == "QUEUED"]
    n_discuss = sum(1 for i in queued if i.get("lane") != "build")
    n_build = sum(1 for i in queued if i.get("lane") == "build")
    browser = state.get("browser") or {}
    inner = rail_w - 4  # "│ " ... " │"

    def row(text: str, *styles: str) -> str:
        # Frame always dim; only the content carries colour, so
        # no orange border fragments beside accented rows.
        cell = _pad(_clip(text, inner), inner)
        return (paint("│ ", "dim")
                + (paint(cell, *styles) if styles else cell)
                + paint(" │", "dim"))

    def rule(label: str) -> str:
        tag = f"─ {label} "
        return paint("├" + tag
                     + "─" * max(0, rail_w - 2 - display_width(tag))
                     + "┤", "dim")

    effort = str(state.get("effort", "default"))
    budget = state.get("effort_budget")
    effort_line = f"⚡ effort {effort}"
    if isinstance(budget, int) and budget > 0:
        effort_line += f" · {budget // 1024}k"
    session = [row(f"◆ {_model_label(state)}", "bold", "accent"),
               row(effort_line, "dim")]
    if browser.get("available"):
        session.append(row("● provider browser siap" if id_lang
                           else "● browser provider ready", "green"))
    if state.get("cancelled"):
        session.append(row("⊘ " + ("sesi dibatalkan" if id_lang
                                   else "session cancelled"),
                           "bold", "red"))

    queue = [rule("antre" if id_lang else "queue")]
    if queued:
        queue.append(row(f"○ {n_discuss} discuss · {n_build} build"))
    else:
        queue.append(row("○ " + ("kosong" if id_lang else "empty"),
                         "dim"))
    for chip, id_word, en_word in (
            ("RUNNING", "berjalan", "running"),
            ("APPROVED", "disetujui", "approved"),
            ("DONE", "selesai", "done"),
            ("REJECTED", "ditolak", "rejected")):
        count = chips.count(chip)
        if count:
            queue.append(row(
                f"{_CHIP_GLYPH[chip]} {count} "
                f"{id_word if id_lang else en_word}", "dim"))
    options = [o for o in (state.get("options") or [])
               if not o.get("consumed")]
    if options:
        queue.append(row(f"◇ {len(options)} " +
                         ("pilihan menunggu" if id_lang
                          else "options waiting"), "dim"))

    recent: list[str] = []
    if items:
        recent.append(rule("terakhir" if id_lang else "recent"))
        for item, chip in list(zip(items, chips))[-12:]:
            lane = "build" if item.get("lane") == "build" \
                else "discuss"
            text = redact_text(str(item.get("text", ""))).strip()
            recent.append(row(
                f"{_CHIP_GLYPH.get(chip, '●')} {lane} {text}",
                _CHIP_COLOR.get(chip, "dim")))

    organism: list[str] = []
    org = state.get("organism")
    memory = state.get("memory_count")
    if isinstance(org, Mapping):
        if memory is None:
            memory = org.get("memory")
        organism.append(rule("organism"))
        if org.get("engaged"):
            organism.append(row("⊘ " + ("berhenti (kill switch)"
                                        if id_lang else
                                        "stopped (kill switch)"),
                                "bold", "yellow"))
        else:
            organism.append(row("● " + ("hidup" if id_lang
                                        else "alive"), "dim"))
    sessions = org.get("sessions") if isinstance(org, Mapping) \
        else None
    if isinstance(sessions, int) and sessions > 0:
        organism.append(row(f"▦ {sessions} " +
                            ("sesi tersimpan" if id_lang
                             else "stored sessions"), "dim"))
    if isinstance(memory, int) and memory >= 0:
        if not organism:
            organism.append(rule("memori" if id_lang else "memory"))
        organism.append(row(f"▤ {memory} " +
                            ("memori" if id_lang else "memories"),
                            "dim"))
    checkpoint = state.get("checkpoint")
    if isinstance(checkpoint, Mapping) and checkpoint:
        # Dua sistem, dua baris bernama lengkap: project
        # checkpoint (rewind workspace) tidak pernah dicampur
        # dengan evolution checkpoint (gerbang organism).
        rows = []
        project_count = checkpoint.get("project_count")
        if isinstance(project_count, int) and project_count > 0:
            rows.append(
                f"⚑ {project_count} project checkpoint"
                + ("s" if project_count != 1 else ""))
        evolution_count = checkpoint.get("count")
        if isinstance(evolution_count, int) \
                and evolution_count > 0:
            rows.append(
                f"⚑ {evolution_count} evolution checkpoint"
                + ("s" if evolution_count != 1 else ""))
        if not rows and checkpoint.get("label"):
            rows.append(
                f"⚑ {redact_text(str(checkpoint['label']))}")
        if rows:
            if not organism:
                organism.append(rule("checkpoint"))
            organism += [row(text, "dim") for text in rows]

    # Bottom dock: keys/help, the one place keys live on wide
    # screens. Compact symbols, exit always visible.
    if interactive:
        dock_keys = ["↵ " + ("kirim" if id_lang else "send")
                     + " · ⌃↵ build",
                     "⇥ mode · /help",
                     "ctrl+c " + ("keluar" if id_lang else "quit")]
    else:
        dock_keys = ["↵ " + ("kirim" if id_lang else "send")
                     + " · /build",
                     "/help · q " + ("keluar" if id_lang
                                     else "quit")]
    dock = [rule("tombol" if id_lang else "keys")]
    dock += [row(k, "dim") for k in dock_keys]
    # Help dock: panel commands at a glance (the slash menu is
    # the transient palette; this is the persistent map).
    dock += [row("/queue · /history", "dim"),
             row("/organism · /memory", "dim"),
             row("/checkpoint · /status", "dim")]

    # Trim lowest value first: organism, recent tail, effort
    # row, queue detail, dock middle; model, queue count and
    # the exit key survive longest.
    blocks = [session, queue, recent, organism, dock]
    top = paint("╭" + "─" * (rail_w - 2) + "╮", "dim")
    bottom = paint("╰" + "─" * (rail_w - 2) + "╯", "dim")
    while 2 + sum(len(b) for b in blocks) > max_rows:
        if blocks[3]:
            blocks[3] = blocks[3][:-1] if len(blocks[3]) > 1 \
                else []
        elif len(blocks[2]) > 2:
            blocks[2] = blocks[2][:-1]
        elif len(blocks[0]) > 1:
            blocks[0] = blocks[0][:-1]
        elif len(blocks[1]) > 2:
            blocks[1] = blocks[1][:-1]
        elif blocks[2]:
            blocks[2] = []
        elif len(blocks[4]) > 1 + len(dock_keys):
            blocks[4] = blocks[4][:-1]  # help rows first
        elif len(blocks[4]) > 2:
            # then key rows, exit key (last) survives
            blocks[4] = blocks[4][:1] + blocks[4][2:]
        elif blocks[1]:
            blocks[1] = []
        else:
            break
    lines = [top]
    for block in blocks[:3]:
        lines += block
    # Panel stretches the full height: quiet spacer inside the
    # frame, organism + dock pinned to the bottom beside the
    # prompt, so the panel reads as two clusters, not a stub.
    spacer = max(0, max_rows - len(lines) - len(blocks[3])
                 - len(blocks[4]) - 1)
    lines += [row("")] * spacer
    lines += blocks[3]
    lines += blocks[4]
    lines.append(bottom)
    return lines[:max(2, max_rows)]


def render_tui(state: Mapping[str, Any], width: int = 80,
               height: int = 24, ansi: bool = True,
               interactive: bool = False,
               notices: "list[str] | tuple[str, ...]" = (),
               view_from: int = 0, rail: bool = True,
               prompt_lines: "list[str] | tuple[str, ...]" = ()
               ) -> str:
    """Render one calm screen: title, transcript, keys footer.

    Wide terminals (>= 100 cols) split 2/3 + 1/3: main chat on
    the left two thirds, a multifunction rail (model/effort,
    queue, recent, organism/memory when real data is in state)
    on the right third, so the right side never sits empty.
    Narrow terminals stay one column. rail=False forces one
    column (line mode / pipes, where incremental output must
    stay a plain transcript).

    One fact, one place: mode is on the prompt border, approval
    on its transcript card, keys in the rail dock (wide) or
    this footer (narrow). Pass prompt_lines (render_tui_prompt
    output) to merge the prompt into the frame: the rail panel
    then stretches beside it to the bottom, no void under it.
    Keys match
    the loop that will actually receive them: interactive raw
    mode advertises shift+tab/ctrl+c, line mode advertises q.
    ansi=False (pipe/file/NO_COLOR) = zero escape codes. Output
    never exceeds `height` rows or `width` cells per row."""
    width = max(24, int(width))
    height = max(6, int(height))
    rail_w = width // 3 if rail and width >= 100 else 0
    left_w = tui_left_width(width) if rail_w else width

    def make_paint(clip_w: int) -> Callable[..., str]:
        def paint(text: str, *styles: str) -> str:
            text = _clip(strip_terminal(text), clip_w)
            if not ansi or not styles:
                return text
            return ("".join(_ANSI[s] for s in styles) + text
                    + _ANSI["reset"])
        return paint

    paint = make_paint(width)
    lpaint = make_paint(left_w)

    id_lang = _id_lang(state)
    mode = str(state.get("mode") or Mode.HYBRID.value)
    title = "MotherShip"
    if state.get("version"):
        title = f"MotherShip v{state['version']}"
    head = [lpaint(f"✳ {title}", "bold", "accent")]
    if not rail_w:  # rail carries model/effort on wide screens
        head += [lpaint(line, "dim") for line in _wrap(
            f"◆ {_model_label(state)} · "
            f"effort {state.get('effort', 'default')}",
            left_w - 2, "  ")]
        browser = state.get("browser") or {}
        if browser.get("available"):
            head.append(lpaint("  ● provider browser siap" if id_lang
                               else "  ● browser provider ready", "green"))
    head.append("")

    body = _transcript_lines(state, left_w, lpaint, notices,
                             view_from)
    if not body:
        hint = {
            "build": ("Enter antre build untuk approval."
                      if id_lang else
                      "Enter queues build for approval."),
            "plan": ("Enter diskusi read-only." if id_lang
                     else "Enter discusses, read-only."),
            "discuss": ("Enter diskusi read-only." if id_lang
                        else "Enter discusses, read-only."),
        }.get(mode, "Enter diskusi · /build antre approval."
              if id_lang else
              "Enter discusses · /build queues approval.")
        body = [lpaint(line, "dim") for line in _wrap(
            "Tulis pesan, atau / untuk perintah." if id_lang
            else "Type a message, or / for commands.",
            left_w - 2, "  ")]
        body += [lpaint(line, "dim")
                 for line in _wrap(hint, left_w - 2, "  ")]
    if interactive:
        if width >= 100:
            footer = ("enter kirim · ctrl+enter build · "
                      "shift+tab mode · /help · ctrl+c keluar"
                      if id_lang else
                      "enter send · ctrl+enter build · "
                      "shift+tab mode · /help · ctrl+c quit")
        elif width >= 56:
            footer = ("enter kirim · shift+tab mode · /help · "
                      "ctrl+c keluar" if id_lang else
                      "enter send · shift+tab mode · /help · "
                      "ctrl+c quit")
        else:
            footer = ("shift+tab mode · /help · ctrl+c keluar"
                      if id_lang else
                      "shift+tab mode · /help · ctrl+c quit")
    else:
        footer = ("enter kirim · /help · q keluar" if id_lang
                  else "enter send · /help · q quit")
        if width < 36:
            footer = "/help · q keluar" if id_lang else "/help · q quit"
    foot = [] if rail_w else ["", paint("  " + footer, "dim")]
    prompt = list(prompt_lines)
    budget = max(0, height - len(head) - len(foot) - len(prompt))
    if len(body) > budget:
        body = body[len(body) - budget:] if budget else []
    elif interactive or prompt:
        # Pin prompt (and narrow footer) to the bottom,
        # Claude-Code style; plain snapshots stay compact.
        body = body + [""] * (budget - len(body))
    left = head + body + foot + prompt
    if not rail_w:
        return "\n".join(left) + "\n"
    rail_lines = _rail_lines(state, rail_w, make_paint(rail_w),
                             max_rows=max(2, height),
                             interactive=interactive)
    rows = []
    for at in range(max(len(left), len(rail_lines))):
        cell = left[at] if at < len(left) else ""
        pad = left_w - display_width(strip_terminal(cell))
        side = rail_lines[at] if at < len(rail_lines) else ""
        rows.append((cell + " " * max(0, pad) + "  " + side)
                    .rstrip() if side else cell)
    return "\n".join(rows[:height]) + "\n"


def render_tui_prompt(buffer: str, cursor: int, width: int,
                      ansi: bool = True, mode: str = "hybrid",
                      menu_at: int = 0,
                      placeholder: str = "") -> tuple[list[str], int, int]:
    """Boxed prompt lines + cursor (row, col) in terminal cells.

    The mode label lives here and nowhere else on screen.
    Multiline buffers wrap inside the box on cell boundaries
    (wide chars never straddle the border); the slash menu,
    when open, sits under the box. An empty buffer shows a dim
    placeholder that is never submitted. Pure function: the
    loop only paints lines and places the cursor."""
    width = max(24, int(width))
    inner = width - 6  # "│ ❯ " ... " │"
    text = strip_terminal(str(buffer))
    cursor = max(0, min(cursor, len(text)))

    def paint(line: str, *styles: str) -> str:
        line = _clip(line, width)
        if not ansi or not styles:
            return line
        return "".join(_ANSI[s] for s in styles) + line + _ANSI["reset"]

    # Wrap preserving cursor position, by cells not code points.
    rows: list[str] = []
    cur_row = cur_col = 0
    pos = 0
    for raw in text.split("\n"):
        start = pos
        chunks: list[str] = []
        rest = raw
        while rest:
            head, rest = _take_cells(rest, inner)
            if not head:  # single wide char, inner >= 18: no-op guard
                head, rest = rest[:1], rest[1:]
            chunks.append(head)
        chunks = chunks or [""]
        for chunk in chunks:
            if start <= cursor <= start + len(chunk):
                cur_row = len(rows)
                cur_col = 4 + display_width(text[start:cursor])
            rows.append(chunk)
            start += len(chunk)
        pos += len(raw) + 1
    if cursor == len(text) and text.endswith("\n"):
        cur_row, cur_col = len(rows) - 1, 4
    label = {"build": "build", "plan": "plan",
             "discuss": "discuss"}.get(mode, "hybrid")
    lines = [paint("╭" + "─" * (width - 2) + "╮", "dim")]
    for at, row in enumerate(rows):
        mark = "❯" if at == 0 else "·"
        shown = row
        style = ()
        if at == 0 and not text and placeholder:
            shown = _clip(placeholder, inner)
            style = ("dim",)
        cell = _pad(shown, inner)
        if ansi:
            lines.append(
                paint("│ ", "dim")
                + paint(f"{mark} ",
                        "accent" if at == 0 else "dim")
                + (paint(cell, *style) if style else cell)
                + paint(" │", "dim"))
        else:
            lines.append(f"│ {mark} " + cell + " │")
    lines.append(paint("╰─ " + label + " " +
                       "─" * max(0, width - 5 - len(label)) + "╯",
                       "dim"))
    options = tui_completions(text)
    if options and text not in dict(TUI_COMMANDS):
        for at, (name, hint) in enumerate(options[:6]):
            mark = "❯" if at == menu_at else " "
            style = ("bold", "accent") if at == menu_at else ("dim",)
            row = f"  {mark} {name:<10} {hint}"
            if display_width(row) > width:
                # Sempit: nama saja, tanpa ellipsis (kontrak 40col).
                row = f"  {mark} {name}"
            lines.append(paint(row, *style))
    return lines, cur_row + 1, cur_col
