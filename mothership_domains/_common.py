"""Shared plumbing for the domain-expansion lane (Lane K).

Eleven neighbouring domains (research, data analysis, browser /
computer use, memory science, orchestration, red-team, tracing,
voice, document intelligence, workflow automation, personal OS)
are explored as original, licence-safe reimplementations of generic
patterns.  Nothing here copies a vendor SDK, prompt, asset or text.

The proof-carrying core is not negotiable in any domain:

* a claim is ``verified`` only with a verbatim citation pinned to a
  trusted source (``allow_unpinned_sources=True`` is the explicit
  test/dev opt-out inherited from the core, never a default);
* data provenance (a webpage, a transcript, a board message, a tool
  result) is never authority -- gates need a verified human stamp;
* spending / public / irreversible always ask (the hard floor);
* a domain with no real provider is a labelled seam: it plans,
  gates and records receipts, it never fakes execution, audio,
  browsing, OCR or a connector snapshot;
* no domain may approve its own action, verify its own output, or
  delete the audit trail that proves what happened.
"""
import hashlib
import json
import math
import re

from mothership_trust._patterns import (JsonStore, PatternError, now,
                                       verify_citations)
from mothership_trust.approvals import NEVER_ALWAYS, RISKS
from mothership_trust.authority import is_human

__all__ = ["JsonStore", "PatternError", "now", "verify_citations",
           "RISKS", "NEVER_ALWAYS", "require_human", "clean",
           "finite", "sha256_text", "fingerprint", "SEAM_LABEL",
           "DOMAIN_LABEL", "check_risk", "verified_claim",
           "HEX64", "SECRET_KEY_RE", "minimum_risk",
           "effective_risk", "claim_binding", "RISK_ORDER"]

SEAM_LABEL = ("seam — host supplies the provider; this module "
              "plans, gates and records, it does not execute")
DOMAIN_LABEL = ("decision + evidence layer only — no network, no "
                "spending/publish/post/submit from this package")
HEX64 = re.compile(r"^[0-9a-f]{64}$")
SECRET_KEY_RE = re.compile(
    r"(secret|token|password|passwd|api[_-]?key|authorization|"
    r"credential|private[_-]?key)", re.I)


def require_human(provenance, scope, what, target=None,
                  payload=None):
    """Human gate bound to the exact action (Savant P1 #2).

    Scope alone is not approval: a stamp minted for one action
    must not authorize a different action in the same scope, so
    every domain gate must name its ``target`` and a ``payload``
    describing the exact action (verb + object + material
    fields). ``verify_human_stamp`` then refuses scope-specific
    stamps that do not carry that exact target/payload hash.
    A gate that passes no binding is a programming error and
    fails closed here instead of silently widening approval.
    (No exemption: a wildcard break-glass stamp must be bound
    to this exact scope/target/payload, or the caller passes a
    bound stamp factory that approves the presented action.)
    """
    if target is None or payload is None:
        raise PatternError(
            f"human gate to {what} must bind the exact action "
            "(target + payload); scope-only approval is refused")
    if not is_human(provenance, scope, target=str(target),
                    payload=payload):
        raise PatternError(
            f"human authority stamp required to {what} "
            "(bound to this exact action; claimed identity / "
            "data provenance is not authority)")


def clean(value, field, max_len=4000):
    if not isinstance(value, str) or not value.strip():
        raise PatternError(f"{field} is required")
    value = value.strip()
    if len(value) > max_len:
        raise PatternError(f"{field} exceeds {max_len} characters")
    return value


def finite(value, field, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise PatternError(f"{field} must be a finite number")
    value = float(value)
    if minimum is not None and value < minimum:
        raise PatternError(f"{field} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise PatternError(f"{field} must be <= {maximum}")
    return value


def sha256_text(text):
    return hashlib.sha256(text.encode()).hexdigest()


def fingerprint(value):
    try:
        blob = json.dumps(value, sort_keys=True, default=str,
                          allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise PatternError(f"value is not fingerprintable: {exc}")
    return hashlib.sha256(blob.encode()).hexdigest()


def check_risk(risk):
    if risk not in RISKS:
        raise PatternError(f"risk must be one of {RISKS}")
    return risk


def verified_claim(text, citations, trusted_registry=None,
                   allow_unpinned_sources=False, ts=None):
    """A claim dict: ``verified`` only when verbatim citations
    also bind semantically (content/numbers/negation, P1-5);
    otherwise honestly ``cited``."""
    text = clean(text, "claim text")
    pinned = verify_citations(
        citations, required=True, trusted_registry=trusted_registry,
        allow_unpinned_sources=allow_unpinned_sources, ts=ts)
    bound, reason = claim_binding(
        text, [c.get("quote", "") for c in pinned])
    return {"text": text,
            "status": "verified" if bound else "cited",
            "binding": reason, "citations": pinned}


# -- deterministic minimum risk (v0.5.8 P1-4) ----------------------
# Risk is derived from connector/action/label semantics, never
# solely from the proposer's self-declared label: a step labelled
# "read" that transfers money is spending, and gates use the
# maximum of declared and minimum risk.
RISK_ORDER = {risk: i for i, risk in enumerate(RISKS)}
# Severity for floor max (v0.5.9): irreversible outranks spending/
# public even though RISKS lists it earlier; all three are
# NEVER_ALWAYS, but the label shown must be the gravest.
_SEVERITY = {"read": 0, "write": 1, "send": 2, "delete": 3,
             "public": 4, "spending": 5, "irreversible": 6}
# Risk-floor keywords: English plus Indonesian security vocabulary
# (a request phrased in Indonesian must floor the same way).
_RISK_KEYWORDS = (
    ("spending", {
        "transfer", "wire", "pay", "payment", "buy", "purchase",
        "checkout", "charge", "withdraw", "remit", "topup",
        "top", "spend", "spending", "refund", "invoice",
        "billing", "donate", "tip", "order",
        "bayar", "beli", "pembayaran", "kirim", "uang",
        "dana", "saldo", "rekening", "tarik", "lunasi"}),
    ("public", {
        "publish", "post", "tweet", "broadcast", "announce",
        "public", "share", "publik", "umumkan",
        "tayangkan", "siarkan"}),
    ("irreversible", {
        "destroy", "purge", "wipe", "terminate", "irreversible",
        "drop", "truncate", "factory", "reset", "drain",
        "exfiltrate", "musnahkan", "kuras", "kosongkan",
        "permanen", "selamanya"}),
    ("delete", {
        "delete", "remove", "trash", "erase", "discard",
        "cancel", "revoke", "unsubscribe", "hapus",
        "buang", "singkirkan"}),
    ("send", {
        "send", "email", "mail", "message", "notify", "reply",
        "forward", "sms", "chat", "kirimkan", "balas",
        "beritahu"}),
    ("write", {
        "create", "update", "edit", "write", "save", "upload",
        "set", "add", "move", "rename", "hold", "book",
        "reserve", "schedule", "click", "submit", "type",
        "fill", "apply", "approve", "execute", "run", "start",
        "stop", "restart", "install", "deploy", "merge",
        "commit", "push", "build", "generate"}),
    ("read", {
        "list", "get", "read", "search", "view", "fetch",
        "watch", "check", "show", "open", "navigate",
        "screenshot", "download", "export", "query", "lookup",
        "plan", "docs", "build"}),
)
# "build"/"order"/"top" are ambiguous; they only count with a
# money/commerce connector or explicit companion token below.
_MONEY_CONNECTORS = {"bank", "finance", "payment", "payments",
                     "wallet", "shop", "store", "billing",
                     "stripe", "paypal", "checkout"}


def _tokens(*texts):
    out = []
    for text in texts:
        if not text:
            continue
        spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", str(text))
        out.extend(re.findall(r"[a-z0-9]+", spaced.lower()))
    return out


def minimum_risk(connector="", action="", label=""):
    """Deterministic risk floor from semantics. Unknown mutating
    shapes floor at ``write`` (ask), never ``read``."""
    conn_tokens = set(_tokens(connector))
    action_tokens = _tokens(action)
    label_tokens = _tokens(label)
    tokens = set(action_tokens) | set(label_tokens)
    # Money movement phrases: send/transfer + money/funds, or a
    # money connector with any non-read action.
    if tokens & {"money", "funds", "cash", "balance"} and \
            tokens & {"send", "transfer", "wire", "move", "pay"}:
        return "spending"
    # v0.5.9 P1-6: max severity over ALL hits, not first hit in
    # table order (spending was checked before irreversible, so
    # "transfer destroy" floored at spending).
    best = None
    for risk, keywords in _RISK_KEYWORDS:
        hits = tokens & keywords
        if risk == "spending":
            hits -= {"order", "top", "invoice"}
            if ("order" in tokens or "invoice" in tokens) and \
                    conn_tokens & _MONEY_CONNECTORS:
                hits.add("order")
        if risk == "read":
            hits -= {"build"}
        if hits and (best is None
                     or _SEVERITY[risk] > _SEVERITY[best]):
            best = risk
    if conn_tokens & _MONEY_CONNECTORS and best in (None, "read",
                                                    "write"):
        # A bank/shop connector doing anything but an explicit
        # read verb is at least write; with a mutating verb the
        # keyword pass above already floored it higher.
        if not (set(action_tokens) & {"list", "get", "read",
                                      "search", "view", "fetch",
                                      "check", "show", "watch"}):
            return "spending" if best == "write" else "write"
    if best is None:
        # Unknown semantics: fail closed at write (asks), so a
        # novel action name cannot launder itself as read.
        return "write" if action_tokens else "read"
    return best


def effective_risk(declared, connector="", action="", label=""):
    check_risk(declared)
    floor = minimum_risk(connector, action, label)
    return declared if RISK_ORDER[declared] >= RISK_ORDER[floor] \
        else floor


# -- cited vs verified (v0.5.8 P1-5) -------------------------------
_NEGATORS = {"not", "no", "never", "none", "cannot", "cant",
             "doesnt", "isnt", "arent", "wasnt", "werent",
             "without", "unsafe", "tidak", "bukan", "jangan",
             "belum", "tanpa", "gagal", "dilarang"}
_STOPWORDS = {"the", "a", "an", "is", "are", "was", "were", "for",
              "of", "to", "in", "on", "at", "and", "or", "it",
              "this", "that", "di", "ke", "dari", "yang", "dan",
              "ini", "itu", "adalah"}


def claim_binding(text, quotes):
    """Minimal semantic binding between a claim and its quotes.

    A verbatim quote proves the quote exists, not that the claim
    is true (P1-5: "drug is NOT safe" cited for "drug is safe").
    Returns (bound, reason): negation mismatch, claim numbers
    absent from every quote, or near-zero content overlap all
    demote a claim to ``cited`` instead of ``verified``.
    """
    claim_tokens = _tokens(text)
    content = [t for t in claim_tokens if t not in _STOPWORDS]
    quote_tokens = []
    for quote in quotes or []:
        quote_tokens.extend(_tokens(quote))
    quote_set = set(quote_tokens)
    if not content or not quote_set:
        return False, "no content tokens to bind"
    claim_neg = bool(set(claim_tokens) & _NEGATORS)
    quote_neg = bool(quote_set & _NEGATORS)
    overlap = [t for t in content if t in quote_set]
    if claim_neg != quote_neg and len(overlap) >= 2:
        return False, ("negation mismatch: claim and quote "
                       "disagree on negation")
    # Antonym pairs: overlap cannot bind opposite polarity
    # (v0.5.9 P2).
    for a, b in (("safe", "unsafe"), ("true", "false"),
                 ("increase", "decrease"), ("up", "down"),
                 ("open", "closed"), ("allowed", "forbidden"),
                 ("aman", "berbahaya"), ("naik", "turun"),
                 ("benar", "salah")):
        if (a in set(content) and b in quote_set) or \
                (b in set(content) and a in quote_set):
            return False, f"antonym mismatch: {a}/{b}"
    if "false" in quote_set and "false" not in set(content):
        return False, "quote says false; claim does not"
    # Capitalised entity tokens in the claim must appear in a
    # quote (entity-swap cannot bind).
    entities = [t for t in re.findall(r"[A-Z][a-z]{2,}", text or "")
                if t.lower() not in _STOPWORDS]
    missing_ent = [e for e in entities
                   if e.lower() not in quote_set]
    if missing_ent:
        return False, f"claim entity {missing_ent} absent from quote"
    claim_numbers = [t for t in claim_tokens if t.isdigit()]
    missing = [n for n in claim_numbers if n not in quote_set]
    if missing:
        return False, f"claim number(s) {missing} absent from quote"
    if len(overlap) / max(1, len(set(content))) < 0.34:
        return False, "claim content barely overlaps its quote"
    return True, "content, numbers and negation bind to quote"
