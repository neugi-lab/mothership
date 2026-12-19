"""Wallet (personal-agent pattern: saved payment methods, approval-gated).

Hard floor, not configurable: **spending always asks**. There is
no always-approve for money here — ``grant_always`` is refused at
write time, every request produces a tap-to-decide card, approval
is a single-use human stamp bound to that request, and even an
approved request cannot execute: no payment provider is wired,
``execute`` refuses honestly. No real transaction can happen.

Only labels are stored ("Visa ending 4242" style display text is
still rejected if it looks like a card number): raw PANs, CVVs
and secrets are refused at the door and never persisted.

v0.5.8 Lane A: the PAN screen normalises (NFKC) and scans every
text field (label, kind, purpose) for digit runs separated by any
single character — dots, slashes, underscores and letters no
longer slip through — with a Luhn check. Approval stamps are
bound to target + {amount, currency, method, purpose}; expiry is
host-clock judged with a mandatory default/maximum; amounts are
capped and requests rate-limited; approve/decline race through
compare-and-swap so exactly one decision can win.
"""
import re
import unicodedata

from ._common import (DEMO_LABEL, HostClock, JsonStore, PatternError,
                      check_human, clean, ensure_capacity,
                      ensure_rate, finite_positive, new_id,
                      require_human, store_transaction, txn_items,
                      txn_put, validate_expires_at)

_CURRENCY = re.compile(r"^[A-Z]{3}$")
# 13-19 digits separated by separator *runs* (C-18: double
# spaces, newline+space and " - " used to slip through the
# single-character screen) or a single letter. Word runs are
# not separators, so ordinary purposes with a few numbers do
# not assemble into a fake PAN.
_PAN_CANDIDATE = re.compile(
    r"\d(?:(?:[\s\-._/]+|[A-Za-z])?\d){12,18}")
_CVV = re.compile(
    r"(?i)\b(?:cvv|cvc|cid|security\s*code)\b[^0-9]{0,3}"
    r"\d{3,4}\b")
MAX_AMOUNT = 100_000.0
MAX_METHODS = 20
MAX_REQUESTS = 500
MAX_AWAITING = 20
REQUEST_RATE = 10          # per method per hour
DEFAULT_REQUEST_TTL = 3600
MAX_REQUEST_TTL = 7 * 86400


def _luhn_ok(digits):
    total = 0
    for index, ch in enumerate(reversed(digits)):
        value = int(ch)
        if index % 2 == 1:
            value *= 2
            if value > 9:
                value -= 9
        total += value
    return total % 10 == 0


def _looks_like_pan(text):
    folded = unicodedata.normalize("NFKC", text)
    if _CVV.search(folded):
        return True
    for match in _PAN_CANDIDATE.finditer(folded):
        digits = re.sub(r"\D", "", match.group(0))
        if 13 <= len(digits) <= 19 and (
                _luhn_ok(digits) or len(digits) >= 15):
            return True
    return False


def _refuse_pan(value, field):
    if _looks_like_pan(value):
        raise PatternError(
            f"refusing to store anything that looks like a card "
            f"number or CVV in {field}; store a label only, "
            "secrets belong in a provider vault")
    return value


class WalletGate(HostClock):
    def __init__(self, path, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "wallet_v057")

    def add_method(self, label, kind="card", provenance=None, ts=None):
        label = _refuse_pan(clean(label, "payment method label", 120),
                            "label")
        kind = _refuse_pan(clean(kind, "kind", 40), "kind")
        audit_ts = self._audit_ts(ts)
        payload = {"action": "add_method", "label": label,
                   "kind": kind}
        check_human(provenance, "wallet", "save a payment method",
                    payload=payload)
        item = {"id": new_id("pay"), "kind": "method",
                "label": label, "method_kind": kind,
                "status": "saved", "saved_at": self._now(),
                "provider": DEMO_LABEL}

        def txn(store):
            methods = [i for i in txn_items(store)
                       if i.get("kind") == "method"]
            ensure_capacity(len(methods), MAX_METHODS,
                            "payment methods")
            require_human(provenance, "wallet",
                          "save a payment method", payload=payload)
            return txn_put(store, item, "wallet_method_saved",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def methods(self, provenance=None):
        require_human(provenance, "wallet", "list payment methods",
                      payload={"action": "list_methods"})
        return [i for i in self.store.all() if i.get("kind") == "method"]

    def grant_always(self, *args, **kwargs):
        raise PatternError(
            "spending always asks: always-approve for payments is "
            "refused by the hard floor, no preset overrides it")

    def request_spending(self, method_id, amount, currency, purpose,
                         expires_at=None, ts=None):
        """An agent may ask; asking is capped, rate-limited, and
        never an approval. The human decision is the gate."""
        amount = finite_positive(amount, "amount")
        if amount > MAX_AMOUNT:
            raise PatternError(
                f"amount exceeds the request cap ({MAX_AMOUNT}); "
                "split it or raise the cap with the owner")
        currency = clean(currency, "currency", 3).upper()
        if not _CURRENCY.match(currency):
            raise PatternError("currency must be a 3-letter code")
        purpose = _refuse_pan(clean(purpose, "purpose", 300),
                              "purpose")
        audit_ts = self._audit_ts(ts)
        expiry, _explicit = validate_expires_at(
            expires_at, self._now(), DEFAULT_REQUEST_TTL,
            MAX_REQUEST_TTL)
        at = self._now()
        item = {"id": new_id("spend"), "kind": "request",
                "method_id": method_id, "amount": amount,
                "currency": currency, "purpose": purpose,
                "status": "awaiting_approval",
                "decision": "ask",  # hard floor: always ask
                "card": {
                    "question": f"Pay {currency} {amount:.2f} for "
                                f"{purpose}?",
                    "options": ["Approve once", "Decline"],
                    "risk": "spending",
                    "note": "Spending always asks. Approving "
                            "records consent only; no payment "
                            "provider is connected."},
                "requested_at": at, "expires_at": expiry,
                "approved_by": None}

        def txn(store):
            items = txn_items(store)
            method = next((i for i in items
                           if i["id"] == method_id), None)
            if method is None or method.get("kind") != "method":
                raise PatternError(
                    f"{method_id} is not a payment method")
            requests = [i for i in items if i.get("kind") == "request"]
            ensure_capacity(len(requests), MAX_REQUESTS,
                            "spending requests")
            awaiting = [r for r in requests
                        if r["status"] == "awaiting_approval"]
            ensure_capacity(len(awaiting), MAX_AWAITING,
                            "awaiting spending requests")
            ensure_rate(
                [r["requested_at"] for r in requests
                 if r["method_id"] == method_id],
                at, 3600, REQUEST_RATE, "spending requests")
            return txn_put(store, item, "wallet_spending_requested",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def _decide(self, request_id, provenance, ts, action, status,
                event):
        audit_ts = self._audit_ts(ts)
        item = self.store.get(request_id)
        if item.get("kind") != "request":
            raise PatternError(f"{request_id} is not a spending request")
        if item["status"] != "awaiting_approval":
            raise PatternError(
                f"request {request_id} is {item['status']} "
                "(approval is single-use)")
        expiry = item.get("expires_at")
        if not isinstance(expiry, (int, float)) \
                or isinstance(expiry, bool) or self._now() > expiry:
            # Host clock decides; a backdated caller ts cannot
            # resurrect an expired request. Stamp not consumed.
            expired = dict(item, status="expired")
            self.store.compare_and_swap(
                request_id, "awaiting_approval", expired,
                "wallet_request_expired", ts=audit_ts)
            raise PatternError(f"request {request_id} expired")
        payload = {"action": action, "amount": item["amount"],
                   "currency": item["currency"],
                   "method_id": item["method_id"],
                   "purpose": item["purpose"]}
        check_human(provenance, "wallet_spending",
                    f"{action} spending", target=request_id,
                    payload=payload)
        actor = require_human(provenance, "wallet_spending",
                              f"{action} spending",
                              target=request_id, payload=payload)
        decided = dict(item, status=status, approved_at=self._now(),
                       approved_by=actor if action == "approve"
                       else None,
                       declined_by=actor if action == "decline"
                       else None,
                       execution="none — no payment provider "
                                 "connected")
        saved = self.store.compare_and_swap(
            request_id, "awaiting_approval", decided, event,
            ts=audit_ts)
        if saved is None:
            raise PatternError(
                f"request {request_id} was already decided "
                "(exactly one decision wins)")
        return saved

    def approve(self, request_id, provenance=None, ts=None):
        return self._decide(request_id, provenance, ts, "approve",
                            "approved_not_executed",
                            "wallet_spending_approved")

    def decline(self, request_id, provenance=None, ts=None):
        return self._decide(request_id, provenance, ts, "decline",
                            "declined", "wallet_spending_declined")

    def execute(self, request_id, ts=None):
        self._audit_ts(ts)
        item = self.store.get(request_id)
        raise PatternError(
            f"cannot execute {request_id} ({item.get('status')}): "
            "no payment provider is connected in this slice; "
            "approval recorded consent only (honest seam)")

    def requests(self, provenance=None):
        require_human(provenance, "wallet", "list spending requests",
                      payload={"action": "list_requests"})
        return [i for i in self.store.all()
                if i.get("kind") == "request"]

    def verify_audit(self):
        return self.store.verify_audit()
