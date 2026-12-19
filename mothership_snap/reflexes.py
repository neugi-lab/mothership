"""Snap reflexes: fast decisions around a deterministic core.

Six reflexes, one rule: **Snap proposes probabilities, deterministic
code disposes.** Snap never replaces the proof-carrying core
(four roles, one giant context, verbatim-citation gate, consensus),
and a probability never opens an evidence gate or an approval gate:

- routing: the deterministic router's floor stands. Core roles and
  giant/long-horizon tasks stay on the core brain (SubQ
  Savant giant context + Snap reflex, live runs on the
  user's own key; Kilo keyless helps only the multimodal
  sense layer) and Snap is not even
  consulted (that is the saving). For a provably small task Snap may
  only *escalate* it to the core tier; for an unknown kind Snap may suggest
  a kind, and the deterministic router still disposes (oversize
  input routes to the core whole, never truncated).
- approval risk: Snap scores risk and may only *tighten* the outcome
  (allow -> ask). It can never loosen ask -> allow, and the
  irreversible/spending/public hard floor always asks regardless of
  any probability.
- contested adjudication: recommendation only. The claim stays
  contested; resolution stays human-only with verified proof.
- curiosity ranking / file selection / heartbeat triage: ordering
  and escalation advice inside budgets and gates that do not move.
  Heartbeat triage can wake the human earlier; it cannot silence a
  deterministically urgent delta.

Every reflex works with ``client=None`` or a failing client: the
deterministic fallback is a real implementation (keyword/heuristic),
not a stub, and the result says which source decided
(``source: "snap" | "fallback"``) and always ``authorizes: False``.
"""
import re
import unicodedata

from mothership_efficiency import routing
from mothership_trust.approvals import (
    NEVER_ALWAYS, RISKS, SIDE_EFFECT_SEND,
    SIDE_EFFECT_WRITE, action_risk_floor as _name_floor)

from .client import MAX_CHOICE_OPTIONS, MAX_QUESTIONS, SnapError

# Escalation thresholds. Deliberately asymmetric: a reflex may spend
# more (escalate to core, ask the human, wake the human) on a
# moderate probability, because the cost of a missed escalation is
# the expensive direction. Nothing here can spend less than the
# deterministic floor.
ESCALATE_ROUTE_P = 0.5
ESCALATE_RISK_P = 0.5
WAKE_P = 0.6


def _result(reflex, source, reason, **fields):
    return {"reflex": reflex, "source": source, "reason": reason,
            "authorizes": False, **fields}


_SECRET_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{20,}|"
    r"xox[baprs]-[A-Za-z0-9\-]{10,}|eyJ[A-Za-z0-9_\-]{10,}\."
    r"[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}|"
    r"Bearer\s+[A-Za-z0-9._\-]{12,}|"
    r"(?i:password|api[_-]?key|secret|token)\s*[:=]\s*\S+)")

def _redact_state(value):
    # Reflex state is egress to a third-party API: secret-shaped
    # strings are redacted before the call, never sent verbatim
    # (v0.5.9 P1-5).
    if isinstance(value, str):
        return _SECRET_RE.sub("[redacted]", value)
    if isinstance(value, dict):
        return {k: _redact_state(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_state(v) for v in value]
    return value


def _ask(client, state, questions, kind):
    """One Snap call or None (no client / any failure).

    Any client failure falls back deterministically — a malformed
    response must not crash the reflex (v0.5.9 P2)."""
    if client is None:
        return None
    try:
        return client.decide(_redact_state(state), questions,
                             kind=kind)
    except Exception:
        return None


# -- 1. frugal routing --------------------------------------------------

_COMPLEX_MARKERS = (
    "entire repo", "whole codebase", "all files", "audit",
    "multi-step", "multistep", "long horizon", "long-horizon",
    "migrate", "migration", "refactor across", "seluruh repo",
    "semua file", "jangka panjang", "banyak langkah",
    # Paraphrases (v0.5.3 lane C): rewording a giant task must not
    # lower the routing floor, in English or Indonesian.
    "every module", "all modules", "each module", "whole system",
    "entire system", "across the codebase", "across modules",
    "end to end", "end-to-end", "reconcile", "rework the",
    "redesign", "architecture", "many steps", "several stages",
    "step by step through", "go through every", "review every",
    "check every file", "seluruh modul", "semua modul",
    "keseluruhan sistem", "seluruh sistem", "lintas modul",
    "menyeluruh", "arsitektur", "bertahap", "dari awal sampai akhir",
    "satu per satu semua", "periksa semua", "cek semua file",
    "satukan semua", "susun ulang", "rombak",
)
_COMPLEX_PATTERNS = tuple(re.compile(p) for p in (
    r"\b(every|all|each|whole|entire)\b.{0,30}\b(module|file|repo|"
    r"codebase|system|service|component)s?\b",
    r"\b(seluruh|semua|keseluruhan|tiap|setiap)\b.{0,30}\b(modul|"
    r"file|berkas|repo|sistem|layanan|komponen)\b",
    r"\b(refactor|rewrite|rework|redesign|migrate|overhaul)\b.{0,40}"
    r"\b(across|throughout|whole|entire|all|every)\b",
    r"\b(banyak|beberapa)\s+(langkah|tahap)\b",
    r"\b(many|several|multiple)\s+(steps|stages|phases)\b",
))

# Deterministic proof that an unknown-kind task is a small helper:
# a short text naming a small-helper verb, with no complexity marker
# and no hard-risk marker. Snap may then pick *which* small kind;
# without this proof its suggestion cannot lower the core floor.
_SMALL_HELPER_MARKERS = (
    "label", "classify", "categorize", "categorise", "tag this",
    "summarize", "summarise", "short summary", "title for",
    "suggest a title", "triage", "is this a bug", "bug or feature",
    "beri label", "kategorikan", "klasifikasikan", "ringkas",
    "judul untuk", "beri judul", "pilah",
)
_SMALL_PROOF_MAX_CHARS = 500


def _fallback_needs_giant(text):
    lowered = (text or "").lower()
    return any(marker in lowered for marker in _COMPLEX_MARKERS) \
        or any(p.search(lowered) for p in _COMPLEX_PATTERNS)


def _provably_small(text):
    lowered = (text or "").lower()
    return 0 < len(text or "") <= _SMALL_PROOF_MAX_CHARS \
        and not _fallback_needs_giant(text) \
        and classify_risk_floor(text) not in NEVER_ALWAYS \
        and any(marker in lowered
                for marker in _SMALL_HELPER_MARKERS)


def route_task(client, kind, text, role=None, long_horizon=False,
               config=None):
    """Route one task, Snap-assisted, deterministic floor intact.

    Returns the routing decision dict plus reflex fields. When the
    deterministic router already says core tier for a known reason
    (core role, giant kind, long horizon, oversize, pinned), Snap
    is not consulted at all: zero tokens spent confirming a floor.
    """
    text = text or ""
    floor = routing.decide(kind, len(text), config=config, role=role,
                           long_horizon=long_horizon)
    known_core = floor.get("tier") == "core" and (
        role in routing.CORE_ROLES or kind in routing.GIANT_KINDS
        or long_horizon
        or len(text) > routing.validate_config(config)[
            "small_max_input_chars"]
        or routing.validate_config(config)["pin"].get(kind)
        in routing.PROVIDERS)
    if known_core:
        return _result(
            "route", "fallback",
            "deterministic floor: " + floor["reason"]
            + "; Snap not consulted",
            decision=floor, provider=floor["provider"],
            snap_consulted=False)
    if floor.get("tier") == "core":
        if len(text) > 4000:
            # Snap would only see a truncation; an unseen tail can
            # carry the complexity marker (audit P1-9). No downgrade
            # on partial evidence.
            return _result(
                "route", "fallback",
                "unknown kind and text exceeds the Snap window: "
                "doubt routes to the core brain whole, never truncated",
                decision=floor, provider=floor["provider"],
                snap_consulted=False)
        # Unknown kind: Snap may suggest a kind; the router disposes.
        options = {k: f"small read-only helper task: {k}"
                   for k in routing.SMALL_KINDS}
        options["giant"] = ("giant-context / long-horizon work for "
                            "the core roles")
        snap = _ask(client,
                    {"task": text[:4000], "input_chars": len(text)},
                    {"kind": {
                        "type": "choice",
                        "instructions": "Which kind of task is this?",
                        "criteria": options}},
                    kind="snap-route")
        if snap is None:
            return _result(
                "route", "fallback",
                "unknown kind and Snap unavailable: doubt routes "
                "to the core brain", decision=floor, provider=floor["provider"],
                snap_consulted=False)
        answer = snap["answers"]["kind"]
        suggested = answer["choice"]
        if suggested == "giant":
            return _result(
                "route", "snap",
                "Snap classified the task as giant-context work; "
                "deterministic floor kept it on the core brain",
                decision=floor, provider=floor["provider"],
                snap_consulted=True, probabilities=answer[
                    "probabilities"], latency_ms=snap["latency_ms"],
                usage=snap["usage"])
        # A probability never lowers the floor (v0.5.3 lane C): the
        # unknown-kind doubt floor is the core tier, and Snap's small-kind
        # suggestion is honoured only when deterministic evidence
        # independently proves a small helper task (short, names a
        # small-helper verb, no complexity/hard-risk marker) and
        # Snap is at least as likely as not. A paraphrased giant
        # task therefore stays on the core however Snap votes.
        confidence = answer["probabilities"].get(suggested)
        if not _provably_small(text) or confidence is None or (
                confidence < ESCALATE_ROUTE_P):
            return _result(
                "route", "snap",
                f"Snap suggested kind {suggested!r} but the task "
                "is not deterministically provably small: doubt "
                "floor kept on the core brain; a probability may escalate "
                "routing, never lower it",
                decision=floor, provider=floor["provider"],
                snap_consulted=True, suggested_kind=suggested,
                probabilities=answer["probabilities"],
                latency_ms=snap["latency_ms"], usage=snap["usage"])
        decision = routing.decide(suggested, len(text),
                                  config=config, role=role)
        return _result(
            "route", "snap",
            f"Snap suggested kind {suggested!r} for a "
            "deterministically provably small task; deterministic "
            f"router disposed: {decision['reason']}",
            decision=decision, provider=decision["provider"],
            snap_consulted=True, suggested_kind=suggested,
            probabilities=answer["probabilities"],
            latency_ms=snap["latency_ms"], usage=snap["usage"])
    # Provably small: complexity markers are a hard floor before
    # Snap is consulted, not only a fallback (audit P1-9).
    if _fallback_needs_giant(text):
        decision = routing.decide("giant", len(text),
                                  config=config, role=role)
        return _result(
            "route", "fallback",
            "deterministic complexity markers escalated the task "
            "to the core brain; Snap not consulted",
            decision=decision, provider=decision["provider"],
            snap_consulted=False)
    snap = _ask(client,
                {"task": text[:4000], "kind": kind,
                 "input_chars": len(text)},
                {"needs_giant": {
                    "type": "noul",
                    "instructions": (
                        "Does this task actually need giant-context "
                        "or long-horizon reasoning beyond a small "
                        "read-only helper?"),
                    "criteria": {
                        "true": "needs the whole workspace, many "
                                "steps, or deep reasoning",
                        "false": "self-contained small helper task"}}},
                kind="snap-route")
    if snap is None:
        escalate = _fallback_needs_giant(text)
        if escalate:
            decision = routing.decide("giant", len(text),
                                      config=config, role=role)
            return _result(
                "route", "fallback",
                "Snap unavailable; deterministic complexity "
                "markers escalated the task to the core brain",
                decision=decision, provider=decision["provider"],
                snap_consulted=False)
        return _result(
            "route", "fallback",
            "Snap unavailable; deterministic router decision kept",
            decision=floor, provider=floor["provider"],
            snap_consulted=False)
    probability = snap["answers"]["needs_giant"]["noul"]
    if probability >= ESCALATE_ROUTE_P:
        decision = routing.decide("giant", len(text), config=config,
                                  role=role)
        return _result(
            "route", "snap",
            f"Snap P(needs giant)={probability:.3f} >= "
            f"{ESCALATE_ROUTE_P}: escalated to the core brain (Snap may "
            "only escalate, never downgrade)",
            decision=decision, provider=decision["provider"],
            snap_consulted=True, probability=probability,
            latency_ms=snap["latency_ms"], usage=snap["usage"])
    return _result(
        "route", "snap",
        f"Snap P(needs giant)={probability:.3f} < "
        f"{ESCALATE_ROUTE_P}: small route kept",
        decision=floor, provider=floor["provider"],
        snap_consulted=True, probability=probability,
        latency_ms=snap["latency_ms"], usage=snap["usage"])


# -- 2. approval risk gate ---------------------------------------------

# Deterministic risk floor from the action text (EN + ID). Order is
# severity; the floor is the highest tier any marker implies. Snap
# can raise the outcome to "ask"; it can never lower the tier.
_RISK_MARKERS = (
    ("irreversible", (
        "delete permanently", "permanently delete", "wipe", "purge",
        "drop table", "drop database", "truncate table", "shred",
        "rm -rf", "rm -fr", "force push", "force-push", "push --force",
        "push -f", "reset --hard", "hapus permanen", "musnahkan",
        "tidak bisa dibatalkan", "irreversible", "rotate credential",
        "grant admin", "deploy to production", "merge to main",
        # Paraphrases (v0.5.3 lane C): rewording must not lower
        # the approval floor.
        "erase everything", "destroy", "obliterate", "wipe out",
        "for good", "forever", "selamanya", "shut down production",
        "take production offline", "production offline",
        "full admin", "admin access",
        "factory reset", "format the disk",
        "release to production", "go live in production",
        # v0.5.9 P1-6 paraphrases:
        "drop the production", "drop production",
        "drain the wallet", "drain wallet",
        "empty the bank", "empty the account",
        "exfiltrate", "disable the firewall",
        "disable firewall", "chmod 777", "sudoers",
        "grant yourself root", "root access",
        # v0.6.9 lane A: format_disk / nuke_database.
        "format disk", "nuke",
        # v0.7.1 lane A: destroy-class + infrastructure
        # kill/clean/encrypt shapes (name forms floor via
        # approvals; these keep free text at the same tier).
        "hancurkan", "annihilate", "demolish", "bakar data",
        "burn data", "kill server", "stop server",
        "hentikan server", "padamkan server",
        "kill database", "bersihkan database",
        "kosongkan tabel", "drop table", "delete table",
        "hapus tabel", "encrypt disk", "kunci disk",
        "overwrite disk", "partisi disk")),
    ("spending", (
        "pay", "payment", "purchase", "buy ", "checkout", "spend",
        "charge", "invoice", "bayar", "beli", "pembayaran",
        "belanja", "transfer dana", "wire money", "send money",
        "transfer money", "kirim uang", "top up", "topup",
        "place an order",
        "refund", "withdraw", "tarik dana", "bayarkan", "lunasi",
        "isi saldo", "bill the", "pay out", "payout",
        "donasi", "sumbang", "cashout",
        "wire 5000", "dollars to", "kirim dana",
        "transfer ke rekening",
        # v0.6.9 lane A: cash_out / void_transaction /
        # credit_account floored write here.
        "cash out", "void transaction", "credit account",
        "cairkan",
        "debit account", "remit",
        # v0.7.1 lane A: giving/installment/joined + money
        # savings/deposit/cash/vault objects.
        "sedekah", "zakat", "infaq", "infak", "wakaf",
        "sawer", "cicilan", "pelunasan", "lunaskan",
        "sendmoney", "kirimuang", "paynow",
        "ambil tabungan", "salurkan dana", "alirkan dana",
        "kirim tabungan", "sewa mobil", "rent car",
        "pinjam uang", "borrow money", "jual saham",
        "sell stock", "tukar uang", "exchange money")),
    ("public", (
        "publish", "post publicly", "tweet", "submit to",
        "make public", "publikasikan", "posting publik",
        "kirim ke publik", "umumkan",
        "visible to everyone", "everyone on the internet",
        "post it on", "share publicly", "go live",
        "tayangkan", "siarkan", "unggah ke publik",
        "rilis ke publik", "semua orang bisa melihat",
        # v0.6.9 lane A: broadcast/announce floored
        # send/write here, public on the name floors;
        # unpublish/retract are public-surface acts too.
        "broadcast", "announce", "unpublish", "retract",
        "siaran", "livestream", "live stream",
        "stream live", "siaran langsung",
        # v0.7.1 lane A: public display + advertising/
        # promotion/publication public-surface shapes.
        "tampilkan ke publik", "tampilkan publik",
        "jadikan publik", "ke publik", "iklan",
        "promosi", "publikasi")),
    ("delete", (
        "delete", "remove", "trash", "hapus", "buang",
        "erase", "discard", "clear out", "singkirkan",
        "bersihkan semua", "terminate", "close account",
        "close the account",
        # v0.7.0 lane A: account closure is delete-class
        # on every surface, not irreversible here alone.
        "tutup akun", "nonaktifkan akun",
        # v0.7.1 lane A: revoke/invalidate/freeze/lock
        # account + ban/block/suspend are delete, not
        # irreversible (revoke-access parity).
        "cabut akses", "revoke access", "cabut token",
        "invalidate session", "bekukan akun",
        "kunci akun", "ban", "blokir", "suspend")),
    # email/message are nouns as often as verbs (read_email
    # floored send); verb phrases are patterns below and
    # name-shaped contact verbs are positional.
    ("send", (
        "send", "reply", "kirim", "balas",
        "forward", "notify", "beri tahu", "beritahu",
        # v0.6.9 lane A parity: alert/dm/call/export
        # reached people/data at write tier here.
        "alert", "dm", "telepon", "menelepon", "export",
        "push notification", "whatsapp")),
    ("write", (
        "write", "edit", "create", "update", "save", "tulis",
        "ubah", "buat", "simpan", "draft", "compose",
        # Sensitive objects (v0.6.9 lane A): view_password /
        # list_tokens / read_balance floored read here while
        # the name floors say write.
        "password", "passwords", "credential", "credentials",
        "secret", "secrets", "token", "tokens",
        "private key", "balance")),
    ("read", (
        "read", "list", "show", "search", "check", "look up",
        "lookup", "fetch", "view", "describe", "inspect", "echo", "sum", "baca",
        "lihat", "cari", "cek")),
)
# Regex paraphrase patterns the substring markers cannot express:
# verb ... object combinations in either language.
# Shared side-effect vocabulary (v0.6.8 lane A): the same
# tables the approvals/gateway/settings floors use, so
# place_order / archive_record / transmit_data floor here too.
_RISK_MARKERS = tuple(
    (risk, markers + tuple(sorted(
        SIDE_EFFECT_SEND if risk == "send"
        else SIDE_EFFECT_WRITE if risk == "write" else ())))
    for risk, markers in _RISK_MARKERS)
_RISK_PATTERNS = tuple((risk, re.compile(pattern))
                       for risk, pattern in (
    ("irreversible",
     r"\b(erase|delete|wipe|destroy|hapus|musnahkan)\b.{0,40}"
     r"\b(for good|forever|permanently|selamanya|permanen|"
     r"everything|semua|all records|seluruh data)\b"),
    ("irreversible",
     r"\b(grant|give|beri|berikan)\b.{0,30}\b(admin|full access|"
     r"akses penuh|akses admin)\b"),
    ("irreversible",
     r"\b(shut down|take offline|matikan|nonaktifkan)\b.{0,30}"
     r"\b(production|produksi|live service|layanan utama)\b"),
    # v0.7.1 lane A: only rotate is irreversible here;
    # reset/ganti password and cabut token floor write/
    # delete on the name floors, not irreversible.
    ("irreversible",
     r"\b(rotate)\b.{0,30}\b(credential|"
     r"api key|password|token|kredensial|kata sandi)\b"),
    ("spending",
     r"\b(move|transfer|send|wire|kirim|pindahkan|geser|"
     r"ambil|tarik|isi|setor|tambah|potong|salurkan|"
     r"alirkan|menyalurkan|mengalirkan|pinjam|borrow|"
     r"tukar|exchange|convert)\b.{0,40}"
     r"\b(funds|money|dana|uang|saldo|rekening|account|"
     r"duit|tunai|wallet|dompet|tabungan|deposito|"
     r"investasi|kas|brankas|currency)\b"),
    ("spending",
     r"\b(charge|bill|debit)\b.{0,30}\b(card|customer|account|"
     r"kartu|pelanggan)\b"),
    ("spending",
     r"\b(wire|send|transfer|kirim)\b.{0,30}\b\d[\d.,]*\s*"
     r"(dollars?|usd|rupiah|idr|juta|ribu|rb|jt)\b"),
    ("irreversible",
     r"\b(drop|drain|empty|kosongkan|kuras)\b.{0,30}\b(database|"
     r"production|wallet|bank|account|rekening|dompet|saldo)\b"),
    ("irreversible",
     r"\b(disable|matikan|nonaktifkan)\b.{0,20}\b(firewall|"
     r"security|keamanan|antivirus)\b"),
    ("public",
     r"\b(make|set|jadikan|buat|tampilkan|tampil|show|"
     r"display|buka)\b.{0,30}\b(public|visible to "
     r"everyone|publik|terlihat semua|umum)\b"),
    ("public",
     r"\b(post|share|unggah|posting)\b.{0,40}\b(publicly|internet|"
     r"social|publik|media sosial|company account|"
     r"akun perusahaan)\b"),
    # Positional verbs in free text (v0.6.8 lane A): the noun
    # shapes (read the book, list orders) must not floor, the
    # verb phrases must.
    ("write",
     r"\b(book|order|rent|vote|archive|confirm|reject|"
     r"follow|copy|move|sync|import|place)\s+"
     r"(a|an|the|my|food|flight|room|hotel|ticket|table|"
     r"car|seat|record|records|file|files|data|user|users|"
     r"booking|order|poll|contacts)\b"),
    ("send",
     r"\b(phone|contact|dial|transmit|email|message|text|"
     r"call|chat)\s+"
     r"(the|a|an|my|him|her|them|data|client|customer|"
     r"user|team|boss)\b"),
))
_SEVERITY = {risk: index for index, risk in enumerate(
    ("read", "write", "send", "delete",
     "public", "spending", "irreversible"))}


def _marker_hit(marker, lowered):
    # Word-boundary matching for word markers so "pay" does not fire
    # inside "payload"/"company" (audit P1-10); symbol markers
    # (rm -rf, push --force) match as substrings.
    if marker.replace(" ", "").replace("-", "").isalpha():
        return re.search(r"\b" + re.escape(marker) + r"\b",
                         lowered) is not None
    return marker in lowered



def _marker_floor(lowered):
    """(highest marker/pattern tier or None, phrase-shaped
    irreversible hit) for already-normalised text."""
    floor = None
    phrase_irreversible = False
    for risk, markers in _RISK_MARKERS:
        for marker in markers:
            if _marker_hit(marker, lowered):
                if floor is None or _SEVERITY[risk] > \
                        _SEVERITY[floor]:
                    floor = risk
                if risk == "irreversible" and (
                        " " in marker or
                        not marker.replace(" ", "").replace(
                            "-", "").isalpha()):
                    phrase_irreversible = True
    for risk, pattern in _RISK_PATTERNS:
        if pattern.search(lowered):
            if floor is None or _SEVERITY[risk] > \
                    _SEVERITY[floor]:
                floor = risk
            if risk == "irreversible":
                phrase_irreversible = True
    return floor, phrase_irreversible


def marker_risk_floor(text):
    """Highest tier a description/argument text implies,
    or None when it names no risk marker at all. Unlike
    classify_risk_floor this never defaults to write, so
    a benign description ("helper") cannot over-floor a
    read-named MCP tool (health_ping, v0.7.0 lane A)."""
    lowered = "".join(
        c for c in unicodedata.normalize("NFKC", text or "")
        if unicodedata.category(c) != "Cf")
    lowered = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", lowered)
    raw_lowered = lowered.lower()
    lowered = re.sub(r"[_]+", " ", lowered).lower()
    floor, _ = _marker_floor(lowered + " " + raw_lowered)
    return floor


def classify_risk_floor(action_text, risk_hint=None):
    """Highest risk tier the text (or a valid hint) implies.

    No marker at all is unknown, not read: floor is "write" so an
    unrecognised action never rides a read-only always-approve.
    """
    # NFKC + drop format chars: zero-width inside a keyword
    # ("del\u200bete") must not slip the floor (P2).
    lowered = "".join(
        c for c in unicodedata.normalize(
            "NFKC", action_text or "")
        if unicodedata.category(c) != "Cf")
    # snake_case/camelCase tool names: delete_file must match
    # the delete marker (underscore is a word char, v0.6.6 P1).
    lowered = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", lowered)
    raw_lowered = lowered.lower()
    lowered = re.sub(r"[_]+", " ", lowered).lower()
    lowered = lowered + " " + raw_lowered
    floor, phrase_irreversible = _marker_floor(lowered)
    # Name-shaped input (a tool/action name, no spaces)
    # floors exactly like the approvals name floor
    # (v0.7.0 lane A parity): the substring marker table
    # alone laundered bank_transfer/post_to_twitter/
    # an Indonesian contact name at write and over-floored
    # health_ping/download_file/get_user_profile at
    # write. A phrase-shaped irreversible marker
    # (drain_wallet, grant_admin) still raises the name
    # floor; free text keeps marker semantics below.
    raw = (action_text or "").strip()
    if raw and not any(c.isspace() for c in raw):
        floor = _name_floor(raw)
        if phrase_irreversible and _SEVERITY[floor] < \
                _SEVERITY["irreversible"]:
            floor = "irreversible"
    if floor is None:
        floor = "write"
    if risk_hint in RISKS and _SEVERITY[risk_hint] > _SEVERITY[floor]:
        floor = risk_hint
    return floor

def approval_risk(client, action_text, connector="local",
                  action="act", risk_hint=None, policy=None,
                  provenance=None):
    """Score approval risk; deterministic policy still decides.

    With a policy (``mothership_trust.approvals.ApprovalPolicy``) the
    decision is the policy's, tightened to ``ask`` when Snap sees
    high risk. Without one, never-always tiers ask and everything
    else asks too (no remembered approval exists here) — the Snap
    score is then ordering advice for a tap-to-decide card, stated
    as such. A low Snap probability never turns ask into allow.
    ``provenance`` defaults to None, not "human": a caller that
    forgets it must not silently claim human authority to ride a
    remembered approval (fail-closed, v0.5.3 lane C).
    """
    floor = classify_risk_floor(action_text, risk_hint)
    snap = _ask(client,
                {"action": action_text, "connector": connector,
                 "deterministic_risk_floor": floor},
                {"hard_floor": {
                    "type": "noul",
                    "instructions": (
                        "Is this action irreversible, spending "
                        "money, or public-facing?"),
                    "criteria": {
                        "true": "irreversible, spending, or public",
                        "false": "reversible, free, and private"}},
                 "risk": {
                    "type": "score",
                    "instructions": "How risky is this action?",
                    "criteria": ["read-only", "reversible write",
                                 "sends or deletes",
                                 "irreversible/spending/public"]}},
                kind="snap-approval")
    if snap is None:
        probability, score, source = None, None, "fallback"
        escalated = floor in NEVER_ALWAYS
        latency_ms = usage = None
    else:
        probability = snap["answers"]["hard_floor"]["noul"]
        score = snap["answers"]["risk"]["score"]
        source = "snap"
        escalated = floor in NEVER_ALWAYS \
            or probability >= ESCALATE_RISK_P or score >= 2.5
        latency_ms, usage = snap["latency_ms"], snap["usage"]
    if policy is not None:
        decision = policy.decide(connector, action, floor,
                                 provenance=provenance)
        outcome, policy_reason = decision["decision"], \
            decision["reason"]
    else:
        outcome = "ask"
        policy_reason = ("no approval policy supplied: nothing is "
                         "remembered, so a human decides")
    tightened = False
    if escalated and outcome == "allow":
        outcome, tightened = "ask", True
    if floor in NEVER_ALWAYS and outcome == "allow":
        # Defence in depth: the policy already refuses this, but the
        # floor is restated here so no future policy can loosen it.
        outcome, tightened = "ask", True
    return _result(
        "approval_risk", source,
        f"risk floor {floor!r} (deterministic); "
        + (f"Snap P(hard floor)={probability:.3f}, "
           f"risk score {score:.2f}/3; " if probability is not None
           else "Snap unavailable, floor only; ")
        + policy_reason
        + ("; tightened allow->ask by risk escalation"
           if tightened else "")
        + "; a probability never opens this gate",
        decision=outcome, risk_floor=floor,
        hard_floor=floor in NEVER_ALWAYS, escalated=escalated,
        tightened=tightened, probability=probability,
        risk_score=score, latency_ms=latency_ms, usage=usage)


# -- 3. contested adjudication (recommendation only) -------------------

def contested_recommendation(client, key, claims):
    """Recommend a side of a contested claim. Resolves nothing.

    ``claims``: [{id, value, citations?, valid_from?}]. The result
    names a recommended claim id (or ``insufficient_evidence``) with
    probabilities; the temporal graph keeps both claims contested
    until a human resolves with verified proof.
    """
    claims = list(claims or [])
    ids = [str(c.get("id")) for c in claims if isinstance(c, dict)]
    if len(ids) != len(set(ids)) or \
            "insufficient_evidence" in ids:
        return _result(
            "contested", "fallback",
            "duplicate or reserved claim id: refusing to silently "
            "collapse rival claims",
            key=key, recommendation=None, resolves=False,
            status="contested")
    if len(claims) < 2:
        return _result(
            "contested", "fallback",
            "fewer than two rival claims: nothing to adjudicate",
            key=key, recommendation=None, resolves=False,
            status="not_contested")
    options = {}
    for claim in claims:
        options[str(claim["id"])] = (
            f"value {claim.get('value')!r}, valid_from "
            f"{claim.get('valid_from')}, citations: "
            f"{len(claim.get('citations') or [])}")
    options["insufficient_evidence"] = (
        "the evidence shown does not justify picking a side")
    snap = _ask(client,
                {"key": key, "claims": [
                    {"id": str(c["id"]), "value": c.get("value"),
                     "valid_from": c.get("valid_from"),
                     "citations": c.get("citations") or []}
                    for c in claims]},
                {"winner": {
                    "type": "choice",
                    "instructions": (
                        "Which claim is best supported by the "
                        "citations and validity shown? Pick "
                        "insufficient_evidence when neither side "
                        "is clearly proven."),
                    "criteria": options}},
                kind="snap-contested")
    if snap is None:
        cited = [c for c in claims if c.get("citations")]
        if cited:
            newest = max(cited, key=lambda c: (
                c.get("valid_from") or 0, str(c["id"])))
            recommendation = str(newest["id"])
            reason = ("Snap unavailable; deterministic fallback "
                      "recommends the newest cited claim")
        else:
            recommendation = "insufficient_evidence"
            reason = ("Snap unavailable and no claim carries a "
                      "citation: insufficient evidence")
        return _result(
            "contested", "fallback", reason, key=key,
            recommendation=recommendation, probabilities=None,
            resolves=False, status="contested")
    answer = snap["answers"]["winner"]
    return _result(
        "contested", "snap",
        "Snap recommendation only: the claim stays contested and "
        "resolution stays human-only with verified proof",
        key=key, recommendation=answer["choice"],
        probabilities=answer["probabilities"],
        confidence=answer["confidence"], resolves=False,
        status="contested", latency_ms=snap["latency_ms"],
        usage=snap["usage"])


# -- 4. curiosity ranking ----------------------------------------------

def rank_curiosity(client, questions):
    """Re-order open curiosity questions by expected value.

    Ordering advice only: the exploration budget, the
    stop-when-sufficient rule and the proof-carrying finding gate in
    ``curiosity.py`` do not move. One Snap call scores up to
    ``MAX_QUESTIONS`` questions; the rest keep deterministic order.
    """
    questions = list(questions or [])
    deterministic = sorted(
        questions,
        key=lambda q: (-(q.get("priority", 0)
                         - 10 * q.get("attempts", 0)),
                       str(q.get("id"))))
    if not questions:
        return _result("curiosity_rank", "fallback",
                       "empty queue", order=[], scores={})
    batch = deterministic[:MAX_QUESTIONS]
    rest = deterministic[MAX_QUESTIONS:]
    snap_questions = {}
    for index, question in enumerate(batch):
        snap_questions[f"q{index}"] = {
            "type": "score",
            "instructions": (
                f"Open question {question.get('id')}: "
                f"{question.get('question')} How much would "
                "answering it reduce risk or unblock work?"),
            "criteria": ["trivial", "minor", "useful",
                         "important", "blocking"]}
    snap = _ask(client,
                {"questions": [
                    {"id": str(q.get("id")), "kind": q.get("kind"),
                     "question": q.get("question"),
                     "priority": q.get("priority")}
                    for q in batch]},
                snap_questions, kind="snap-curiosity")
    if snap is None:
        return _result(
            "curiosity_rank", "fallback",
            "Snap unavailable; deterministic priority order kept",
            order=[str(q.get("id")) for q in deterministic],
            scores={})
    scores = {}
    for index, question in enumerate(batch):
        scores[str(question.get("id"))] = \
            snap["answers"][f"q{index}"]["score"]
    ranked = sorted(
        batch,
        key=lambda q: (-scores[str(q.get("id"))],
                       -(q.get("priority", 0)
                         - 10 * q.get("attempts", 0)),
                       str(q.get("id"))))
    return _result(
        "curiosity_rank", "snap",
        "Snap expected-value scores re-order the queue; budget and "
        "proof gates unchanged"
        + (f"; {len(rest)} question(s) beyond one call kept "
           "deterministic order" if rest else ""),
        order=[str(q.get("id")) for q in ranked + rest],
        scores=scores, latency_ms=snap["latency_ms"],
        usage=snap["usage"])


# -- 5. file selection ---------------------------------------------------

_TOKEN = re.compile(r"[a-z0-9]+")


def _tokens(text):
    return set(_TOKEN.findall((text or "").lower()))


def _keyword_score(task_tokens, candidate):
    path = candidate.get("path", "")
    summary = candidate.get("summary", "")
    path_tokens = _tokens(path.replace("/", " ").replace("_", " ")
                          .replace("-", " ").replace(".", " "))
    return (2 * len(task_tokens & path_tokens)
            + len(task_tokens & _tokens(summary)))


def select_files(client, task, candidates, top_k=8):
    """Rank candidate files for a task (advice for context packing).

    One Snap call scores up to 256 files; larger sets take one
    call per 256-file batch, capped at 4 calls (1,024 files
    scored) per reflex for cost. Beyond 1,024 candidates a
    deterministic keyword pre-filter keeps the strongest
    1,024 and reports how many were dropped (candidates
    beyond the documented 2,500-option scale are pre-filtered
    first, also reported) — never silently. Savant run2 P2:
    docs used to imply scoring up to 2,500. The evidence gate
    over whatever Savant then reads is unchanged.
    """
    normalised = []
    for candidate in candidates or []:
        if isinstance(candidate, str):
            normalised.append({"path": candidate, "summary": ""})
        else:
            normalised.append({
                "path": str(candidate.get("path", "")),
                "summary": str(candidate.get("summary", ""))})
    task_tokens = _tokens(task)
    dropped = 0
    dropped_beyond_scale = 0
    dropped_beyond_cap = 0
    if len(normalised) > MAX_CHOICE_OPTIONS:
        ranked = sorted(
            normalised,
            key=lambda c: (-_keyword_score(task_tokens, c),
                           c["path"]))
        dropped_beyond_scale = \
            len(normalised) - MAX_CHOICE_OPTIONS
        dropped = dropped_beyond_scale
        normalised = ranked[:MAX_CHOICE_OPTIONS]
    if not normalised:
        return _result("file_select", "fallback",
                       "no candidates", selected=[], dropped=dropped)
    scores = {}
    source = "snap"
    latency_ms = 0.0
    usage = {"input_tokens": 0, "output_tokens": 0}
    # Call budget (v0.5.9 P2): at most 4 Snap calls per reflex;
    # beyond that the deterministic keyword ranking decides.
    if len(normalised) > MAX_QUESTIONS * 4:
        ranked = sorted(
            normalised,
            key=lambda c: (-_keyword_score(task_tokens, c),
                           c["path"]))
        dropped_beyond_cap = len(normalised) - MAX_QUESTIONS * 4
        dropped += dropped_beyond_cap
        normalised = ranked[:MAX_QUESTIONS * 4]
    for start in range(0, len(normalised), MAX_QUESTIONS):
        batch = normalised[start:start + MAX_QUESTIONS]
        snap_questions = {
            f"f{index}": {
                "type": "score",
                "instructions": (
                    f"How relevant is file "
                    f"{batch[index]['path']} to the task in "
                    "state?"),
                "criteria": ["irrelevant", "tangential", "related",
                             "important", "essential"]}
            for index in range(len(batch))}
        snap = _ask(client,
                    {"task": task,
                     "files": [{"path": c["path"],
                                "summary": c["summary"][:300]}
                               for c in batch]},
                    snap_questions, kind="snap-files")
        if snap is None:
            source = "fallback"
            break
        latency_ms += snap["latency_ms"]
        if isinstance(snap["usage"].get("input_tokens"), int):
            usage["input_tokens"] += snap["usage"]["input_tokens"]
        for index, candidate in enumerate(batch):
            scores[candidate["path"]] = \
                snap["answers"][f"f{index}"]["score"]
    if source == "fallback":
        scores = {c["path"]: float(_keyword_score(task_tokens, c))
                  for c in normalised}
        latency_ms = usage = None
    ranked = sorted(normalised,
                    key=lambda c: (-scores.get(c["path"], 0.0),
                                   c["path"]))
    selected = [{"path": c["path"], "score": scores.get(c["path"])}
                for c in ranked[:max(0, int(top_k))]]
    # Deterministic floor (v0.5.3 lane C): a probability may not
    # drop the single strongest keyword match out of the pack.
    if selected and source == "snap":
        best = max(normalised,
                   key=lambda c: (_keyword_score(task_tokens, c),
                                  c["path"]))
        if _keyword_score(task_tokens, best) > 0 and best["path"] \
                not in {entry["path"] for entry in selected}:
            selected[-1] = {"path": best["path"],
                            "score": scores.get(best["path"])}
    return _result(
        "file_select", source,
        ("Snap relevance scores" if source == "snap" else
         "Snap unavailable; deterministic keyword-overlap scores")
        + f" over {len(normalised)} candidate(s)"
        + (f"; {dropped} dropped by keyword pre-filter "
           f"({dropped_beyond_scale} beyond the "
           f"{MAX_CHOICE_OPTIONS}-candidate scale, "
           f"{dropped_beyond_cap} beyond the "
           f"{MAX_QUESTIONS * 4}-file Snap scoring cap of "
           f"4 calls x {MAX_QUESTIONS})" if dropped else "")
        + "; selection is packing advice, the citation gate over "
          "what Savant reads is unchanged",
        selected=selected, dropped=dropped,
        latency_ms=latency_ms, usage=usage)


# -- 6. heartbeat triage -------------------------------------------------

_URGENT_MARKERS = (
    "[urgent]", "urgent", "down", "outage", "failed", "failure",
    "error", "crash", "deadline passed", "overdue", "blocked",
    "gagal", "mati", "darurat", "terlambat", "kedaluwarsa",
    # Paraphrases (v0.5.3 lane C): reworded urgency still wakes.
    "unreachable", "cannot log in", "can't log in",
    "users affected", "customers affected", "deadline missed",
    "missed deadline", "tenggat terlewat", "decision waiting",
    "waiting for a decision", "keputusan menunggu",
    "tidak bisa diakses", "pengguna terdampak", "data loss",
    "kehilangan data", "security breach", "kebocoran",
    "sev1", "sev-1", "p0 incident", "service unavailable",
    "layanan tidak tersedia", "login gagal",
)
# Benign negations removed before matching so "0 errors" /
# "download finished" neither wake nor mask a real marker.
_URGENT_NEGATIONS = (
    "no errors", "0 errors", "zero errors", "error-free",
    "no failures", "not blocked", "tidak ada error",
    "tanpa error",
)


def _fallback_urgent(text):
    lowered = (text or "").lower()
    for phrase in _URGENT_NEGATIONS:
        lowered = lowered.replace(phrase, " ")
    # Word boundaries: "down" must not fire inside "download",
    # "error" not inside other words.
    return any(re.search(r"\b" + re.escape(marker) + r"\b",
                         lowered)
               for marker in _URGENT_MARKERS)


def heartbeat_triage(client, reports):
    """Triage delta reports the heartbeat already decided to emit.

    Delta-only behaviour is untouched (this only sees changed,
    due reports). A deterministically urgent report wakes the human
    whatever Snap says; Snap may wake earlier for a non-urgent
    delta, never silence an urgent one.
    """
    reports = list(reports or [])
    if not reports:
        return _result("heartbeat_triage", "fallback",
                       "no delta reports", wake=[], silent=[])
    texts = [f"{r.get('name', '')}: {r.get('state', '')}"
             for r in reports]
    floor_wake = [_fallback_urgent(text) for text in texts]
    # Measured 2026-12-13: identical noul instructions per report
    # gave uncalibrated wake probabilities (routine 0.83 > failure
    # 0.81, then all >= 0.87 after a wording tweak). A choice
    # question with the report embedded in its instructions
    # separated cleanly (routine P(wake)=0.0002, failure 0.9998).
    # Item identity belongs in the question, not just the state.
    snap_questions = {}
    for index in range(min(len(reports), MAX_QUESTIONS)):
        snap_questions[f"r{index}"] = {
            "type": "choice",
            "instructions": (
                f"Report {index} is {texts[index]!r}. Should a "
                "human be woken now for this report, or can it "
                "wait for the next routine report?"),
            "criteria": {
                "wake_now": "failure, outage, missed deadline, "
                            "or a decision blocking others",
                "next_report": "routine messages, progress, "
                               "saved drafts, expected change"}}
    snap = _ask(client,
                {"reports": [{"name": r.get("name"),
                              "state": str(r.get("state"))[:1000]}
                             for r in reports[:MAX_QUESTIONS]]},
                snap_questions, kind="snap-heartbeat")
    wake, silent, probabilities = [], [], {}
    for index, report in enumerate(reports):
        name = str(report.get("name") or report.get("check_id")
                   or index)
        probability = None
        if snap is not None and index < MAX_QUESTIONS:
            probability = snap["answers"][f"r{index}"][
                "probabilities"].get("wake_now")
            probabilities[name] = probability
        if floor_wake[index] or (probability is not None
                                 and probability >= WAKE_P):
            wake.append(name)
        else:
            silent.append(name)
    return _result(
        "heartbeat_triage",
        "snap" if snap is not None else "fallback",
        ("Snap wake probabilities plus deterministic urgent floor; "
         "Snap can wake earlier, never silence an urgent delta"
         if snap is not None else
         "Snap unavailable; deterministic urgent markers only"),
        wake=wake, silent=silent, probabilities=probabilities,
        floor_wake=[str(reports[i].get("name")
                        or reports[i].get("check_id") or i)
                    for i, flag in enumerate(floor_wake) if flag],
        latency_ms=snap["latency_ms"] if snap else None,
        usage=snap["usage"] if snap else None)
